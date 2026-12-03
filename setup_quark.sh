#!/usr/bin/env bash
set -euo pipefail

CONF="${RCLONE_CONFIG:-./rclone.conf}"
REMOTE="${QUARK_REMOTE:-quark}"
ALIST_PORT="${ALIST_PORT:-5244}"
ALIST_USER="${ALIST_WEBDAV_USER:-admin}"
ALIST_PASS="${ALIST_WEBDAV_PASS:-}"

if [[ -z "$ALIST_PASS" ]]; then
  echo "ERROR: Set ALIST_WEBDAV_PASS before running this script."
  echo "Example: ALIST_WEBDAV_PASS='your-password' bash $0"
  exit 1
fi

mkdir -p "$(dirname "$CONF")"
echo ">>> Configuring rclone WebDAV remote '${REMOTE}:' -> http://127.0.0.1:${ALIST_PORT}/dav/quark"
rclone --config "$CONF" config create "$REMOTE" webdav \
  url="http://127.0.0.1:${ALIST_PORT}/dav/quark" \
  vendor=other \
  user="$ALIST_USER" \
  pass="$ALIST_PASS"
chmod 600 "$CONF"

echo ">>> Testing Quark Drive listing via AList WebDAV:"
rclone --config "$CONF" lsd "${REMOTE}:" || echo "Note: Ensure AList is running on port ${ALIST_PORT} with /quark storage mounted."
