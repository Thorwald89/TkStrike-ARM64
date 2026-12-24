#!/usr/bin/env bash
set -euo pipefail

if [ "$(id -u)" -eq 0 ]; then
  echo "ERRORE: NON eseguire con sudo. Lancia: bash install-bridge.sh"
  exit 1
fi

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="$HOME/tkStrikeGen2"
BRIDGE_DIR="$INSTALL_DIR/judge-bridge"

echo "=================================================================="
echo "  Installer All-in-One: TK-Strike Android Bridge + Fix Finestra"
echo "=================================================================="

if [ ! -d "$INSTALL_DIR/app" ]; then
  echo "ERRORE: $INSTALL_DIR/app non trovato. Installa prima TK-Strike sul Raspberry."
  exit 1
fi

echo ""
echo "[1/6] Installazione pacchetti Python Debian (python3-serial, python3-aiohttp)..."
sudo apt-get update
sudo apt-get install -y python3-serial python3-aiohttp x11-xserver-utils

echo ""
echo "[2/6] Copia file bridge in $BRIDGE_DIR ..."
mkdir -p "$BRIDGE_DIR"
cp -f "$SRC_DIR/bridge.py" "$BRIDGE_DIR/bridge.py"
cp -f "$SRC_DIR/index.html" "$BRIDGE_DIR/index.html"
chmod +x "$BRIDGE_DIR/bridge.py"

echo ""
echo "[3/6] Configurazione servizio systemd tkstrike-bridge.service ..."
cat << EOF | sudo tee /etc/systemd/system/tkstrike-bridge.service > /dev/null
[Unit]
Description=Daedo TK-Strike Gen2 Hybrid Judge Bridge (Android Wi-Fi + Antenna Daedo)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 $BRIDGE_DIR/bridge.py --real-port /dev/ttyACM0 --virtual-port /dev/ttyUSB9 --http-port 8080 --virtual-judges 1,2,3
Restart=always
RestartSec=2
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable tkstrike-bridge.service
sudo systemctl restart tkstrike-bridge.service
sleep 1

echo ""
echo "[4/6] Aggiornamento run-tkstrike.sh con scaling UI JavaFX (-Dglass.gtk.uiScale=0.85)..."
if [ -f "$SRC_DIR/../run-tkstrike.sh" ]; then
  cp -f "$SRC_DIR/../run-tkstrike.sh" "$INSTALL_DIR/run-tkstrike.sh"
else
  # Aggiorna il run-tkstrike.sh esistente se copiata solo la cartella judge-bridge
  if ! grep -q 'LD_LIBRARY_PATH="/usr/lib/jni' "$INSTALL_DIR/run-tkstrike.sh"; then
    sed -i '2a export LD_LIBRARY_PATH="/usr/lib/jni:${LD_LIBRARY_PATH:-}"' "$INSTALL_DIR/run-tkstrike.sh"
  fi
  if ! grep -q 'glass.gtk.uiScale' "$INSTALL_DIR/run-tkstrike.sh"; then
    sed -i 's|-Djdk.gtk.version=3|-Djdk.gtk.version=3 -Dglass.gtk.uiScale=${TK_UI_SCALE:-0.85}|g' "$INSTALL_DIR/run-tkstrike.sh"
  fi
fi
chmod +x "$INSTALL_DIR/run-tkstrike.sh"

echo ""
echo "[5/6] Creazione helper schermo X11 (fix-screen.sh) e lanciatore ibrido..."
cat << 'EOF' > "$INSTALL_DIR/fix-screen.sh"
#!/usr/bin/env bash
# Scala l'uscita HDMI principale su X11 se la TV ha risoluzione bassa (es. 1366x768 o 1280x720)
# Uso:
#   ~/tkStrikeGen2/fix-screen.sh          -> applica scala 1.25x (piu' spazio sullo schermo)
#   ~/tkStrikeGen2/fix-screen.sh 1.35     -> scala personalizzata
#   ~/tkStrikeGen2/fix-screen.sh --reset  -> ripristina scala 1x1
set -euo pipefail
OUT="$(xrandr --query | awk '/ connected primary/{print $1; exit}')"
[ -z "$OUT" ] && OUT="$(xrandr --query | awk '/ connected/{print $1; exit}')"
if [ -z "$OUT" ]; then
  echo "Nessun monitor X11 rilevato."
  exit 1
fi
if [ "${1:-}" = "--reset" ]; then
  xrandr --output "$OUT" --scale 1x1
  echo "Ripristinata scala 1x1 su $OUT"
