#!/bin/sh
# Configure one or two connected HDMI outputs for the local X server.
# This intentionally discovers connectors at boot: a Pi may be deployed with
# either one display or a two-display extended desktop.
set -eu

display=${DISPLAY:-:0}
mode=${X_DISPLAY_MODE:-1920x1080}
rate=${X_DISPLAY_RATE:-50}
attempt=0

while [ "${attempt}" -lt 20 ]; do
  outputs=$( /usr/bin/xrandr --display "${display}" --query 2>/dev/null \
    | /usr/bin/awk '$2 == "connected" { print $1 }' )

  if [ -n "${outputs}" ]; then
    # xrandr connector names contain no whitespace.  Only the first two
    # connected displays are part of the supported production layout.
    set -- ${outputs}
    if /usr/bin/xrandr --display "${display}" --output "$1" \
      --mode "${mode}" --rate "${rate}" --primary --pos 0x0; then
      if [ "$#" -eq 1 ] || /usr/bin/xrandr --display "${display}" --output "$2" \
        --mode "${mode}" --rate "${rate}" --pos 1920x0; then
        exit 0
      fi
    fi
  fi

  attempt=$((attempt + 1))
  sleep 1
done

echo "No connected HDMI output could be configured on ${display}." >&2
exit 1
