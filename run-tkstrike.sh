#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# TK-Strike Linux ARM64 Native Launcher
# ==============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$SCRIPT_DIR/app"
LOG_DIR="$APP_DIR/log"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/linux-launcher.log"

find_java8_fx() {
  local jfx=""
  for base in /usr/lib/jvm /opt/liberica-jdk8-full; do
    if [ -d "$base" ]; then
      jfx="$(find "$base" -maxdepth 5 -name 'jfxrt.jar' 2>/dev/null | head -n 1 || true)"
      if [ -n "$jfx" ]; then
        local jre_dir
        jre_dir="$(cd "$(dirname "$jfx")/../.." && pwd)"
        if [ -x "$jre_dir/bin/java" ]; then
          echo "$jre_dir/bin/java"
          return 0
        fi
        if [ -x "$jre_dir/../bin/java" ]; then
          echo "$jre_dir/../bin/java"
          return 0
        fi
      fi
    fi
  done
  command -v java || true
}

JAVA_BIN="$(find_java8_fx)"
if [ -z "${JAVA_BIN:-}" ] || [ ! -x "$JAVA_BIN" ]; then
  echo "ERROR: Java 8 with JavaFX runtime not found." >&2
  echo "Please run setup-pi.sh first." >&2
  exit 1
fi

UI_SCALE="${TK_UI_SCALE:-0.85}"
EXTRA_JVM_OPTS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --sw|--software)
      EXTRA_JVM_OPTS+=("-Dprism.order=sw")
      shift
      ;;
    --verbose)
      EXTRA_JVM_OPTS+=("-Dprism.verbose=true")
      shift
      ;;
    --scale)
      UI_SCALE="${2:-0.85}"
      shift 2
      ;;
    *)
      EXTRA_JVM_OPTS+=("$1")
      shift
      ;;
  esac
done

cd "$APP_DIR"

if [ ! -f "tkStrikeGen2.cfg" ]; then
  echo "ERROR: tkStrikeGen2.cfg not found in $APP_DIR" >&2
  exit 1
fi

RAW_CP="$(grep '^app.classpath=' tkStrikeGen2.cfg | cut -d'=' -f2- | tr -d '\r' | sed 's/[[:space:]]*$//')"
CP_LIST="$(printf '%s' "$RAW_CP" | tr -s ' ' ':')"

# Expose /usr/lib/jni for native Debian libjSSC JNI library
export LD_LIBRARY_PATH="/usr/lib/jni:${LD_LIBRARY_PATH:-}"

CP="tkStrikeGen2-jfx.jar:$CP_LIST"

echo "[$(date '+%F %T')] Starting TK-Strike with $JAVA_BIN (uiScale=$UI_SCALE, opts: ${EXTRA_JVM_OPTS[*]:-none})" >> "$LOG_FILE"

if [ -t 1 ]; then
  "$JAVA_BIN" \
    -Xms256m -Xmx1024m \
    -Dfile.encoding=UTF-8 \
    -Dsun.jnu.encoding=UTF-8 \
    -Djdk.gtk.version=3 \
    "-Dglass.gtk.uiScale=$UI_SCALE" \
    ${EXTRA_JVM_OPTS[@]+"${EXTRA_JVM_OPTS[@]}"} \
    -cp "$CP" \
    com.xtremis.daedo.tkstrike.ui.TkStrikeAppMain 2>&1 | tee -a "$LOG_FILE"
else
  exec "$JAVA_BIN" \
    -Xms256m -Xmx1024m \
    -Dfile.encoding=UTF-8 \
    -Dsun.jnu.encoding=UTF-8 \
    -Djdk.gtk.version=3 \
    "-Dglass.gtk.uiScale=$UI_SCALE" \
    ${EXTRA_JVM_OPTS[@]+"${EXTRA_JVM_OPTS[@]}"} \
    -cp "$CP" \
    com.xtremis.daedo.tkstrike.ui.TkStrikeAppMain >> "$LOG_FILE" 2>&1
fi
