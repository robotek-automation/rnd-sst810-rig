(* MOVE_TO - one absolute move of the rig axis (motion task 101), and when it has arrived.

   GO = TRUE for one call sends the move (NC_CMD / NC_TGT / NC_VEL / NC_ACC, sent by NC_OUT at
   the end of the scan); call it with GO = FALSE every scan to follow it. ARRIVED: robocnc reports
   the motion done for 2 scans (from 50 ms after the send: the command needs a scan or two to get
   there) and the position is within 0.02 deg of the target, or the motion has been done for
   100 scans whatever the position (the hold then measures where it really is). TIMEOUT: not
   arrived within twice the planned time + 10 s. ABORT forgets the move (a stop).
   FB inputs keep their value between calls: pass GO and ABORT on every call. *)

FUNCTION_BLOCK MOVE_TO
  VAR_INPUT
    GO : BOOL;
    ABORT : BOOL;
    TGT : REAL;
    V : REAL;
    A : REAL;
  END_VAR
  VAR_OUTPUT
    BUSY : BOOL;
    ARRIVED : BOOL;
    TIMEOUT : BOOL;
  END_VAR
  VAR
    t0 : DINT;
    limit_ms : DINT;
    still : INT;
    tgt_l : REAL;
  END_VAR

IF ABORT THEN
    BUSY := FALSE;
    ARRIVED := FALSE;
    TIMEOUT := FALSE;
  ELSIF GO THEN
    NC_CMD := 101;
    NC_TGT := TGT;
    NC_VEL := V;
    NC_ACC := A;
    AX_TGT := TGT;
    tgt_l := TGT;
    t0 := NOW_MS;
    still := 0;
    BUSY := TRUE;
    ARRIVED := FALSE;
    TIMEOUT := FALSE;
    limit_ms := REAL_TO_DINT((ABS(TGT - AX_POS) / V + V / A) * 2000.0) + 10000;
  ELSIF BUSY THEN
    IF NOW_MS - t0 >= 50 AND AX_DONE THEN
      still := still + 1;
    ELSE
      still := 0;
    END_IF;
    IF still >= 2 AND (ABS(AX_POS - tgt_l) <= 0.02 OR still >= 100) THEN
      BUSY := FALSE;
      ARRIVED := TRUE;
    ELSIF NOW_MS - t0 > limit_ms THEN
      BUSY := FALSE;
      TIMEOUT := TRUE;
    END_IF;
  END_IF;

END_FUNCTION_BLOCK