else
  S="${1:-1.25}"
  xrandr --output "$OUT" --scale "${S}x${S}"
  echo "Applicata scala ${S}x${S} su $OUT (per tornare normale: $0 --reset)"
fi
EOF
chmod +x "$INSTALL_DIR/fix-screen.sh"

cat << 'EOF' > "$INSTALL_DIR/run-tkstrike-hybrid.sh"
#!/usr/bin/env bash
set -euo pipefail

INSTALL_DIR="$HOME/tkStrikeGen2"

if ! systemctl is-active --quiet tkstrike-bridge.service; then
  echo "Avvio servizio tkstrike-bridge..."
  sudo systemctl start tkstrike-bridge.service
  sleep 1
fi

# Configura TK-Strike per la porta virtuale del Bridge + finestre compatte
cat << 'PROPS' > "$INSTALL_DIR/app/work/tkStrike-ext.properties"
tkStrike.serialNamePattern = ^/dev/ttyUSB9
tkStrike.configurationMainWindowHeight = 590
tkStrike.matchFinalResultWindowHeight = 550
PROPS

exec "$INSTALL_DIR/run-tkstrike.sh" "$@"
EOF
chmod +x "$INSTALL_DIR/run-tkstrike-hybrid.sh"

# Aggiorna subito anche tkStrike-ext.properties con le altezze compatte
cat << 'PROPS' > "$INSTALL_DIR/app/work/tkStrike-ext.properties"
tkStrike.serialNamePattern = ^/dev/ttyUSB9
tkStrike.configurationMainWindowHeight = 590
tkStrike.matchFinalResultWindowHeight = 550
PROPS

echo ""
echo "[6/6] Creazione icona Desktop 'TK-Strike Ibrido (Android)'..."
ICON_FILE="$INSTALL_DIR/tkStrikeGen2.png"
[ ! -f "$ICON_FILE" ] && ICON_FILE="$INSTALL_DIR/tkStrikeGen2.ico"

DESKTOP_CONTENT="[Desktop Entry]
Type=Application
Name=TK-Strike Ibrido (Android)
Comment=Daedo TK-Strike Gen2 con Corpetti Reali + Joystick Android Wi-Fi
Exec=$INSTALL_DIR/run-tkstrike-hybrid.sh
Icon=$ICON_FILE
Path=$INSTALL_DIR/app
Terminal=false
Categories=Utility;Sports;
StartupNotify=true
"

mkdir -p "$HOME/.local/share/applications"
printf '%s' "$DESKTOP_CONTENT" > "$HOME/.local/share/applications/tkstrike-hybrid.desktop"
chmod +x "$HOME/.local/share/applications/tkstrike-hybrid.desktop"

if [ -d "$HOME/Desktop" ]; then
  printf '%s' "$DESKTOP_CONTENT" > "$HOME/Desktop/TK-Strike-Ibrido.desktop"
  chmod +x "$HOME/Desktop/TK-Strike-Ibrido.desktop"
  if command -v gio >/dev/null 2>&1; then
    gio set "$HOME/Desktop/TK-Strike-Ibrido.desktop" metadata::trusted true 2>/dev/null || true
  fi
fi

PI_IP="$(hostname -I | awk '{print $1}')"
echo ""
echo "=================================================================="
echo "  INSTALLAZIONE COMPLETATA!"
echo "=================================================================="
echo "Stato Bridge         : $(systemctl is-active tkstrike-bridge.service)"
echo "Porta virtuale       : $(ls -l /dev/ttyUSB9 2>/dev/null || echo 'in avvio...')"
echo "URL per Android      : http://${PI_IP}:8080  (oppure http://raspberrypi.local:8080)"
echo ""
echo "COSA FARE ADESSO:"
echo "  1. Fai doppio clic sull'icona 'TK-Strike Ibrido (Android)' sul Desktop."
echo "  2. Se la finestra e' ancora troppo grande sulla TV:"
echo "       ~/tkStrikeGen2/fix-screen.sh 1.25"
echo "     (oppure cambia scala UI: TK_UI_SCALE=0.75 ~/tkStrikeGen2/run-tkstrike-hybrid.sh)"
echo "  3. In TK-Strike -> Configuration -> Network Configuration:"
echo "       Arbitri: 1, 2 o 3 con ID 990001 / 990002 / 990003 -> Connect & Save"
echo "  4. In TK-Strike -> Configuration -> Rules:"
echo "       Head Points = 3 | Body Tech Points = 2 | Head Tech Points = 3"
echo "  5. Sugli smartphone Android apri Chrome su: http://${PI_IP}:8080"
echo ""
echo "Log in tempo reale del Bridge: journalctl -u tkstrike-bridge -f"
