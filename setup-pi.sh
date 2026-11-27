#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# TK-Strike Linux ARM64 Port & Setup Tool
# Compatible with Raspberry Pi OS (Debian 12 "Bookworm", 64-bit Desktop)
# ==============================================================================

if [ "$(id -u)" -eq 0 ]; then
  echo "ERROR: Do not run this script as root/sudo."
  echo "Run it with your standard user: bash setup-pi.sh"
  exit 1
fi

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="$HOME/tkStrikeGen2"
ARCH="$(uname -m)"
DPKG_ARCH="$(dpkg --print-architecture)"

echo "============================================================"
echo "  TK-Strike Gen2 - Linux ARM64 Installer ($ARCH / $DPKG_ARCH)"
echo "============================================================"

if [ ! -d "$SRC_DIR/app" ] || [ ! -f "$SRC_DIR/app/tkStrikeGen2-jfx.jar" ]; then
  echo ""
  echo "ERROR: 'app/' folder not found in $SRC_DIR."
  echo "Please copy your licensed 'app/' directory next to setup-pi.sh first."
  echo "See README.md for details."
  exit 1
fi

# 1. Install files to user home directory
echo ""
echo "[1/6] Installing application files to $INSTALL_DIR ..."
if [ "$SRC_DIR" != "$INSTALL_DIR" ]; then
  mkdir -p "$INSTALL_DIR/app/log" "$INSTALL_DIR/app/work"
  if [ -f "$INSTALL_DIR/app/db/tkStrike30.mv.db" ]; then
    echo "  -> Existing database detected in $INSTALL_DIR/app/db/, keeping user data intact."
    cp -a "$SRC_DIR/app/tkStrikeGen2-jfx.jar" "$SRC_DIR/app/tkStrikeGen2.cfg" "$INSTALL_DIR/app/"
    cp -a "$SRC_DIR/app/lib" "$INSTALL_DIR/app/"
  else
    cp -a "$SRC_DIR/app" "$INSTALL_DIR/"
  fi
  cp -f "$SRC_DIR/run-tkstrike.sh" "$INSTALL_DIR/run-tkstrike.sh"
  [ -f "$SRC_DIR/tkStrikeGen2.png" ] && cp -f "$SRC_DIR/tkStrikeGen2.png" "$INSTALL_DIR/tkStrikeGen2.png"
  [ -f "$SRC_DIR/tkStrikeGen2.ico" ] && cp -f "$SRC_DIR/tkStrikeGen2.ico" "$INSTALL_DIR/tkStrikeGen2.ico"
else
  mkdir -p "$INSTALL_DIR/app/log" "$INSTALL_DIR/app/work"
fi
chmod +x "$INSTALL_DIR/run-tkstrike.sh"

# Ensure serial override property exists for Linux USB CDC/ACM
printf 'tkStrike.serialNamePattern = ^/dev/tty(USB|ACM)\n' > "$INSTALL_DIR/app/work/tkStrike-ext.properties"

# 2. System dependencies (audio, GTK3, native jSSC, tools)
echo ""
echo "[2/6] Installing system dependencies (ffmpeg, libgtk-3-0, libjssc-java, curl, jq) ..."
sudo apt-get update
sudo apt-get install -y ffmpeg libgtk-3-0 libjssc-java curl ca-certificates gnupg jq

# Disable ModemManager to prevent USB serial port interference
sudo systemctl stop ModemManager 2>/dev/null || true
sudo systemctl disable ModemManager 2>/dev/null || true

# 3. Native Java 8 + JavaFX 8 ARM64 (Azul Zulu 8 FX)
echo ""
echo "[3/6] Installing native Java 8 + JavaFX 8 for $DPKG_ARCH ..."
if [ "$DPKG_ARCH" = "arm64" ]; then
  ZULU_URL="$(curl -fsSL "https://api.azul.com/metadata/v1/zulu/packages?java_version=8&os=linux&arch=arm&hw_bitness=64&javafx_bundled=true&archive_type=deb&release_status=ga&availability_type=ca&latest=true" | jq -r '.[0].download_url' 2>/dev/null || true)"
  if [ -z "$ZULU_URL" ] || [ "$ZULU_URL" = "null" ]; then
    ZULU_URL="https://cdn.azul.com/zulu/bin/zulu8.98.0.201-ca-fx-jdk8.0.514-linux_arm64.deb"
  fi
  echo "  -> Downloading Azul Zulu 8 FX ARM64 package..."
  TMP_DEB="/tmp/zulu8-fx-arm64.deb"
  curl -fSL "$ZULU_URL" -o "$TMP_DEB"
  sudo apt-get install -y "$TMP_DEB"
  rm -f "$TMP_DEB"
