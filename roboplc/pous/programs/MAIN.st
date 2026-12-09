(* MAIN - the SST810 test rig, one scan (task_main, 10 ms).

   One servo axis (an AKD on EtherCAT, robocnc) turns the inclinometer under test through known
   angles. This program is the rig: it alone commands robocnc (shared-memory link), runs the test
   plan the UI sends (holds at a list of angles, back-and-forth swings, a return hold at 0) and
   publishes the axis' feedback position and speed with the board's time of each sample. The UI
   (../ui, a Modbus client of :502) logs them beside the sensor's own log and compares.
   The register contract is ../ui/rigui/contract.py (tools/gen_project.py writes the globals).

     GVL_UI_IN      what the UI writes on :502 (heartbeat, command, the test plan)
     GVL_UI_OUT     what the UI reads on :502
     GVL_MACHINE    the rig's state, shared by the modules *)

PROGRAM MAIN
  VAR
    clk : MS_CLOCK;
  END_VAR

clk();
  NOW_MS := clk.T;
  NC_IN();      (* robocnc -> the axis *)
  MACHINE();    (* bring-up: robocnc INIT, drives *)
  SEQ();        (* the UI's commands, the test plan *)
  NC_OUT();     (* the scan's command -> robocnc *)
  UI_OUT();     (* the axis and the state -> the UI's registers *)

END_PROGRAM
