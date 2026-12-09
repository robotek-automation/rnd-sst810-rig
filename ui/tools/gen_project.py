#!/usr/bin/env python3
"""Write the PLC program's project.json (../../roboplc/project.json) from the register contract
(../rigui/contract.py) and the rig's internal globals (below).

    python3 ui/tools/gen_project.py           write it
    python3 ui/tools/gen_project.py --check   exit 1 when it is not current

Only the global variable list and the task are generated; the POUs are the files in
roboplc/pous (the RoboPLC Suite reads them from there).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from rigui import contract  # noqa: E402

PROJECT = os.path.normpath(os.path.join(HERE, "..", "..", "roboplc", "project.json"))


def base(t):
    return {"definition": "base-type", "value": t}


# name, type, documentation -- the rig's state, shared by the modules (GVL_MACHINE)
MACHINE = [
    ("NOW_MS", "DINT", "the board's monotonic clock, ms (MS_CLOCK, first in the scan)"),
    ("NC_LINK_OK", "BOOL", "robocnc answered this scan (NC_IN)"),
    ("NC_STATUS", "INT", "robocnc MACHINE_STATUS"),
    ("NC_INIT_STATUS", "INT", "robocnc INIT_STATUS: 2 done, 3 failed"),
    ("NC_DRIVES_ON", "BOOL", "robocnc: the drives are connected"),
    ("NC_TOOL_NO", "INT", "robocnc: the active tool (deselected at bring-up)"),
    ("NC_ADDR", "INT", "robocnc address of the rig axis (the one with axis_id P_AXIS_ID), -1 none"),
    ("NC_ORDER_OK", "BOOL", "exactly one robocnc axis carries the rig's axis_id"),
    ("AX_POS", "REAL", "axis position, drive feedback, deg"),
    ("AX_CMDPOS", "REAL", "axis commanded position, deg"),
    ("AX_VEL", "REAL", "axis speed, drive feedback, deg/s"),
    ("AX_TMS", "DINT", "board time of the position sample, ms"),
    ("AX_TGT", "REAL", "target of the last move sent, deg"),
    ("AX_ENABLED", "BOOL", "the axis is enabled"),
    ("AX_HOMED", "BOOL", "the axis is referenced"),
    ("AX_DONE", "BOOL", "robocnc reports the axis' motion done"),
    ("MACHINE_ON", "BOOL", "the UI switched the rig on (commands 1 / 2)"),
    ("MACHINE_STATE", "INT", "bring-up state (MACHINE)"),
    ("MACHINE_READY", "BOOL", "robocnc READY, drives on, the axis found"),
    ("NC_CMD", "INT", "this scan's command to the axis (NC_OUT sends it, then 0)"),
    ("NC_TGT", "REAL", "target of a move command, deg"),
    ("NC_VEL", "REAL", "speed of a move command, deg/s"),
    ("NC_ACC", "REAL", "acceleration of a move command, deg/s2"),
]

# the UI's defaults, so a fresh PLC holds a sane plan before the UI first writes it
INIT = {"P_HOLD_S": "30", "P_MOVE_V": "100", "P_MOVE_A": "50", "P_LIMIT": "3500",
        "P_PHASES": "7", "P_FINAL_S": "60"}


def globals_list():
    out = []
    for group, rows in (("GVL_UI_IN", contract.UI_IN), ("GVL_UI_OUT", contract.UI_OUT)):
        for name, addr, doc in rows:
            out.append({"name": name, "type": base("INT"), "location": "%%QW%d" % addr,
                        "initialValue": INIT.get(name), "documentation": "%s (:502 register %d)" % (doc, addr),
                        "debug": False, "group": group})
    for name, typ, doc in MACHINE:
        out.append({"name": name, "type": base(typ), "location": "", "initialValue": None,
                    "documentation": doc, "debug": False, "group": "GVL_MACHINE"})
    return out


def project():
    return {
        "meta": {"name": "SST810_Rig", "type": "plc-project"},
        "data": {
            "dataTypes": [],
            "pous": [],
            "configuration": {"resource": {
                "tasks": [{"name": "task_main", "triggering": "Cyclic", "interval": "T#10ms", "priority": 1}],
                "instances": [{"name": "instance0", "task": "task_main", "program": "MAIN"}],
                "globalVariables": globals_list(),
            }},
            "libraries": [{"name": "robocnc_link", "version": "0.4.0"}],
            "forceLists": [],
        },
    }


def main():
    text = json.dumps(project(), indent=2, ensure_ascii=False) + "\n"
    if "--check" in sys.argv:
        cur = open(PROJECT, encoding="utf-8").read() if os.path.exists(PROJECT) else ""
        if cur != text:
            print("roboplc/project.json is not current: run ui/tools/gen_project.py")
            return 1
        print("roboplc/project.json is current")
        return 0
    with open(PROJECT, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print("wrote", PROJECT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