else
  sudo mkdir -p /etc/apt/keyrings
  curl -fsSL https://download.bell-sw.com/pki/GPG-KEY-bellsoft | gpg --dearmor | sudo tee /etc/apt/keyrings/bellsoft.gpg > /dev/null
  echo "deb [arch=${DPKG_ARCH} signed-by=/etc/apt/keyrings/bellsoft.gpg] https://apt.bell-sw.com/ stable main" | sudo tee /etc/apt/sources.list.d/bellsoft.list > /dev/null
  sudo apt-get update
  sudo apt-get install -y bellsoft-java8-full
fi

# Verify JavaFX presence
JFX_PATH="$(find /usr/lib/jvm /opt/liberica-jdk8-full -maxdepth 5 -name 'jfxrt.jar' 2>/dev/null | head -n 1 || true)"
if [ -z "$JFX_PATH" ]; then
  echo "ERROR: JavaFX runtime (jfxrt.jar) not found after installation."
  exit 1
fi
echo "  -> JavaFX 8 found: $JFX_PATH"

# 4. Native Linux Serial Library Setup (libjssc-java)
echo ""
echo "[4/6] Configuring Debian native jSSC serial library ..."
LIB_DIR="$INSTALL_DIR/app/lib"
if [ -f "/usr/share/java/jssc.jar" ]; then
  [ -f "$LIB_DIR/jssc-2.8.0.jar" ] && [ ! -f "$LIB_DIR/jssc-2.8.0.jar.orig" ] && cp "$LIB_DIR/jssc-2.8.0.jar" "$LIB_DIR/jssc-2.8.0.jar.orig"
  cp -f /usr/share/java/jssc.jar "$LIB_DIR/jssc-2.8.0.jar"
  rm -f "$LIB_DIR/jssc-2.9.6.jar" "$LIB_DIR/native-lib-loader-2.5.0.jar" "$LIB_DIR/native-lib-loader-2.4.2.jar"
fi

# 5. User permissions (dialout) & Graphic Server (X11)
echo ""
echo "[5/6] Configuring serial permissions (dialout) and display server (X11) ..."
NEED_REBOOT=0

if ! id -nG "$USER" | grep -qw dialout; then
  sudo usermod -aG dialout "$USER"
  echo "  -> User '$USER' added to dialout group."
  NEED_REBOOT=1
else
  echo "  -> User '$USER' is already in dialout group."
fi

if command -v raspi-config >/dev/null 2>&1; then
  if sudo raspi-config nonint do_wayland W1 2>/dev/null; then
    echo "  -> Display server set to X11 (optimal for JavaFX 8 and dual-screen HDMI)."
    NEED_REBOOT=1
  fi
fi

# 6. Desktop shortcut creation
echo ""
echo "[6/6] Creating desktop and menu launchers ..."
ICON_FILE="$INSTALL_DIR/tkStrikeGen2.png"
[ ! -f "$ICON_FILE" ] && ICON_FILE="$INSTALL_DIR/tkStrikeGen2.ico"

DESKTOP_CONTENT="[Desktop Entry]
Type=Application
Name=Daedo TK-Strike Gen2
Comment=TK-Strike Scoring System on Linux ARM64
Exec=$INSTALL_DIR/run-tkstrike.sh
Icon=$ICON_FILE
Path=$INSTALL_DIR/app
Terminal=false
Categories=Utility;Sports;
StartupNotify=true
"

mkdir -p "$HOME/.local/share/applications"
printf '%s' "$DESKTOP_CONTENT" > "$HOME/.local/share/applications/tkstrike.desktop"
chmod +x "$HOME/.local/share/applications/tkstrike.desktop"

if [ -d "$HOME/Desktop" ]; then
  printf '%s' "$DESKTOP_CONTENT" > "$HOME/Desktop/TK-Strike.desktop"
  chmod +x "$HOME/Desktop/TK-Strike.desktop"
  if command -v gio >/dev/null 2>&1; then
    gio set "$HOME/Desktop/TK-Strike.desktop" metadata::trusted true 2>/dev/null || true
  fi
fi

echo ""
echo "============================================================"
echo "  INSTALLATION COMPLETE!"
echo "============================================================"
echo "Installed to : $INSTALL_DIR"
echo "JavaFX 8 at  : $JFX_PATH"
echo ""
if [ "$NEED_REBOOT" -eq 1 ]; then
  echo "IMPORTANT: Please reboot your Raspberry Pi to activate"
  echo "           X11 and serial port group permissions (dialout):"
  echo ""
  echo "    sudo reboot"
  echo ""
fi
echo "After reboot:"
echo "  - Double click 'Daedo TK-Strike Gen2' on your Desktop"
echo "  - Or run from terminal:  $INSTALL_DIR/run-tkstrike.sh"
