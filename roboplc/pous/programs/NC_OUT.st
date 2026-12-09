(* NC_OUT - send the scan's command to robocnc, the only place that commands the axis. A move
   first gets its task loaded (target, speed, acceleration), then the command goes out in one
   block (RCNC_MT_BLOCK: the code, then zeros, so the same code twice acts twice) at the axis'
   address. Without an address nothing goes out. NC_CMD is emptied for the next scan.
   The feed override is set to 100 % whenever the link or the machine comes (back) up: the
   motion tasks run at their own speed. *)

PROGRAM NC_OUT
  VAR
    load : RCNC_MT_LOAD;
    blk : RCNC_MT_BLOCK;
    wr : RCNC_WRITE_WORD;
    codes : ARRAY[0..49] OF INT;
    a : INT;
    ovr_sent : BOOL;
    ready_last : BOOL;
  END_VAR

IF NC_CMD <> 0 AND NC_LINK_OK AND NC_ORDER_OK THEN
    FOR a := 0 TO 49 DO
      codes[a] := 0;
    END_FOR;
    codes[NC_ADDR] := NC_CMD;
    IF NC_CMD = 101 THEN
      load(ID := NC_ADDR, TARGET := NC_TGT, VEL := NC_VEL, ACC := NC_ACC);
    END_IF;
    blk(CMD := codes);
  END_IF;
  NC_CMD := 0;

  IF NOT NC_LINK_OK OR (MACHINE_READY AND NOT ready_last) THEN
    ovr_sent := FALSE;
  END_IF;
  ready_last := MACHINE_READY;
  IF NC_LINK_OK AND NOT ovr_sent THEN
    wr(ADDR := 2050, VALUE := 100);
    ovr_sent := wr.OK;
  END_IF;

END_PROGRAM
