#!/bin/sh
# Run a command on the home server.
# Usage: scripts/m14.sh "<command>"     (no argument opens an interactive shell)
# Needs a matching host entry in your SSH config.
set -eu
if [ "$#" -eq 0 ]; then
  exec ssh m14
fi
exec ssh -o BatchMode=yes -o ConnectTimeout=10 m14 "$@"
