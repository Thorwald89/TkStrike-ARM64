#!/usr/bin/env python3
"""
Daedo TK-Strike Gen2 Hybrid / Survivor / Pro-Debug Bridge for Raspberry Pi 4
Modalita' supportate (selezionabili live dal browser senza riavviare):
  1. hybrid        : Corpetti reali (BLU + ROSSO) + Joystick Arbitri Android Wi-Fi
  2. survivor_blue : Solo corazza BLU reale; corazza ROSSA emulata VERDE (+ tasto Corpetto su Android)
  3. survivor_red  : Solo corazza ROSSA reale; corazza BLU emulata VERDE (+ tasto Corpetto su Android)
  4. debug (tab)   : Diagnostica hardware PRO live:
                     - Stato reale grezzo Antenna/Trasmettitori/Corazze + stabilita' % (60s)
                     - Contatore sbalzi Giallo<->Verde + Beep sonoro cambio stato
                     - Test sensibilita' & zone morte (barra forza, soglia, MAX/media/validi)
                     - Check Arbitri Android A1/A2/A3 con latenza Wi-Fi (ms) & ultimo tasto
                     - Simulatore rapido colpi per testare TK-Strike / audio / tabellone
                     - Esportazione Report diagnostico (.txt) via /export-log
"""

import argparse
import asyncio
import collections
import json
import logging
import os
import pty
import re
import signal
import termios
import time
import tty
from pathlib import Path

import serial
from aiohttp import web, WSMsgType

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("tkstrike-bridge")

BUTTON_MASKS = {
    "TECH_HEAD_BLUE": "100000",  # 43521: Colpo alla Testa (+3) con caschetto disabilitato
    "TECH_BODY_BLUE": "010000",  # 43522: Rotazione (+2 corpetto / +3 testa)
    "PUNCH_BLUE":     "001000",  # 43552: Pugno (+1)
    "TECH_HEAD_RED":  "000100",  # 43524: Colpo alla Testa (+3) con caschetto disabilitato
    "TECH_BODY_RED":  "000010",  # 43528: Rotazione (+2 corpetto / +3 testa)
    "PUNCH_RED":      "000001",  # 43536: Pugno (+1)
}

COMBO_ACTIONS = {
    "SPIN_HEAD_BLUE": ("TECH_HEAD_BLUE", "TECH_BODY_BLUE"),
    "SPIN_HEAD_RED":  ("TECH_HEAD_RED",  "TECH_BODY_RED"),
}

VALID_MODES = ("hybrid", "survivor_blue", "survivor_red")


def make_sensor_diag():
    return {
        "state": "unknown",   # unknown | green | yellow | red
        "comm": "-",
        "conn": "-",
        "battery": "-",
        "flaps": 0,
        "last_seen": 0.0,
        "last_hit_value": None,
        "last_hit_zone": "",
        "last_hit_ts": 0.0,
        "hit_count": 0,
        "hit_max": 0,
        "hit_sum": 0,
        "hit_avg": 0.0,
        "stability": {"green": 0, "yellow": 0, "red": 0, "samples": 0},
    }


