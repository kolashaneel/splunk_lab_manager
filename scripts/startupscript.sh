#!/bin/bash
set -euo pipefail

# --- Resolve Product Mode: CLI arg -> GCP metadata -> default 'enterprise' ---
SPLUNK_PRODUCT="${1:-}"
if [[ -z "$SPLUNK_PRODUCT" ]]; then
  SPLUNK_PRODUCT=$(curl -fsS --max-time 2 -H "Metadata-Flavor: Google" \
    "http://metadata.google.internal/computeMetadata/v1/instance/attributes/splunk-product" \
    2>/dev/null | tr '[:upper:]' '[:lower:]' | tr -d '\r\n' || true)
fi
SPLUNK_PRODUCT="${SPLUNK_PRODUCT:-enterprise}"

# --- Product-Specific Configuration ---
if [[ "$SPLUNK_PRODUCT" == "uf" ]]; then
  PRODUCT_LABEL="Splunk Universal Forwarder"
  FLAG_FILE="/etc/splunk_uf_installed_flag"
  SPLUNK_HOME="/opt/splunkforwarder"
  SPLUNK_USER="splunkfwd"
  SPLUNK_GROUP="splunkfwd"
  DOWNLOAD_PAGE="https://www.splunk.com/en_us/download/universal-forwarder.html"
  URL_REGEX='https://download\.splunk\.com/products/universalforwarder/releases/[^"'"'"' <>]+/linux/[^"'"'"' <>]+(amd64|x86_64)\.(tgz|tar\.gz)'
else
  PRODUCT_LABEL="Splunk Enterprise"
  FLAG_FILE="/etc/splunk_installed_flag"
  SPLUNK_HOME="/opt/splunk"
  SPLUNK_USER="splunk"
  SPLUNK_GROUP="splunk"
  DOWNLOAD_PAGE="https://www.splunk.com/en_us/download/splunk-enterprise.html"
  URL_REGEX='https://download\.splunk\.com/products/splunk/releases/[^"'"'"' <>]+/linux/[^"'"'"' <>]+(amd64|x86_64)\.(tgz|tar\.gz)'
fi

ADMIN_USER="admin"
ADMIN_PASS="splunk@123"

# Optional: hardcode a direct .tar.gz / .tgz URL (or gs:// bucket URL)
SPLUNK_TAR_URL=""

# --- Total Time & Status Helpers ---
SCRIPT_START=$SECONDS

format_time() {
  printf "%dm %02ds" $(($1 / 60)) $(($1 % 60))
}

set_status() {
  echo ""
  echo "============================================================"
  echo "[STATUS] $1"
  echo "============================================================"
  curl -s --max-time 2 -X PUT --data "$1" -H "Metadata-Flavor: Google" \
    "http://metadata.google.internal/computeMetadata/v1/instance/guest-attributes/splunk/status" \
    >/dev/null 2>&1 || true
}

trap 'set_status "FAILED at line $LINENO (Total time: $(format_time $((SECONDS - SCRIPT_START))))"' ERR

# --- One-time execution check ---
if [[ -f "$FLAG_FILE" ]]; then
  echo "[STATUS] Startup script has already run for ${PRODUCT_LABEL}. Exiting."
  exit 0
fi

# 1. Resolve tarball URL: hardcoded -> GCP instance metadata -> scrape latest
set_status "STEP 1/6: Resolving ${PRODUCT_LABEL} tarball URL"
if [[ -z "$SPLUNK_TAR_URL" ]]; then
  SPLUNK_TAR_URL=$(curl -fsS --max-time 2 -H "Metadata-Flavor: Google" \
    "http://metadata.google.internal/computeMetadata/v1/instance/attributes/splunk-tar-url" \
    2>/dev/null | tr -d '\r\n' || true)
fi

if [[ -z "$SPLUNK_TAR_URL" ]]; then
  SPLUNK_HTML=$(curl -4 --http1.1 -fsSL --connect-timeout 5 --max-time 15 \
    "$DOWNLOAD_PAGE" || true)
  SPLUNK_TAR_URL=$(printf '%s\n' "$SPLUNK_HTML" \
    | grep -oE "$URL_REGEX" \
    | awk 'NR==1 { print }' || true)
fi

if [[ -z "$SPLUNK_TAR_URL" ]]; then
  echo "[ERROR] Could not resolve ${PRODUCT_LABEL} .tgz/.tar.gz URL." >&2
  exit 1
fi
echo "[INFO] Using archive: $SPLUNK_TAR_URL"

# 2. Create non-root group, user, and target directory
set_status "STEP 2/6: Creating '${SPLUNK_USER}' user and group"
groupadd -f "$SPLUNK_GROUP"
id -u "$SPLUNK_USER" &>/dev/null || useradd -g "$SPLUNK_GROUP" -s /bin/bash -d "$SPLUNK_HOME" -M "$SPLUNK_USER"
install -d -o "$SPLUNK_USER" -g "$SPLUNK_GROUP" "$SPLUNK_HOME"
echo "[INFO] User '$SPLUNK_USER' and '$SPLUNK_HOME' are ready."

