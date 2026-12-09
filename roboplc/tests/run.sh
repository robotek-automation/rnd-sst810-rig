#!/bin/bash
# Build the rig's PLC program as a simulated rig on a Modbus/TCP port (sim_server), for the UI's
# end-to-end test (../../ui/tests/e2e.py) or for trying the UI on a PC without a board.
#   roboplc/tests/run.sh [build-src-dir]      -> $OUT/sim_server (printed at the end)
# Without an argument the program is compiled first with the RoboPLC Editor's headless build
# (roboplc/openplc-editor + roboplc/tools/build_bundle.ts, as the Editor does). Build outside
# /mnt/c: OUT defaults to $TMPDIR/sst810_rig_plc.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"       # the project
CNC="$(cd "$ROOT/../.." && pwd)"
OUT="${OUT:-${TMPDIR:-/tmp}/sst810_rig_plc}"
SRC="$1"
mkdir -p "$OUT"
python3 "$ROOT/ui/tools/gen_project.py" --check
if [ -z "$SRC" ]; then
  rm -rf "$OUT/build"
  (cd "$CNC/roboplc/openplc-editor" && OPENPLC_USE_NEW_TRANSPILER=1 TS_NODE_TRANSPILE_ONLY=1 \
     node -r ts-node/register -r tsconfig-paths/register ../tools/build_bundle.ts \
     "$ROOT/roboplc" "$OUT/build" > "$OUT/build.log" 2>&1) || { tail -30 "$OUT/build.log"; exit 1; }
  SRC="$OUT/build/MCM20.1 RoboCNC (ARM9)/src"
fi
[ -f "$SRC/generated.hpp" ] || { echo "no generated.hpp in $SRC"; exit 2; }
mkdir -p "$OUT/obj"
# the located registers of the project: REG(address, name)
python3 - "$ROOT/roboplc/project.json" "$OUT/obj/regmap.inc" <<'PY'
import json, sys
g = json.load(open(sys.argv[1], encoding="utf-8"))["data"]["configuration"]["resource"]["globalVariables"]
with open(sys.argv[2], "w") as fh:
    for v in g:
        if v["location"].startswith("%QW"):
            fh.write(f'REG({v["location"][3:]}, {v["name"]})\n')
PY
CXX="g++ -std=c++17 -O1 -DSTRUCPP_THREADED -w"
INC=(-I "$HERE" -I "$OUT/obj" -I "$SRC" -I "$SRC/strucpp_runtime/include"
     -I "$CNC/roboplc/openplc-runtime/core/src/plc_app/include")
objs=()
for f in "$SRC"/configuration.cpp "$SRC"/globals_*.cpp "$SRC"/pou_*.cpp "$SRC"/c_blocks_code.cpp \
         "$SRC"/strucpp_lib.cpp "$HERE/sim_robocnc.cpp" "$HERE/sim_server.cpp"; do
  o="$OUT/obj/$(basename "$f" .cpp).o"
  $CXX "${INC[@]}" -include iec_python.h -c "$f" -o "$o" &
  objs+=("$o")
done
wait
$CXX -o "$OUT/sim_server" "${objs[@]}" -lpthread
echo "built $OUT/sim_server"
