#!/bin/sh
# Run under xvfb-run. Use a private Compose project and only synthetic data.
set -eu
cd "$(dirname -- "$0")/.."
scratch=$(mktemp -d)
export COMPOSE_PROJECT_NAME="hoardon-smoke-$$"
export TRACKER_GAME_DIR="$scratch/Test Game" TRACKER_DATA_DIR="$scratch/state"
export TRACKER_REPORTS_DIR="$TRACKER_GAME_DIR/Reports"
export TRACKER_UID="$(id -u)" TRACKER_GID="$(id -g)"
export TRACKER_XAUTH="$scratch/display.xauth"
cleanup() {
    docker compose --profile '*' down --remove-orphans --rmi local || true
    rm -rf "$scratch"
}
trap cleanup EXIT
mkdir -p "$TRACKER_GAME_DIR/ChatLogs" "$TRACKER_REPORTS_DIR" "$TRACKER_DATA_DIR"
cp tests/fixtures/combat.txt "$TRACKER_GAME_DIR/ChatLogs/Chat-26-01-05.log"
touch "$TRACKER_XAUTH"
xauth nlist "$DISPLAY" | sed 's/^..../ffff/' | xauth -f "$TRACKER_XAUTH" nmerge -
test -s "$TRACKER_XAUTH"

docker compose --profile '*' config -q
docker compose --profile '*' build
sh docker-hoardon.sh cli logs | grep -F /game/ChatLogs/Chat-26-01-05.log
docker compose run --rm -T cli import --session demo --player Clover --zone Test --build demo \
    --log /game/ChatLogs/Chat-26-01-05.log
test -s "$TRACKER_DATA_DIR/gorgon.sqlite3"
docker compose run --rm -T cli corpses --session demo | grep -F '#11 Bat'
docker compose run --rm -T --entrypoint /usr/bin/python3 cli -c '
import os
assert os.getuid() != 0
assert "DISPLAY" not in os.environ
for directory in ("/game/ChatLogs", "/game/Reports"):
    assert os.statvfs(directory).f_flag & os.ST_RDONLY
'
docker compose run --rm -T --entrypoint /usr/bin/python3 -w /opt/tracker ocr -c 'import hoardon.capture.ocr'
docker compose run --rm -T --entrypoint /usr/bin/python3 -w /opt/tracker \
    -v "$PWD/tests:/opt/tracker/tests:ro" -e TRACKER_TEST_GUI=1 \
    desktop -m unittest -v tests.test_desktop.DesktopTests.test_launch
