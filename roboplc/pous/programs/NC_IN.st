(* NC_IN - read robocnc: the machine state and the rig axis.

   The rig axis is the one whose axis_id (RoboStudio project) is P_AXIS_ID (0): robocnc publishes
   the axis_id of each address (AXIS_ID_TAG). NC_ORDER_OK is FALSE until exactly one axis carries
   it (robocnc before INIT reads none): the axis is then neither read nor commanded.
   A failed read keeps the last values and NC_LINK_OK is FALSE: the axis then counts as not
   enabled and its motion as done. *)

PROGRAM NC_IN
  VAR
    rd : RCNC_READ; (* robocnc_link *)
    ax : RIG_AXIS;
    w : INT;
    k : INT;
    found : INT;
  END_VAR

rd();
  NC_LINK_OK := rd.LINK_OK;
  IF rd.LINK_OK THEN
    NC_STATUS := rd.MACHINE_STATUS;
    NC_INIT_STATUS := rd.INIT_STATUS;
    NC_DRIVES_ON := rd.DRIVES_CONNECTED;
    NC_TOOL_NO := rd.TOOL_NO;
    found := 0;
    k := -1;
    FOR w := 0 TO 49 DO
      IF rd.TAG[w] = P_AXIS_ID THEN
        found := found + 1;
        k := w;
      END_IF;
    END_FOR;
    IF found = 1 THEN
      NC_ADDR := k;
      NC_ORDER_OK := TRUE;
    ELSE
      NC_ADDR := -1;
      NC_ORDER_OK := FALSE;
    END_IF;
  END_IF;
  IF NC_ORDER_OK THEN
    ax(ADDR := NC_ADDR);
    IF ax.OK THEN
      AX_POS := ax.POS;
      AX_CMDPOS := ax.CMDPOS;
      AX_VEL := ax.VEL;
      AX_TMS := ax.T_MS;
    END_IF;
    AX_ENABLED := rd.LINK_OK AND BIT_IS_SET(rd.STATUS[NC_ADDR], 0);
    AX_HOMED := BIT_IS_SET(rd.STATUS[NC_ADDR], 1);
    AX_DONE := NOT rd.LINK_OK OR BIT_IS_SET(rd.STATUS[NC_ADDR], 2);
  ELSE
    AX_ENABLED := FALSE;
    AX_DONE := TRUE;
  END_IF;

END_PROGRAM
