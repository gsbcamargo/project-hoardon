#!/bin/sh
set -eu

service=desktop
case ${1:-} in
    cli|desktop|ocr) service=$1; shift ;;
    -h|--help)
        echo 'Usage: ./docker-hoardon.sh [desktop|cli|ocr] [tracker arguments...]'
        echo 'Set TRACKER_GAME_DIR to the absolute path containing ChatLogs if detection fails.'
        exit 0 ;;
esac

fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

cd "$(dirname -- "$0")"
docker compose version >/dev/null || fail 'Install Docker Engine and the Compose plugin.'
if [ -z "${TRACKER_GAME_DIR:-}" ]; then
    command -v python3 >/dev/null || fail 'Set TRACKER_GAME_DIR or install Python 3 for log detection.'
    TRACKER_GAME_DIR=$(python3 -B -c 'from hoardon.game.paths import find_chat_logs
logs = find_chat_logs()
if logs:
    print(logs[0].parent.parent)')
fi
[ -n "$TRACKER_GAME_DIR" ] && [ -d "$TRACKER_GAME_DIR/ChatLogs" ] ||
    fail 'No ChatLogs directory found. Set TRACKER_GAME_DIR to its parent directory.'
export TRACKER_GAME_DIR
export TRACKER_UID="$(id -u)" TRACKER_GID="$(id -g)"
export TRACKER_DATA_DIR="${TRACKER_DATA_DIR:-$PWD/docker-data}"
if [ -z "${TZ:-}" ]; then
    if [ -s /etc/timezone ]; then
        TZ=$(cat /etc/timezone)
    else
        TZ=$(readlink -f /etc/localtime || true)
        TZ=${TZ##*/zoneinfo/}
    fi
    export TZ="${TZ:-Etc/UTC}"
fi

umask 077
scratch=$(mktemp -d)
cleanup() {
    rm -f "$scratch/display.xauth"
    rmdir "$scratch/Reports" "$scratch"
}
mkdir "$scratch/Reports"
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
# Reports are optional. Never create directories inside the game's data folder.
if [ ! -d "$TRACKER_GAME_DIR/Reports" ] && [ -z "${TRACKER_REPORTS_DIR:-}" ]; then
    export TRACKER_REPORTS_DIR="$scratch/Reports"
fi
if [ "$service" != cli ]; then
    case ${DISPLAY:-} in
        :[0-9]*) ;;
        *) fail 'A local X11 display is required. Use cli for headless tracking.' ;;
    esac
    command -v xauth >/dev/null || fail 'Install xauth on the host to use the desktop.'
    export TRACKER_XAUTH="$scratch/display.xauth"
    touch "$TRACKER_XAUTH"
    # The container has a different hostname. Forward only the selected display's cookie.
    xauth nlist "$DISPLAY" | sed 's/^..../ffff/' | xauth -f "$TRACKER_XAUTH" nmerge -
    [ -s "$TRACKER_XAUTH" ] || fail 'No X11 cookie found. Check DISPLAY and XAUTHORITY.'
fi
mkdir -p "$TRACKER_DATA_DIR"
docker compose run --rm --build "$service" "$@"
