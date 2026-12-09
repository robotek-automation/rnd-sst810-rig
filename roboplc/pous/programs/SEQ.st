(* SEQ - the UI's commands and the test plan.

   COMMANDS (UI_CMD, cleared here once taken; S_CMD_COUNT +1 for every one, S_CMD_LAST the code,
   negative when refused, S_REFUSED why):
     1 machine on, 2 machine off, 3 enable, 4 disable, 5 reference, 6 start the test,
     7 stop, 8 go to P_GOTO, 9 clear a drive fault, 10 back to idle (after done / stopped / error)
   Disable, machine off and stop also stop a running test. Nothing else is taken while it runs.

   THE TEST, in this order (P_PHASES picks the parts):
     holds    for each of the P_NANG angles: move there (P_MOVE_V, P_MOVE_A), hold P_HOLD_S
     swings   for each of the P_NSW sets: move to 0, then N cycles 0 -> +A -> -A ... -> 0 at the
              set's speed and acceleration (ordinary moves: the axis stops for a moment at each
              end), then hold at 0 for P_HOLD_S
     return   move to 0, hold P_FINAL_S
   S_RUN counts the segments (+1 at the start of each hold and each swing set); S_ACT says what
   the axis does now (1 move to the next point, 2 hold, 3 swing). The UI's log carries both; the
   comparison uses the holds and the swings, not the moves between them.

   SAFETY: every target within +-P_LIMIT (at most 90 deg), speeds at most 60 deg/s and
   accelerations at most 400 deg/s2 (clamped); the soft limits of the RoboStudio project stay in
   force in robocnc. No UI heartbeat for 3 s while the test runs = controlled stop (the UI is
   also the log: without it the run is lost anyway). The axis losing its enable or the machine
   dropping stops the test (error 8). A move not arriving in time: error 7.

   ERR (S_ERR, S_REFUSED): 1 machine not ready, 2 axis not enabled, 3 axis not referenced,
   4 target beyond the limit, 5 parameter out of range, 6 UI gone, 7 move timeout,
   8 enable or machine lost, 9 busy (a test runs), 10 stopped by the operator. *)

PROGRAM SEQ
  VAR
    mv : MOVE_TO;
    cmd : INT;
    refuse : INT;
    stop_err : INT;
    v_err : INT;
    hb_last : INT;
    hb_t : DINT;
    t_hold : DINT;
    left : DINT;
    hold_ms : DINT;
    ang : ARRAY[0..15] OF REAL;
    sw_a : ARRAY[0..3] OF REAL;
    sw_v : ARRAY[0..3] OF REAL;
    sw_acc : ARRAY[0..3] OF REAL;
    sw_n : ARRAY[0..3] OF INT;
    nang : INT;
    nsw : INT;
    i : INT;
    j : INT;
    sub : INT;
    lim : REAL;
    mv_v : REAL;
    mv_a : REAL;
    tgt : REAL;
    ph_hold : BOOL;
    ph_sw : BOOL;
    ph_ret : BOOL;
  END_VAR