# 3. Stream download directly into tar AS the target user (skips /tmp and chown -R)
set_status "STEP 3/6: Downloading and extracting to $SPLUNK_HOME"
if command -v pigz >/dev/null 2>&1; then
  DECOMP_OPT=(-I pigz)
  echo "[INFO] Using multi-threaded pigz for extraction."
else
  DECOMP_OPT=(-z)
fi

if [[ "$SPLUNK_TAR_URL" == gs://* ]]; then
  gcloud storage cat "$SPLUNK_TAR_URL" \
    | runuser -u "$SPLUNK_USER" -- tar -x "${DECOMP_OPT[@]}" -f - \
        -C "$SPLUNK_HOME" --strip-components=1 \
        --checkpoint=5000 \
        --checkpoint-action=echo="[INFO] Extracted %u records..."
else
  curl -4 --http1.1 -fsSL "$SPLUNK_TAR_URL" \
    | runuser -u "$SPLUNK_USER" -- tar -x "${DECOMP_OPT[@]}" -f - \
        -C "$SPLUNK_HOME" --strip-components=1 \
        --checkpoint=5000 \
        --checkpoint-action=echo="[INFO] Extracted %u records..."
fi
echo "[INFO] Download and extraction complete."

# 4. Pre-seed initial admin credentials
set_status "STEP 4/6: Seeding admin credentials"
install -d -o "$SPLUNK_USER" -g "$SPLUNK_GROUP" "${SPLUNK_HOME}/etc/system/local"
cat <<EOF > "${SPLUNK_HOME}/etc/system/local/user-seed.conf"
[user_info]
USERNAME = ${ADMIN_USER}
PASSWORD = ${ADMIN_PASS}
EOF
chown "${SPLUNK_USER}:${SPLUNK_GROUP}" "${SPLUNK_HOME}/etc/system/local/user-seed.conf"
chmod 600 "${SPLUNK_HOME}/etc/system/local/user-seed.conf"
echo "[INFO] Credentials seeded."

# 5. Accept license, enable init.d boot-start, and write clean non-root init script
set_status "STEP 5/6: Enabling init.d boot-start"
"${SPLUNK_HOME}/bin/splunk" enable boot-start \
  -systemd-managed 0 \
  -user "$SPLUNK_USER" \
  --accept-license \
  --answer-yes \
  --no-prompt

cat <<EOF > /etc/init.d/splunk
#!/bin/sh
### BEGIN INIT INFO
# Provides:          splunk
# Required-Start:    \$local_fs \$network \$remote_fs \$syslog
# Required-Stop:     \$local_fs \$network \$remote_fs \$syslog
# Default-Start:     2 3 4 5
# Default-Stop:      0 1 6
# Short-Description: Start ${PRODUCT_LABEL} at boot time
# Description:       Manage ${PRODUCT_LABEL} service as a non-root user
### END INIT INFO

RETVAL=0
USER=${SPLUNK_USER}
SPLUNK_HOME=${SPLUNK_HOME}

splunk_start() {
  echo "Starting ${PRODUCT_LABEL}..."
  su - "\${USER}" -c "\"\${SPLUNK_HOME}/bin/splunk\" start --no-prompt --answer-yes"
  RETVAL=\$?
}

splunk_stop() {
  echo "Stopping ${PRODUCT_LABEL}..."
  su - "\${USER}" -c "\"\${SPLUNK_HOME}/bin/splunk\" stop"
  RETVAL=\$?
}

splunk_restart() {
  echo "Restarting ${PRODUCT_LABEL}..."
  su - "\${USER}" -c "\"\${SPLUNK_HOME}/bin/splunk\" restart"
  RETVAL=\$?
}

splunk_status() {
  echo "${PRODUCT_LABEL} status:"
  su - "\${USER}" -c "\"\${SPLUNK_HOME}/bin/splunk\" status"
  RETVAL=\$?
}

case "\$1" in
  start)   splunk_start ;;
  stop)    splunk_stop ;;
  restart) splunk_restart ;;
  status)  splunk_status ;;
  *)
    echo "Usage: \$0 {start|stop|restart|status}"
    exit 1
    ;;
esac

exit \$RETVAL
EOF
chmod 755 /etc/init.d/splunk
systemctl daemon-reload
echo "[INFO] init.d boot-start configured."

# 6. Start Splunk via init.d and verify
set_status "STEP 6/6: Starting ${PRODUCT_LABEL} service"
/etc/init.d/splunk start
pgrep -u "$SPLUNK_USER" -x splunkd >/dev/null
echo "[INFO] splunkd is running under user '$SPLUNK_USER'."

# --- Mark setup complete and report total time ---
touch "$FLAG_FILE"
TOTAL_TIME=$(format_time $((SECONDS - SCRIPT_START)))
set_status "DONE (Total time: ${TOTAL_TIME})"