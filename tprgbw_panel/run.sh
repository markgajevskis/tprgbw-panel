#!/bin/sh
# Keeps the panel running: starts it again two seconds after a crash, and passes a stop request on.
cd "$(dirname "$0")" || exit 1

stopping=
trap 'stopping=1; kill -TERM "$child" 2>/dev/null' TERM INT

while [ -z "$stopping" ]; do
  python3 -m panel &
  child=$!
  wait "$child"
  if [ -n "$stopping" ]; then
    wait "$child"  # the first wait ended early because of the signal
  else
    echo "The panel stopped unexpectedly, starting it again." >&2
    sleep 2
  fi
done
