#!/bin/bash
# Build the SST810 Rig UI's Windows installer: installer/Output/SST810-Rig-Setup-<ver>.exe.
#
# The UI (..) is a Modbus client of the rig's PLC and nothing else; it brings its own Python
# (the embeddable CPython, downloaded once into installer/.cache/). The payload, as installed:
#   python\          embeddable CPython
#   ui\              server.py, rigui\, web\, VERSION, SST810Rig.bat/.vbs, AppWindow.ps1
#   rig_config.json  written by the UI at the first save (kept across upgrades)
# Logs and reports go to Documents\SST810 Rig.
#
# WHAT IS BUILT FROM. By default the COMMITTED files (git HEAD); with uncommitted changes in what
# it takes the build STOPS and says which; WORKTREE=1 builds from the working tree on purpose.
# Needs Inno Setup 6 on the Windows side. Run from WSL.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"            # <project>/ui/installer
UI="$(cd "$HERE/.." && pwd)"
PAY="$HERE/payload"
REPO="$(git -C "$UI" rev-parse --show-toplevel)"
VER="$(tr -d ' \r\n' < "$UI/VERSION")"
PYVER="${PYVER:-3.11.9}"
PYZIP="python-$PYVER-embed-amd64.zip"
ISCC="/mnt/c/Program Files (x86)/Inno Setup 6/ISCC.exe"
[ -x "$ISCC" ] || { echo "ERROR: Inno Setup not found at: $ISCC"; exit 1; }
REL="${UI#$REPO/}"
TAKE=("$REL/server.py" "$REL/rigui" "$REL/web" "$REL/VERSION" "$REL/SST810Rig.bat" "$REL/SST810Rig.vbs" "$REL/AppWindow.ps1")
COMMIT=$(git -C "$REPO" rev-parse --short=10 HEAD 2>/dev/null || echo none)
DIRTY=$(git -C "$REPO" status --porcelain --untracked-files=all -- "${TAKE[@]}" | grep -v '__pycache__' || true)
echo "== SST810 Rig UI $VER =="

echo "== the PLC program matches the UI's contract =="
python3 "$UI/tools/gen_project.py" --check

echo "== clean payload =="
rm -rf "$PAY"; mkdir -p "$PAY/python" "$PAY/ui"

echo "== embeddable Python $PYVER =="
mkdir -p "$HERE/.cache"
[ -f "$HERE/.cache/$PYZIP" ] || curl -fSL -o "$HERE/.cache/$PYZIP" "https://www.python.org/ftp/python/$PYVER/$PYZIP"
python3 -m zipfile -e "$HERE/.cache/$PYZIP" "$PAY/python"

echo "== the UI =="
STAGE=$(mktemp -d)
if [ -n "$DIRTY" ]; then
    if [ "${WORKTREE:-0}" != 1 ]; then
        echo "ERROR: these files have uncommitted changes, and the build takes COMMITTED files:"
        echo "$DIRTY" | sed 's/^/         /'
        echo "       Commit them, or build from the working tree on purpose with WORKTREE=1."
        exit 1
    fi
    SOURCE="commit $COMMIT with uncommitted changes (built from the working tree)"
    for p in "${TAKE[@]}"; do mkdir -p "$STAGE/$(dirname "$p")"; cp -r "$REPO/$p" "$STAGE/$p"; done
else
    SOURCE="commit $COMMIT"
    git -C "$REPO" archive HEAD "${TAKE[@]}" | tar -x -C "$STAGE"
fi
echo "   from: $SOURCE"
cp -r "$STAGE/$REL/." "$PAY/ui/"
rm -rf "$STAGE"
find "$PAY" -name "__pycache__" -type d -prune -exec rm -rf {} + 2>/dev/null || true

echo "== start test: the staged UI serves the page =="
PORT=18096
TMPD=$(mktemp -d)
echo "{\"plc_host\": \"127.0.0.2\", \"plc_port\": 1, \"data_dir\": \"$TMPD/data\"}" > "$TMPD/cfg.json"
HOME="$TMPD" python3 "$PAY/ui/server.py" --port $PORT --config "$TMPD/cfg.json" > "$TMPD/log" 2>&1 &
PID=$!
ok=0
for i in $(seq 1 20); do
    if curl -sf "http://127.0.0.1:$PORT/api/status" > /dev/null && curl -sf "http://127.0.0.1:$PORT/" | grep -q "SST810 Rig"; then ok=1; break; fi
    sleep 0.3
done
kill $PID 2>/dev/null || true
wait $PID 2>/dev/null || true
rm -rf "$TMPD"
[ $ok = 1 ] || { echo "ERROR: the staged UI did not start"; exit 1; }
echo "   ok"

echo "== COMPONENTS.txt =="
cat > "$PAY/COMPONENTS.txt" <<TXT
SST810 Rig $VER -- components and requirements
==============================================

Built from: $SOURCE.

The screen of the SST810 inclinometer test rig: switches the rig on, runs the test plan (holds at
a list of angles, back-and-forth swings, a return hold at 0) on the rig's PLC program (RoboPLC),
logs the axis' position and speed, and compares that log with the SST810 Monitor's CSV log:
does the sensor hold its angle, follow the axis, and do its rate and acceleration make sense.
The SST810 Monitor (installed separately) must run on the same PC and log the same test.

Everything below is inside this setup: nothing is downloaded.

MINIMUM REQUIREMENTS
  Windows 10 version 1709 (build 16299) or newer, or Windows 11; 64-bit (x64). 4 GB RAM.
  Disk: about 0.1 GB, plus the logs (about 1 MB per 10 minutes of test).
  The rig's board (MCM20.1) on Ethernet (192.168.0.10 by default), running the rig's PLC program.
  Microsoft Edge or Google Chrome (the screen opens in its own window).

THIRD-PARTY COMPONENTS (installed on this PC)
  Python (Windows embeddable)   $PYVER, x64            python.org
TXT
sed -i 's/$/\r/' "$PAY/COMPONENTS.txt"

echo "== compile =="
(cd "$HERE" && "$ISCC" /Q "/DMyAppVersion=$VER" "$(wslpath -w "$HERE/sst810-rig.iss")")
ls -la "$HERE/Output/"
