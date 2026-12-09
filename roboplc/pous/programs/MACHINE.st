(* MACHINE - bring the rig up while the UI has it switched on (MACHINE_ON, command 1 / 2), and
   take it down. A standard robocnc bring-up, for one axis.

   robocnc starts in RESET (0) and accepts nothing until INIT (STATE_REQ 2048 = 1); FAULTY (13)
   is left by INIT as well. It is READY once INIT_STATUS = 2. A tool left selected would shift
   absolute moves of robocnc axes 0-2, so it is deselected (2250 = 0). The drives
   (drive_connect "manual") come up on a 0 -> 1 edge of DRIVE_CONNECT_REQ 2057, written only
   while they are down.

   MACHINE_STATE: 0 off, 1 robocnc initialising, 2 drives connecting, 3 ready; 11 INIT failed,
   12 INIT timed out (60 s), 13 drives timed out (60 s), 14 robocnc left READY or the drives
   dropped, 15 robocnc READY but no axis carries the rig's axis_id. An error stays until the UI
   switches the rig off and on again. Switched off: the axis is disabled. *)

PROGRAM MACHINE
  VAR
    wr : RCNC_WRITE_WORD;
    t_step : DINT;
    step_last : INT;
    on_last : BOOL;
    nc_up : BOOL;
  END_VAR

nc_up := NC_STATUS <> 0 AND NC_STATUS <> 1 AND NC_STATUS <> 13;

  IF NOT MACHINE_ON THEN
    IF on_last THEN
      NC_CMD := 99;
    END_IF;
    MACHINE_STATE := 0;
  ELSIF NOT NC_LINK_OK AND MACHINE_STATE < 10 THEN
    MACHINE_STATE := 0;   (* start over once robocnc answers again *)
  ELSE
    CASE MACHINE_STATE OF
      0:
        IF NOT nc_up THEN
          wr(ADDR := 2048, VALUE := 1);
        END_IF;
        MACHINE_STATE := 1;
      1:
        IF NC_INIT_STATUS = 3 THEN
          MACHINE_STATE := 11;
        ELSIF NC_INIT_STATUS = 2 AND nc_up AND NOT NC_ORDER_OK THEN
          MACHINE_STATE := 15;
        ELSIF NC_INIT_STATUS = 2 AND nc_up THEN
          IF NC_TOOL_NO <> 0 THEN
            wr(ADDR := 2250, VALUE := 0);
          END_IF;
          IF NOT NC_DRIVES_ON THEN
            wr(ADDR := 2057, VALUE := 0);
            wr(ADDR := 2057, VALUE := 1);
          END_IF;
          MACHINE_STATE := 2;
        ELSIF NOW_MS - t_step > 60000 THEN
          MACHINE_STATE := 12;
        END_IF;
      2:
        IF NC_DRIVES_ON THEN
          MACHINE_STATE := 3;
        ELSIF NOW_MS - t_step > 60000 THEN
          MACHINE_STATE := 13;
        END_IF;
      3:
        IF NOT nc_up OR NOT NC_DRIVES_ON THEN
          MACHINE_STATE := 14;
        END_IF;
    END_CASE;
  END_IF;
  (* the 60 s budget of a step restarts whenever the step changes *)
  IF MACHINE_STATE <> step_last THEN
    t_step := NOW_MS;
  END_IF;
  step_last := MACHINE_STATE;
  on_last := MACHINE_ON;
  MACHINE_READY := MACHINE_STATE = 3 AND NC_LINK_OK AND NC_ORDER_OK;

END_PROGRAM
