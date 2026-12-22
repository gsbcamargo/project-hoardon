#!/bin/sh
set -eu
tracker_dir=$(dirname -- "$0")
if [ -x /usr/bin/python3 ]; then
    exec /usr/bin/python3 -B "$tracker_dir/desktop.py" "$@"
fi
exec python3 -B "$tracker_dir/desktop.py" "$@"