class HybridBridge:
    def __init__(self, real_port: str, virt_link: str, baud: int, virtual_judges: set[int]):
        self.real_port_path = real_port
        self.virt_link_path = virt_link
        self.baud = baud
        self.virtual_judges = virtual_judges

        self.mode = "hybrid"
        self.survivor_hit_force = 35
        self.debug_threshold = 20

        self.master_fd: int | None = None
        self.slave_fd: int | None = None
        self.slave_name: str | None = None

        self.ser: serial.Serial | None = None
        self.antenna_connected = False
        self.tkstrike_data_streaming = False

        self.judge_ids: dict[int, str] = {1: "990001", 2: "990002", 3: "990003"}
        self.athlete_nodes: dict[int, str] = {
            1: "1100440214", 2: "0", 3: "1088730034", 4: "0",
            5: "0", 6: "0", 7: "0", 8: "0",
        }
        self.body_gap = 15
        self.head_gap = 25
        self.groups_num = 1

        # Diagnostica hardware reale (sempre pre-patch)
        self.diag = {
            "blue": make_sensor_diag(),
            "red": make_sensor_diag(),
            "rx_packets": 0,
            "tx_packets": 0,
            "firmware": "",
            "last_showid": "",
        }
        # Finestra mobile 60s di campioni stato: [(monotonic_ts, state), ...]
        self.state_history: dict[str, collections.deque] = {
            "blue": collections.deque(maxlen=600),
            "red": collections.deque(maxlen=600),
        }
        self.recent_hits: collections.deque = collections.deque(maxlen=40)
        self.raw_log: collections.deque = collections.deque(maxlen=150)

        # Stato arbitri Android (latenza, IP, ultimo tasto)
        self.judge_meta: dict[int, dict] = {
            1: {"online": False, "ip": "-", "rtt_ms": None, "last_action": "-", "last_ts": ""},
            2: {"online": False, "ip": "-", "rtt_ms": None, "last_action": "-", "last_ts": ""},
            3: {"online": False, "ip": "-", "rtt_ms": None, "last_action": "-", "last_ts": ""},
        }

        # Client WebSocket: ws -> {"judge": int|None, "ip": str, "rtt_ms": int|None}
        self.clients: dict[web.WebSocketResponse, dict] = {}
        self.last_real_cj_time = 0.0
        self.tx_buffer = ""
        self.rx_buffer = ""
        self.loop: asyncio.AbstractEventLoop | None = None

    # ------------------------------------------------------------------ PTY setup
    def setup_pty(self):
        self.master_fd, self.slave_fd = pty.openpty()
        self.slave_name = os.ttyname(self.slave_fd)

        tty.setraw(self.master_fd)
        tty.setraw(self.slave_fd)
        for fd in (self.master_fd, self.slave_fd):
            attrs = termios.tcgetattr(fd)
            attrs[0] &= ~(termios.IGNBRK | termios.BRKINT | termios.PARMRK |
                          termios.ISTRIP | termios.INLCR | termios.IGNCR |
                          termios.ICRNL | termios.IXON)
            attrs[1] &= ~termios.OPOST
            attrs[2] = (attrs[2] & ~(termios.CSIZE | termios.PARENB)) | termios.CS8
            attrs[3] &= ~(termios.ECHO | termios.ECHONL | termios.ICANON |
                          termios.ISIG | termios.IEXTEN)
            termios.tcsetattr(fd, termios.TCSANOW, attrs)

        os.chmod(self.slave_name, 0o666)
        os.set_blocking(self.master_fd, False)

        if os.path.lexists(self.virt_link_path):
            os.unlink(self.virt_link_path)
        os.symlink(self.slave_name, self.virt_link_path)
        log.info("Porta seriale virtuale pronta: %s -> %s", self.virt_link_path, self.slave_name)

    def cleanup_pty(self):
        if os.path.islink(self.virt_link_path):
            try:
                os.unlink(self.virt_link_path)
            except OSError:
                pass
        for fd in (self.master_fd, self.slave_fd):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass

    # ------------------------------------------------------------------ Helpers
    def push_raw_log(self, direction: str, text: str):
        clean = text.replace("\x01", "#").replace("\x02", "-").replace("\r", "").replace("\n", " ").strip()
        if not clean:
            return
        entry = {"ts": time.strftime("%H:%M:%S"), "dir": direction, "msg": clean}
        self.raw_log.append(entry)
        if self.loop:
            self.loop.create_task(self.broadcast_json({"type": "raw", "entry": entry}))

    def update_stability(self, side: str, state: str):
        now = time.monotonic()
        hist = self.state_history[side]
        hist.append((now, state))
        cutoff = now - 60.0
        while hist and hist[0][0] < cutoff:
            hist.popleft()
        total = len(hist)
        if total == 0:
            self.diag[side]["stability"] = {"green": 0, "yellow": 0, "red": 0, "samples": 0}
            return
        g = sum(1 for _, s in hist if s == "green")
        y = sum(1 for _, s in hist if s == "yellow")
        r = sum(1 for _, s in hist if s == "red")
        self.diag[side]["stability"] = {
            "green": round(g * 100 / total),
            "yellow": round(y * 100 / total),
            "red": round(r * 100 / total),
            "samples": total,
        }

    def refresh_judge_meta(self):
        for j in (1, 2, 3):
            found = [c for c in self.clients.values() if c.get("judge") == j]
            if found:
                c = found[-1]
                self.judge_meta[j]["online"] = True
                self.judge_meta[j]["ip"] = c.get("ip", "-")
                if c.get("rtt_ms") is not None:
                    self.judge_meta[j]["rtt_ms"] = c["rtt_ms"]
            else:
                self.judge_meta[j]["online"] = False
                self.judge_meta[j]["ip"] = "-"
                self.judge_meta[j]["rtt_ms"] = None

    def write_to_tkstrike(self, text: str):
        if self.master_fd is None:
            return
        try:
            os.write(self.master_fd, text.encode("ascii", errors="ignore"))
        except OSError as e:
            log.debug("PTY write warning: %s", e)

    def write_to_antenna(self, text: str):
        if self.ser and self.ser.is_open:
            try:
                self.ser.write(text.encode("ascii", errors="ignore"))
                self.ser.flush()
                self.diag["tx_packets"] += 1
            except Exception as e:
                log.warning("Errore scrittura antenna reale: %s", e)
                self._close_antenna()

    def _close_antenna(self):
        if self.ser:
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None
        if self.antenna_connected:
            self.antenna_connected = False
            log.warning("Antenna Daedo disconnessa (%s)", self.real_port_path)
            self.push_raw_log("SYS", f"Antenna disconnessa ({self.real_port_path})")
            if self.loop:
                self.loop.create_task(self.broadcast_status())

    async def antenna_watcher_loop(self):
        while True:
            if not self.ser or not self.ser.is_open:
                if os.path.exists(self.real_port_path):
                    try:
                        self.ser = serial.Serial(
                            self.real_port_path,
                            baudrate=self.baud,
                            bytesize=serial.EIGHTBITS,
                            parity=serial.PARITY_NONE,
                            stopbits=serial.STOPBITS_ONE,
                            timeout=0.05,
                        )
                        self.antenna_connected = True
                        log.info("Antenna Daedo connessa su %s (%d baud)", self.real_port_path, self.baud)
                        self.push_raw_log("SYS", f"Antenna connessa su {self.real_port_path} ({self.baud} baud)")
                        await self.broadcast_status()
                    except Exception as e:
                        log.debug("In attesa di %s: %s", self.real_port_path, e)
                        self.ser = None
                        await asyncio.sleep(2.0)
                        continue
                else:
                    await asyncio.sleep(2.0)
                    continue

            try:
                n = self.ser.in_waiting
                if n > 0:
                    data = self.ser.read(n).decode("ascii", errors="ignore")
                    if data:
                        self.handle_from_antenna(data)
                else:
                    await asyncio.sleep(0.01)
            except Exception as e:
                log.warning("Errore lettura antenna: %s", e)
                self._close_antenna()
                await asyncio.sleep(1.5)

    # ------------------------------------------------------------------ Protocol TK -> Bridge
    def on_pty_readable(self):
        if self.master_fd is None:
            return
        try:
            raw = os.read(self.master_fd, 4096)
        except (BlockingIOError, OSError):
            return
        if not raw:
            return

        self.tx_buffer += raw.decode("ascii", errors="ignore")
        while "\r" in self.tx_buffer or "\n" in self.tx_buffer:
            m = re.search(r"[\r\n]+", self.tx_buffer)
            if not m:
                break
            cmd = self.tx_buffer[:m.start()].strip()
            self.tx_buffer = self.tx_buffer[m.end():]
            if cmd:
                self.handle_from_tkstrike(cmd)

    def handle_from_tkstrike(self, cmd: str):
        self.push_raw_log("TK->ANT", cmd)

        if cmd == "v?":
            if self.antenna_connected:
                self.write_to_antenna("v?\r")
            else:
                self.write_to_tkstrike("v?\r\nTS_GEN2\r\n")
            return

        if cmd.startswith("bodygap="):
            try:
                self.body_gap = int(cmd.split("=", 1)[1])
            except ValueError:
                pass
            if self.antenna_connected:
                self.write_to_antenna(cmd + "\r")
            return

        if cmd.startswith("headgap="):
            try:
                self.head_gap = int(cmd.split("=", 1)[1])
            except ValueError:
                pass
            if self.antenna_connected:
                self.write_to_antenna(cmd + "\r")
            return

        if cmd == "gap?":
            if self.antenna_connected:
                self.write_to_antenna("gap?\r")
            else:
                self.write_to_tkstrike(
                    f"gap?\r\nBodyDeadTime(x.02Sec)={self.body_gap}\r\nHeadDeadTime(x.02Sec)={self.head_gap}\r\n"
                )
            return

        if cmd == "group?":
            if self.antenna_connected:
                self.write_to_antenna("group?\r")
            else:
                self.write_to_tkstrike(f"group={self.groups_num}\r\n")
            return

        if cmd.startswith("group="):
            try:
                self.groups_num = int(cmd.split("=", 1)[1])
            except ValueError:
                pass
            if self.antenna_connected:
                self.write_to_antenna(cmd + "\r")
            return

        m_node = re.match(r"^n([1-8])=(.*)$", cmd)
        if m_node:
            idx = int(m_node.group(1))
            nid = m_node.group(2).strip() or "0"
            self.athlete_nodes[idx] = nid
            if self.antenna_connected:
                if self.mode == "survivor_blue" and idx == 3:
                    self.write_to_antenna("n3=0\r")
                elif self.mode == "survivor_red" and idx == 1:
                    self.write_to_antenna("n1=0\r")
                else:
                    self.write_to_antenna(cmd + "\r")
            return

        m_judge = re.match(r"^j([1-3])=(.*)$", cmd)
        if m_judge:
            jnum = int(m_judge.group(1))
            jid = m_judge.group(2).strip() or "0"
            self.judge_ids[jnum] = jid
            if self.antenna_connected:
                if jnum in self.virtual_judges:
                    self.write_to_antenna(f"j{jnum}=0\r")
                else:
                    self.write_to_antenna(cmd + "\r")
            return

        if cmd == "***":
            self.tkstrike_data_streaming = not self.tkstrike_data_streaming
            if self.antenna_connected:
                self.write_to_antenna("***\r")
            else:
                self.write_to_tkstrike("***#\r\n")
            return

        if cmd == "showID?":
            if self.antenna_connected:
                self.write_to_antenna("showID?\r")
            else:
                nodes_part = "".join(f"n{i}:{self.athlete_nodes[i]}" for i in range(1, 5))
                judges_part = "".join(f"Judge{i}:{self.judge_ids[i]}" for i in (1, 2, 3))
                self.write_to_tkstrike(f"showID?{nodes_part}{judges_part}#\r\n")
            return

        if self.antenna_connected:
            self.write_to_antenna(cmd + "\r")

    # ------------------------------------------------------------------ Protocol Antenna -> Bridge
    def handle_from_antenna(self, data: str):
        self.rx_buffer += data

        if "TS_GEN2" in self.rx_buffer or "BodyDeadTime" in self.rx_buffer or "group=" in self.rx_buffer:
            out = self.rx_buffer
            self.rx_buffer = ""
            if "TS_GEN2" in out:
                self.diag["firmware"] = out.strip()
            self.diag["rx_packets"] += 1
            self.push_raw_log("ANT->TK", out)
            self.write_to_tkstrike(out)
            if self.loop:
                self.loop.create_task(self.broadcast_status())
            return

        while True:
            m = re.search(r"[\x01#\n]", self.rx_buffer)
            if not m:
                if len(self.rx_buffer) > 256:
                    self.write_to_tkstrike(self.rx_buffer)
                    self.rx_buffer = ""
                break

            end = m.end()
            pkt = self.rx_buffer[:end]
            self.rx_buffer = self.rx_buffer[end:]
            if not pkt.strip():
                continue

            self.diag["rx_packets"] += 1
            self._inspect_real_packet_for_debug(pkt)
            patched = self._patch_antenna_packet(pkt)
            if patched:
                self.write_to_tkstrike(patched)

    def _inspect_real_packet_for_debug(self, pkt: str):
        clean = pkt.replace("\r", "").replace("\n", "").replace("\x02", "-").replace("\x01", "#").strip()
        if not clean:
            return
        self.push_raw_log("ANT->TK", clean)

        # 1. Stato atleta reale (cb-ABC,1# / cr-ABC,1#)
        m_ath = re.match(r"^(cb|cr)-([012])([012])([012]),(\d+)", clean)
        if m_ath:
            side = "blue" if m_ath.group(1) == "cb" else "red"
            comm, conn, batt = m_ath.group(2), m_ath.group(3), m_ath.group(4)

            if comm not in ("0", "2"):
                new_state = "red"
            elif conn not in ("0", "2"):
                new_state = "yellow"
            else:
                new_state = "green"

            d = self.diag[side]
            prev_state = d["state"]
            changed = (prev_state != "unknown" and prev_state != new_state)
            if changed:
                d["flaps"] += 1
            d["state"] = new_state
            d["comm"] = comm
            d["conn"] = conn
            d["battery"] = "LOW" if batt == "2" else ("OK" if batt == "0" else batt)
            d["last_seen"] = time.time()
            self.update_stability(side, new_state)

            if self.loop:
                self.loop.create_task(self.broadcast_json({
                    "type": "diag_sensor",
                    "side": side,
                    "changed": changed,
                    "prev": prev_state,
                    "data": d,
                    "rx_packets": self.diag["rx_packets"],
                }))
            return

        # 2. Impatto sensore reale (bb1 24 #, rb1 31 #, bh1 18 #, rh1 22 #)
        m_hit = re.match(r"^(bb|bh|rb|rh)(\d+)\s+(\d+)", clean)
        if m_hit:
            code, grp, val = m_hit.group(1), m_hit.group(2), int(m_hit.group(3))
            side = "blue" if code.startswith("b") else "red"
            zone = "CORPETTO" if code.endswith("b") else "CASCHETTO"
            d = self.diag[side]
            d["last_hit_value"] = val
            d["last_hit_zone"] = zone
            d["last_hit_ts"] = time.time()
            d["hit_count"] += 1
            d["hit_sum"] += val
            if val > d["hit_max"]:
                d["hit_max"] = val
            d["hit_avg"] = round(d["hit_sum"] / d["hit_count"], 1)

            hit_ev = {
                "ts": time.strftime("%H:%M:%S"),
                "side": side,
                "zone": zone,
                "group": grp,
                "value": val,
                "simulated": False,
            }
            self.recent_hits.appendleft(hit_ev)
            if self.loop:
                self.loop.create_task(self.broadcast_json({
                    "type": "diag_hit",
                    "hit": hit_ev,
                    "sensor": d,
                }))
            return

        if clean.startswith("showID?") or "Judge1:" in clean:
            self.diag["last_showid"] = clean
            if self.loop:
                self.loop.create_task(self.broadcast_status())

    def _patch_antenna_packet(self, pkt: str) -> str:
        clean = pkt.replace("\r", "").replace("\n", "").replace("\x02", "-").replace("\x01", "#")

        if "Judge1:" in clean or "Judge2:" in clean or "Judge3:" in clean or clean.startswith("showID?"):
            patched = pkt
            for jnum in self.virtual_judges:
                jid = self.judge_ids.get(jnum, "0")
                patched = re.sub(rf"(Judge{jnum}:)([^J#\x01\r\n]*)", rf"\g<1>{jid}", patched)
            if self.mode == "survivor_blue":
                nid = self.athlete_nodes.get(3, "1088730034")
                patched = re.sub(r"(n3:)([^nJ#\x01\r\n]*)", rf"\g<1>{nid}", patched)
            elif self.mode == "survivor_red":
                nid = self.athlete_nodes.get(1, "1100440214")
                patched = re.sub(r"(n1:)([^nJ#\x01\r\n]*)", rf"\g<1>{nid}", patched)
            return patched

        m_cj = re.match(r"^(cj[\x02-])([012])([012])([012])([\x01#\r\n]*)$", pkt.replace("\r", "").replace("\n", ""))
        if m_cj:
            self.last_real_cj_time = time.monotonic()
            prefix = m_cj.group(1)
            states = [m_cj.group(2), m_cj.group(3), m_cj.group(4)]
            suffix = m_cj.group(5) or "#"
            for jnum in self.virtual_judges:
                if self.judge_ids.get(jnum, "0") not in ("", "0"):
                    states[jnum - 1] = "0"
            return f"{prefix}{''.join(states)}{suffix}\r\n"

        if self.mode == "survivor_blue" and clean.startswith("cr-"):
            return "cr-000,1#\r\n"
        if self.mode == "survivor_red" and clean.startswith("cb-"):
            return "cb-000,1#\r\n"

        return pkt

    async def heartbeat_loop(self):
        while True:
            await asyncio.sleep(1.2)
            now = time.monotonic()

            if not self.antenna_connected or (now - self.last_real_cj_time) > 2.2:
                if any(self.judge_ids.get(j, "0") not in ("", "0") for j in self.virtual_judges):
                    s = ["0" if (j in self.virtual_judges and self.judge_ids.get(j, "0") not in ("", "0")) else "1"
                         for j in (1, 2, 3)]
                    self.write_to_tkstrike(f"cj-{''.join(s)}#\r\n")

            if self.mode == "survivor_blue":
                self.write_to_tkstrike("cr-000,1#\r\n")
            elif self.mode == "survivor_red":
                self.write_to_tkstrike("cb-000,1#\r\n")

            if not self.antenna_connected and self.mode == "hybrid":
                self.write_to_tkstrike("cb-000,1#\r\n")
                self.write_to_tkstrike("cr-000,1#\r\n")

    # ------------------------------------------------------------------ Actions & Simulator
    async def inject_body_hit(self, target_protector: str, force: int, source_tag: str = "SIM->TK"):
        """Inietta colpo sul corpetto ('blue' -> bb1 segna al ROSSO; 'red' -> rb1 segna al BLU)."""
        code = "bb1" if target_protector == "blue" else "rb1"
        force = max(1, min(99, int(force)))
        pkt = f"{code} {force} #\r\n"
        self.write_to_tkstrike(pkt)
        self.push_raw_log(source_tag, f"Colpo corpetto {target_protector.upper()} ({pkt.strip()})")
        hit_ev = {
            "ts": time.strftime("%H:%M:%S"),
            "side": target_protector,
            "zone": "CORPETTO",
            "group": "1",
            "value": force,
            "simulated": True,
        }
        self.recent_hits.appendleft(hit_ev)
        await self.broadcast_json({"type": "diag_hit", "hit": hit_ev, "sensor": self.diag[target_protector]})
        return True

    async def inject_judge_action(self, judge_num: int, action: str):
        if action == "VIRTUAL_BODY_FOR_BLUE":
            return await self.inject_body_hit("red", self.survivor_hit_force, "SURV->TK")
        if action == "VIRTUAL_BODY_FOR_RED":
            return await self.inject_body_hit("blue", self.survivor_hit_force, "SURV->TK")

        if judge_num not in (1, 2, 3):
            return False

        if action in COMBO_ACTIONS:
            first, second = COMBO_ACTIONS[action]
            await self.inject_judge_action(judge_num, first)
            await asyncio.sleep(0.07)
            await self.inject_judge_action(judge_num, second)
            return True

        mask = BUTTON_MASKS.get(action)
        if not mask:
            return False

        packet = f"j{judge_num} {mask} #\r\n"
        self.write_to_tkstrike(packet)
        self.judge_meta[judge_num]["last_action"] = action
        self.judge_meta[judge_num]["last_ts"] = time.strftime("%H:%M:%S")
        self.push_raw_log("ANDR->TK", f"A{judge_num} {action} ({packet.strip()})")
        await self.broadcast_json({"type": "judges_update", "judge_meta": self.judge_meta})
        return True

    def set_mode(self, new_mode: str):
        if new_mode not in VALID_MODES:
            return False
        self.mode = new_mode
        log.info("Modalita' cambiata -> %s", self.mode)
        self.push_raw_log("SYS", f"Modalita' attiva: {self.mode}")
        if self.mode == "survivor_blue":
            self.write_to_tkstrike("cr-000,1#\r\n")
        elif self.mode == "survivor_red":
            self.write_to_tkstrike("cb-000,1#\r\n")
        return True

    def send_debug_command(self, cmd: str):
        allowed = {"v?", "showID?", "gap?", "group?", "***"}
        if cmd not in allowed:
            return False
        if not self.antenna_connected:
            self.push_raw_log("SYS", f"Antenna non connessa: impossibile inviare '{cmd}'")
            return False
        self.push_raw_log("DBG->ANT", cmd)
        self.write_to_antenna(cmd + "\r")
        return True

    def build_export_report(self) -> str:
        self.refresh_judge_meta()
        lines = [
            "======================================================================",
            f"DAEDO TK-STRIKE GEN2 - REPORT DIAGNOSTICO ({time.strftime('%Y-%m-%d %H:%M:%S')})",
            "======================================================================",
            f"Modalita' attiva : {self.mode}",
            f"Antenna reale    : {self.real_port_path} ({'CONNESSA' if self.antenna_connected else 'NON CONNESSA'})",
            f"Porta TK-Strike  : {self.virt_link_path}",
            f"Firmware antenna : {self.diag['firmware'] or '-'}",
            f"Ultimo showID?   : {self.diag['last_showid'] or '-'}",
            f"Pacchetti RX/TX  : {self.diag['rx_packets']} / {self.diag['tx_packets']}",
            "",
            "--- STATO REALE CORAZZE & TRASMETTITORI ---",
        ]
        for label, key in (("BLU", "blue"), ("ROSSO", "red")):
            d = self.diag[key]
            st = d["stability"]
            lines.append(
                f"Corazza {label}: stato={d['state'].upper()} | comm={d['comm']} | conn={d['conn']} | "
                f"batt={d['battery']} | sbalzi={d['flaps']} | "
                f"stabilita'(60s)=V:{st['green']}% G:{st['yellow']}% R:{st['red']}% ({st['samples']} camp.) | "
                f"colpi={d['hit_count']} max={d['hit_max']} media={d['hit_avg']}"
            )
        lines.append("")
        lines.append("--- ARBITRI ANDROID (WI-FI) ---")
        for j in (1, 2, 3):
            jm = self.judge_meta[j]
            lines.append(
                f"Arbitro A{j}: {'ONLINE' if jm['online'] else 'offline'} | IP={jm['ip']} | "
                f"ping={jm['rtt_ms']}ms | ultimo_tasto={jm['last_action']} ({jm['last_ts']})"
            )
        lines.append("")
        lines.append("--- ULTIMI IMPATTI RILEVATI ---")
        for h in list(self.recent_hits):
            tag = "[SIM]" if h.get("simulated") else "[REAL]"
            lines.append(f"{h['ts']} {tag} {h['side'].upper()} {h['zone']} forza={h['value']}")
        lines.append("")
        lines.append("--- CONSOLE PACCHETTI RAW ---")
        for r in list(self.raw_log):
            lines.append(f"{r['ts']} [{r['dir']}] {r['msg']}")
        return "\n".join(lines) + "\n"

    # ------------------------------------------------------------------ Web / WebSocket Server
    def get_status_payload(self) -> dict:
        self.refresh_judge_meta()
        connected_judges = sorted({c["judge"] for c in self.clients.values() if c.get("judge") in (1, 2, 3)})
        return {
            "type": "status",
            "mode": self.mode,
            "survivor_hit_force": self.survivor_hit_force,
            "debug_threshold": self.debug_threshold,
            "antenna": self.antenna_connected,
            "antenna_port": self.real_port_path,
            "virtual_port": self.virt_link_path,
            "judge_ids": self.judge_ids,
            "judge_meta": self.judge_meta,
            "connected_judges": connected_judges,
            "diag": self.diag,
            "recent_hits": list(self.recent_hits),
            "raw_log": list(self.raw_log)[-50:],
            "server_time": time.time(),
        }

    async def broadcast_json(self, obj: dict):
        payload = json.dumps(obj)
        dead = []
        for ws in list(self.clients.keys()):
            try:
                await ws.send_str(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.pop(ws, None)

    async def broadcast_status(self):
        await self.broadcast_json(self.get_status_payload())

    async def handle_index(self, request: web.Request) -> web.Response:
        return web.FileResponse(Path(__file__).parent / "index.html")

    async def handle_export_log(self, request: web.Request) -> web.Response:
        fname = f"tkstrike-debug-{time.strftime('%Y%m%d-%H%M%S')}.txt"
        return web.Response(
            text=self.build_export_report(),
            content_type="text/plain",
            charset="utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    async def handle_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=15.0)
        await ws.prepare(request)
        self.clients[ws] = {"judge": None, "ip": request.remote or "-", "rtt_ms": None}
        await ws.send_str(json.dumps(self.get_status_payload()))

        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                    except json.JSONDecodeError:
                        continue

                    mtype = data.get("type")
                    if mtype == "select_judge":
                        j = data.get("judge")
                        if j in (1, 2, 3):
                            self.clients[ws]["judge"] = j
                            await self.broadcast_status()
                    elif mtype == "ping":
                        await ws.send_str(json.dumps({"type": "pong", "ts": data.get("ts")}))
                    elif mtype == "rtt":
                        try:
                            rtt = int(data.get("ms"))
                            self.clients[ws]["rtt_ms"] = rtt
                            self.refresh_judge_meta()
                            await self.broadcast_json({"type": "judges_update", "judge_meta": self.judge_meta})
                        except (TypeError, ValueError):
                            pass
                    elif mtype == "click":
                        j = data.get("judge") or self.clients[ws].get("judge") or 1
                        action = data.get("action", "")
                        ok = await self.inject_judge_action(int(j), action)
                        await ws.send_str(json.dumps({"type": "ack", "ok": ok, "action": action}))
                    elif mtype == "sim_hit":
                        target = str(data.get("target", "red"))
                        force = int(data.get("force", 25))
                        if target in ("blue", "red"):
                            await self.inject_body_hit(target, force, "SIM->TK")
                    elif mtype == "set_mode":
                        if self.set_mode(str(data.get("mode", ""))):
                            await self.broadcast_status()
                    elif mtype == "set_survivor_force":
                        try:
                            self.survivor_hit_force = max(10, min(99, int(data.get("force", 35))))
                            await self.broadcast_status()
                        except ValueError:
                            pass
                    elif mtype == "set_debug_threshold":
                        try:
                            self.debug_threshold = max(5, min(60, int(data.get("threshold", 20))))
                            await self.broadcast_status()
                        except ValueError:
                            pass
                    elif mtype == "debug_cmd":
                        self.send_debug_command(str(data.get("cmd", "")))
                    elif mtype == "reset_diag":
                        for k in ("blue", "red"):
                            st = self.diag[k]["state"]
                            self.diag[k] = make_sensor_diag()
                            self.diag[k]["state"] = st
                            self.state_history[k].clear()
                        self.recent_hits.clear()
                        self.raw_log.clear()
                        await self.broadcast_status()
                elif msg.type == WSMsgType.ERROR:
                    log.debug("WebSocket error: %s", ws.exception())
        finally:
            self.clients.pop(ws, None)
            await self.broadcast_status()

        return ws


async def run_server(args):
    vjudges = {int(x) for x in args.virtual_judges.split(",") if x.strip() in ("1", "2", "3")}
    bridge = HybridBridge(args.real_port, args.virtual_port, args.baud, vjudges)
    bridge.loop = asyncio.get_running_loop()
    bridge.setup_pty()
    bridge.loop.add_reader(bridge.master_fd, bridge.on_pty_readable)

    app = web.Application()
    app.router.add_get("/", bridge.handle_index)
    app.router.add_get("/ws", bridge.handle_ws)
    app.router.add_get("/export-log", bridge.handle_export_log)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", args.http_port)
    await site.start()

    log.info("============================================================")
    log.info("  TK-Strike Bridge PRO (Ibrida + Survivor + Debug) AVVIATO!")
    log.info("  Web-App Android / PC : http://<IP-RASPBERRY>:%d", args.http_port)
    log.info("  Porta per TK-Strike  : %s", args.virtual_port)
    log.info("  Antenna reale        : %s (auto-connect)", args.real_port)
    log.info("============================================================")

    t_ant = asyncio.create_task(bridge.antenna_watcher_loop())
    t_hb = asyncio.create_task(bridge.heartbeat_loop())

    stop_event = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        bridge.loop.add_signal_handler(sig, stop_event.set)

    try:
        await stop_event.wait()
    finally:
        t_ant.cancel()
        t_hb.cancel()
        if bridge.master_fd is not None:
            bridge.loop.remove_reader(bridge.master_fd)
        bridge._close_antenna()
        bridge.cleanup_pty()
        await runner.cleanup()


def main():
    p = argparse.ArgumentParser(description="Daedo TK-Strike Gen2 Hybrid / Survivor / Debug Bridge")
    p.add_argument("--real-port", default="/dev/ttyACM0")
    p.add_argument("--virtual-port", default="/dev/ttyUSB9")
    p.add_argument("--baud", type=int, default=38400)
    p.add_argument("--http-port", type=int, default=8080)
    p.add_argument("--virtual-judges", default="1,2,3")
    p.add_argument("--debug", action="store_true")
    args = p.parse_args()
    if args.debug:
        log.setLevel(logging.DEBUG)
    asyncio.run(run_server(args))


if __name__ == "__main__":
    main()