mv(GO := FALSE, ABORT := FALSE);
  stop_err := 0;

  (* the plan, from the UI's registers, clamped to the rig's limits *)
  lim := INT_TO_REAL(P_LIMIT) / 100.0;
  IF lim > 90.0 THEN lim := 90.0; END_IF;
  mv_v := INT_TO_REAL(P_MOVE_V) / 10.0;
  IF mv_v > 60.0 THEN mv_v := 60.0; END_IF;
  mv_a := INT_TO_REAL(P_MOVE_A);
  IF mv_a > 400.0 THEN mv_a := 400.0; END_IF;
  ang[0] := INT_TO_REAL(P_ANG_00) / 100.0;
  ang[1] := INT_TO_REAL(P_ANG_01) / 100.0;
  ang[2] := INT_TO_REAL(P_ANG_02) / 100.0;
  ang[3] := INT_TO_REAL(P_ANG_03) / 100.0;
  ang[4] := INT_TO_REAL(P_ANG_04) / 100.0;
  ang[5] := INT_TO_REAL(P_ANG_05) / 100.0;
  ang[6] := INT_TO_REAL(P_ANG_06) / 100.0;
  ang[7] := INT_TO_REAL(P_ANG_07) / 100.0;
  ang[8] := INT_TO_REAL(P_ANG_08) / 100.0;
  ang[9] := INT_TO_REAL(P_ANG_09) / 100.0;
  ang[10] := INT_TO_REAL(P_ANG_10) / 100.0;
  ang[11] := INT_TO_REAL(P_ANG_11) / 100.0;
  ang[12] := INT_TO_REAL(P_ANG_12) / 100.0;
  ang[13] := INT_TO_REAL(P_ANG_13) / 100.0;
  ang[14] := INT_TO_REAL(P_ANG_14) / 100.0;
  ang[15] := INT_TO_REAL(P_ANG_15) / 100.0;
  sw_a[0] := INT_TO_REAL(P_SW0_A) / 100.0;
  sw_v[0] := INT_TO_REAL(P_SW0_V) / 10.0;
  sw_acc[0] := INT_TO_REAL(P_SW0_ACC);
  sw_n[0] := P_SW0_N;
  sw_a[1] := INT_TO_REAL(P_SW1_A) / 100.0;
  sw_v[1] := INT_TO_REAL(P_SW1_V) / 10.0;
  sw_acc[1] := INT_TO_REAL(P_SW1_ACC);
  sw_n[1] := P_SW1_N;
  sw_a[2] := INT_TO_REAL(P_SW2_A) / 100.0;
  sw_v[2] := INT_TO_REAL(P_SW2_V) / 10.0;
  sw_acc[2] := INT_TO_REAL(P_SW2_ACC);
  sw_n[2] := P_SW2_N;
  sw_a[3] := INT_TO_REAL(P_SW3_A) / 100.0;
  sw_v[3] := INT_TO_REAL(P_SW3_V) / 10.0;
  sw_acc[3] := INT_TO_REAL(P_SW3_ACC);
  sw_n[3] := P_SW3_N;
  FOR i := 0 TO 3 DO
    IF sw_v[i] > 60.0 THEN sw_v[i] := 60.0; END_IF;
    IF sw_acc[i] > 400.0 THEN sw_acc[i] := 400.0; END_IF;
  END_FOR;
  nang := LIMIT(0, P_NANG, 16);
  nsw := LIMIT(0, P_NSW, 4);
  ph_hold := BIT_IS_SET(INT_TO_WORD(P_PHASES), 0);
  ph_sw := BIT_IS_SET(INT_TO_WORD(P_PHASES), 1);
  ph_ret := BIT_IS_SET(INT_TO_WORD(P_PHASES), 2);

  (* the UI's heartbeat *)
  IF UI_HEARTBEAT <> hb_last THEN
    hb_last := UI_HEARTBEAT;
    hb_t := NOW_MS;
  END_IF;
  IF S_SEQ = 1 AND NOW_MS - hb_t > 3000 THEN
    stop_err := 6;
  END_IF;

  (* the UI's command *)
  cmd := UI_CMD;
  IF cmd <> 0 THEN
    UI_CMD := 0;
    refuse := 0;
    CASE cmd OF
      1:
        MACHINE_ON := TRUE;
      2:
        MACHINE_ON := FALSE;
        IF S_SEQ = 1 THEN stop_err := 10; END_IF;
      3:
        IF S_SEQ = 1 THEN
          refuse := 9;
        ELSIF NOT MACHINE_READY THEN
          refuse := 1;
        ELSE
          NC_CMD := 10;
        END_IF;
      4:
        NC_CMD := 99;
        IF S_SEQ = 1 THEN stop_err := 10; END_IF;
      5:
        IF S_SEQ = 1 THEN
          refuse := 9;
        ELSIF NOT AX_ENABLED THEN
          refuse := 2;
        ELSE
          NC_CMD := 20;
        END_IF;
      6:
        IF S_SEQ = 1 THEN
          refuse := 9;
        ELSE
          v_err := 0;
          IF NOT MACHINE_READY THEN
            v_err := 1;
          ELSIF NOT AX_ENABLED THEN
            v_err := 2;
          ELSIF NOT AX_HOMED THEN
            v_err := 3;
          ELSIF P_HOLD_S < 1 OR mv_v <= 0.0 OR mv_a <= 0.0 OR NOT (ph_hold OR ph_sw OR ph_ret) THEN
            v_err := 5;
          ELSE
            IF ph_hold THEN
              IF nang = 0 THEN v_err := 5; END_IF;
              FOR i := 0 TO nang - 1 DO
                IF ABS(ang[i]) > lim THEN v_err := 4; END_IF;
              END_FOR;
            END_IF;
            IF ph_sw THEN
              IF nsw = 0 THEN v_err := 5; END_IF;
              FOR i := 0 TO nsw - 1 DO
                IF sw_a[i] <= 0.0 OR sw_v[i] <= 0.0 OR sw_acc[i] <= 0.0 OR sw_n[i] < 1 THEN
                  v_err := 5;
                ELSIF sw_a[i] > lim THEN
                  v_err := 4;
                END_IF;
              END_FOR;
            END_IF;
            IF ph_ret AND P_FINAL_S < 1 THEN v_err := 5; END_IF;
          END_IF;
          IF v_err <> 0 THEN
            refuse := v_err;
          ELSE
            S_NRUNS := 0;
            IF ph_hold THEN S_NRUNS := S_NRUNS + nang; END_IF;
            IF ph_sw THEN S_NRUNS := S_NRUNS + 2 * nsw; END_IF;
            IF ph_ret THEN S_NRUNS := S_NRUNS + 1; END_IF;
            S_SEQ := 1;
            S_ERR := 0;
            S_RUN := 0;
            S_PHASE := 0;
            S_STEP := 0;
            S_CYCLE := 0;
            S_ACT := 0;
            S_LEFT := 0;
            sub := 0;
            hb_t := NOW_MS;
          END_IF;
        END_IF;
      7:
        IF S_SEQ = 1 THEN
          stop_err := 10;
        ELSE
          NC_CMD := 80;
          mv(GO := FALSE, ABORT := TRUE);
          mv(GO := FALSE, ABORT := FALSE);
        END_IF;
      8:
        tgt := INT_TO_REAL(P_GOTO) / 100.0;
        IF S_SEQ = 1 THEN
          refuse := 9;
        ELSIF NOT MACHINE_READY THEN
          refuse := 1;
        ELSIF NOT AX_ENABLED THEN
          refuse := 2;
        ELSIF ABS(tgt) > lim THEN
          refuse := 4;
        ELSIF mv_v <= 0.0 OR mv_a <= 0.0 THEN
          refuse := 5;
        ELSE
          mv(GO := TRUE, ABORT := FALSE, TGT := tgt, V := mv_v, A := mv_a);
        END_IF;
      9:
        NC_CMD := 91;
      10:
        IF S_SEQ = 1 THEN
          refuse := 9;
        ELSE
          S_SEQ := 0;
          S_ERR := 0;
          S_PHASE := 0;
          S_ACT := 0;
          S_STEP := 0;
          S_CYCLE := 0;
          S_LEFT := 0;
        END_IF;
    END_CASE;
    S_CMD_COUNT := S_CMD_COUNT + 1;
    IF refuse <> 0 THEN
      S_CMD_LAST := -cmd;
      S_REFUSED := refuse;
    ELSE
      S_CMD_LAST := cmd;
      S_REFUSED := 0;
    END_IF;
  END_IF;

  (* the test *)
  IF S_SEQ = 1 AND stop_err = 0 THEN
    IF NOT MACHINE_READY OR NOT AX_ENABLED THEN
      stop_err := 8;
    ELSIF mv.TIMEOUT THEN
      stop_err := 7;
    END_IF;
  END_IF;
  IF S_SEQ = 1 AND stop_err = 0 THEN
    (* the next part of the plan, skipping the parts not asked for *)
    IF S_PHASE = 0 THEN
      S_PHASE := 1;
      S_STEP := 0;
      sub := 0;
    END_IF;
    IF S_PHASE = 1 AND (NOT ph_hold OR S_STEP >= nang) THEN
      S_PHASE := 2;
      S_STEP := 0;
      sub := 0;
    END_IF;
    IF S_PHASE = 2 AND (NOT ph_sw OR S_STEP >= nsw) THEN
      S_PHASE := 3;
      S_STEP := 0;
      sub := 0;
    END_IF;
    IF S_PHASE = 3 AND (NOT ph_ret OR S_STEP >= 1) THEN
      S_SEQ := 2;
      S_PHASE := 0;
      S_ACT := 0;
      S_LEFT := 0;
    END_IF;

    IF S_PHASE = 1 OR S_PHASE = 3 THEN
      (* move to the angle (the return: 0), hold there *)
      IF S_PHASE = 1 THEN
        tgt := ang[S_STEP];
        hold_ms := INT_TO_DINT(P_HOLD_S) * 1000;
      ELSE
        tgt := 0.0;
        hold_ms := INT_TO_DINT(P_FINAL_S) * 1000;
      END_IF;
      CASE sub OF
        0:
          mv(GO := TRUE, ABORT := FALSE, TGT := tgt, V := mv_v, A := mv_a);
          S_ACT := 1;
          S_LEFT := 0;
          sub := 1;
        1:
          IF mv.ARRIVED THEN
            S_RUN := S_RUN + 1;
            S_ACT := 2;
            t_hold := NOW_MS;
            sub := 2;
          END_IF;
        2:
          left := hold_ms - (NOW_MS - t_hold);
          IF left <= 0 THEN
            S_STEP := S_STEP + 1;
            S_LEFT := 0;
            sub := 0;
          ELSE
            S_LEFT := DINT_TO_INT(left / 1000);
          END_IF;
      END_CASE;
    ELSIF S_PHASE = 2 THEN
      (* a swing set: to 0, N cycles between +A and -A, back to 0, hold *)
      j := S_STEP;
      CASE sub OF
        0:
          mv(GO := TRUE, ABORT := FALSE, TGT := 0.0, V := mv_v, A := mv_a);
          S_ACT := 1;
          S_LEFT := 0;
          sub := 1;
        1:
          IF mv.ARRIVED THEN
            S_RUN := S_RUN + 1;
            S_ACT := 3;
            S_CYCLE := 1;
            mv(GO := TRUE, ABORT := FALSE, TGT := sw_a[j], V := sw_v[j], A := sw_acc[j]);
            sub := 2;
          END_IF;
        2:
          IF mv.ARRIVED THEN
            mv(GO := TRUE, ABORT := FALSE, TGT := -sw_a[j], V := sw_v[j], A := sw_acc[j]);
            sub := 3;
          END_IF;
        3:
          IF mv.ARRIVED THEN
            IF S_CYCLE >= sw_n[j] THEN
              mv(GO := TRUE, ABORT := FALSE, TGT := 0.0, V := sw_v[j], A := sw_acc[j]);
              sub := 4;
            ELSE
              S_CYCLE := S_CYCLE + 1;
              mv(GO := TRUE, ABORT := FALSE, TGT := sw_a[j], V := sw_v[j], A := sw_acc[j]);
              sub := 2;
            END_IF;
          END_IF;
        4:
          IF mv.ARRIVED THEN
            S_RUN := S_RUN + 1;
            S_ACT := 2;
            t_hold := NOW_MS;
            sub := 5;
          END_IF;
        5:
          left := INT_TO_DINT(P_HOLD_S) * 1000 - (NOW_MS - t_hold);
          IF left <= 0 THEN
            S_STEP := S_STEP + 1;
            S_CYCLE := 0;
            S_LEFT := 0;
            sub := 0;
          ELSE
            S_LEFT := DINT_TO_INT(left / 1000);
          END_IF;
      END_CASE;
    END_IF;
  END_IF;

  (* a stop: controlled stop of the axis (a disable asked in this scan stays a disable) *)
  IF stop_err <> 0 THEN
    IF NC_CMD = 0 OR NC_CMD = 101 THEN
      NC_CMD := 80;
    END_IF;
    mv(GO := FALSE, ABORT := TRUE);
    mv(GO := FALSE, ABORT := FALSE);
    IF stop_err = 10 THEN
      S_SEQ := 3;
    ELSE
      S_SEQ := 4;
    END_IF;
    S_ERR := stop_err;
    S_ACT := 0;
    S_LEFT := 0;
    sub := 0;
  END_IF;

END_PROGRAM
