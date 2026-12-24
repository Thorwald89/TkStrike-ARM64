# TkStrike-ARM64

![Toolkit Preview](assets/images/preview.jpg)

Toolkit for running scoring software environments natively on **Raspberry Pi 4 / 5 (Linux ARM64)**, complete with a **Hybrid Android Wi-Fi Judge Bridge**, **Survivor Mode**, and **Hardware Debug PRO** dashboard.

## Overview
This repository provides automated setup scripts, environment wrappers, and a transparent serial bridge to configure a native 64-bit Linux runtime on Raspberry Pi OS (Debian 12 Bookworm) for electronic scoring systems using USB transceiver hardware.

### Key Features (v2.0.0)
- **Native ARM64 Runtime:** Automated setup with Azul Zulu 8 FX (`arm64`), Debian native `libjssc-java` JNI serial library, X11 display configuration, and `dialout` serial permissions.
- **UI & Screen Scaling:** Supports `-Dglass.gtk.uiScale` (`--scale 0.85`), compact window heights, and an X11 `fix-screen.sh` helper for HD/720p TVs.
- **🎮 Hybrid Android Wi-Fi Judge Bridge (`judge-bridge/`):** Bridges the real USB antenna (`/dev/ttyACM0`) to a virtual serial port (`/dev/ttyUSB9`) while serving an offline mobile Web-App (`http://<PI-IP>:8080`) so Android/iOS devices act as wireless judge controllers (A1/A2/A3) alongside real electronic chest protectors.
- **🛡️ Survivor Mode:** Allows running a match with **only one working electronic chest protector** (Blue or Red) by emulating online/healthy status for the missing/faulty unit and enabling a virtual body-kick button on Android judges.
- **🔧 Hardware Debug PRO:** Real-time diagnostics dashboard for antenna, transmitters, and chest protectors:
  - Raw live status (`GREEN` / `YELLOW` open sensor / `RED` offline), 60-second stability percentages, and state-flap counter with **audio beep** (ideal for RJ45 cable wiggle tests).
  - Live impact force meter (`0–50`) with configurable threshold line, MAX/AVG stats, and hit history to test sensor zones.
  - Android judge check with live Wi-Fi latency (`ms`) and last button pressed.
  - Quick hit simulator (test scoring, audio, and scoreboard without wearing protectors) and `.txt` diagnostic report export (`/export-log`).

## Disclaimer
This project does not distribute or redistribute proprietary binaries, application libraries, databases, or copyrighted assets. It uses a **"Bring Your Own Binaries" (BYOB)** model: users must supply their own legally acquired application directory.

## Requirements
- Raspberry Pi 4 (2 GB+ RAM) or Raspberry Pi 5
- Raspberry Pi OS 64-bit (Debian 12 Bookworm with Desktop)
- X11 display server (configured automatically by the installer)

## Directory Structure
```text
TkStrike-ARM64/
├── app/                         <-- User-supplied licensed application folder (ignored by Git)
├── assets/images/preview.jpg
├── judge-bridge/
│   ├── bridge.py                <-- Hybrid serial bridge + WebSocket/HTTP server (port 8080)
│   ├── index.html               <-- Offline Web-App (Joystick / Survivor / Debug PRO)
│   ├── install-bridge.sh        <-- One-shot systemd + UI scaling + desktop icon installer
│   └── RIEPILOGO-MODIFICHE.txt
├── .gitattributes
├── .gitignore
├── LICENSE
├── README.md
├── setup-pi.sh
└── run-tkstrike.sh
```

---

## Setup Instructions (English)

### 1. Base Native Installation
1. Clone this repository on the Raspberry Pi:
   ```bash
   git clone https://github.com/Thorwald89/TkStrike-ARM64.git
   cd TkStrike-ARM64
   ```
2. Copy your legally acquired application directory (`app/`) into the repository folder.
3. Run the base installer (without `sudo`):
   ```bash
   bash setup-pi.sh
   ```
4. Reboot when prompted:
   ```bash
   sudo reboot
   ```
5. Launch the application from the Desktop icon or via terminal:
   ```bash
   ~/tkStrikeGen2/run-tkstrike.sh
   ```
   *(Optional flags: `--scale 0.8` for UI scaling, `--sw` for JavaFX software rendering.)*

### 2. Hybrid Android Judge Bridge, Survivor & Debug PRO
1. Run the bridge installer (without `sudo`):
   ```bash
   bash ~/TkStrike-ARM64/judge-bridge/install-bridge.sh
   ```
2. Launch using the **`TK-Strike Ibrido (Android)`** Desktop icon (or `~/tkStrikeGen2/run-tkstrike-hybrid.sh`).
3. Configure judge IDs `990001`, `990002`, `990003` in *Configuration → Network Configuration*.
4. Open Chrome on Android devices (same Wi-Fi, 5 GHz recommended) at:
   ```text
   http://raspberrypi.local:8080
   ```

---

## Istruzioni (Italiano)

### 1. Installazione base nativa su Raspberry Pi 4 / 5
1. Clona il repository sul Raspberry Pi:
   ```bash
   git clone https://github.com/Thorwald89/TkStrike-ARM64.git
   cd TkStrike-ARM64
   ```
2. Inserisci la tua cartella `app/` con regolare licenza d'uso dentro la cartella del repository.
3. Esegui l'installazione (senza `sudo`):
   ```bash
   bash setup-pi.sh
   ```
4. Riavvia il Raspberry Pi:
   ```bash
   sudo reboot
   ```
5. Avvia il programma dall'icona sul Desktop oppure con `~/tkStrikeGen2/run-tkstrike.sh`.

### 2. Bridge Android Wi-Fi (Modalità Ibrida, Survivor e Debug PRO)
1. Installa il servizio Bridge + fix dimensioni finestra (senza `sudo`):
   ```bash
   bash ~/TkStrike-ARM64/judge-bridge/install-bridge.sh
   ```
2. Avvia sempre dall'icona **`TK-Strike Ibrido (Android)`** sul Desktop (il servizio `tkstrike-bridge.service` parte in automatico all'avvio del Raspberry).
3. In *Configuration → Network Configuration* imposta gli arbitri (1, 2 o 3) con ID **`990001`**, **`990002`**, **`990003`**, lascia i sensori corpetto abilitati e premi **Connect / Save**.
4. In *Configuration → Rules* verifica **Head Points = `3`**, **Body Tech Points = `2`**, **Head Tech Points = `3`** (o `2` per WT standard).
5. Apri Chrome sugli smartphone Android (o dal PC sulla stessa rete Wi-Fi, meglio 5 GHz) all'indirizzo:
   ```text
   http://raspberrypi.local:8080
   ```
   - **🎮 Joystick:** scegli **A1 / A2 / A3**, schermo intero `⛶` (`PUGNO +1`, `TESTA +3`, `ROTAZIONE +2/+3`, `TESTA + ROT.`).
   - **🛡️ Survivor:** seleziona quale corazza è reale per combattere anche con un solo sensore/corpetto funzionante.
   - **🔧 Debug:** diagnostica live di antenna, trasmettitori e corazze (stabilità 60s, sbalzi stato + beep sonoro per test cavo RJ45, barra forza + soglia, ping Wi-Fi arbitri, simulatore colpi, export report `.txt`).
6. Se la finestra risulta ancora grande su TV 720p/1366×768:
   ```bash
   ~/tkStrikeGen2/fix-screen.sh 1.25
   ```
   *(per ripristinare: `~/tkStrikeGen2/fix-screen.sh --reset`).*
