(* UI_OUT - the axis and the rig's state into the UI's registers (GVL_UI_OUT; the test's own
   state, S_SEQ .. S_CMD_COUNT, is written by SEQ). Wide values are DINTs in two words, low
   word first: positions in micro-degrees, the speed in milli-degrees/s, the sample's board time
   in ms. Every new axis sample (one per scan) also goes into a ring of 16 slots (S_SMP_N counts
   them; sample n sits in slot n MOD 16, with the low word of its board time, its following error
   = commanded - axis position in 0.0001 deg, and the test's segment at that scan): the UI polls
   every 50 ms and logs each one. *)

PROGRAM UI_OUT
  VAR
    fl : WORD;
    cnt : WORD;
    last_tms : DINT := -1;
    pos_u : DINT;
    fe : DINT;
    fe_i : INT;
  END_VAR

S_SCAN := S_SCAN + 1;
  S_MACHINE := MACHINE_STATE;
  fl := 0;
  IF NC_LINK_OK THEN fl := fl OR 16#1; END_IF;
  IF AX_ENABLED THEN fl := fl OR 16#2; END_IF;
  IF AX_HOMED THEN fl := fl OR 16#4; END_IF;
  IF NOT AX_DONE THEN fl := fl OR 16#8; END_IF;
  IF NC_DRIVES_ON THEN fl := fl OR 16#10; END_IF;
  IF MACHINE_READY THEN fl := fl OR 16#20; END_IF;
  IF MACHINE_ON THEN fl := fl OR 16#40; END_IF;
  S_FLAGS := WORD_TO_INT(fl);
  S_NC_STATUS := NC_STATUS;
  S_ADDR := NC_ADDR;
  S_POS_LO := DINT_LO(REAL_TO_DINT(AX_POS * 1000000.0));
  S_POS_HI := DINT_HI(REAL_TO_DINT(AX_POS * 1000000.0));
  S_CMDPOS_LO := DINT_LO(REAL_TO_DINT(AX_CMDPOS * 1000000.0));
  S_CMDPOS_HI := DINT_HI(REAL_TO_DINT(AX_CMDPOS * 1000000.0));
  S_VEL_LO := DINT_LO(REAL_TO_DINT(AX_VEL * 1000.0));
  S_VEL_HI := DINT_HI(REAL_TO_DINT(AX_VEL * 1000.0));
  S_TGT_LO := DINT_LO(REAL_TO_DINT(AX_TGT * 1000000.0));
  S_TGT_HI := DINT_HI(REAL_TO_DINT(AX_TGT * 1000000.0));
  S_TMS_LO := DINT_LO(AX_TMS);
  S_TMS_HI := DINT_HI(AX_TMS);
  IF AX_TMS <> last_tms THEN
    last_tms := AX_TMS;
    cnt := cnt + 1;
    pos_u := REAL_TO_DINT(AX_POS * 1000000.0);
    fe := (REAL_TO_DINT(AX_CMDPOS * 1000000.0) - pos_u) / 100;
    IF fe > 32767 THEN
      fe := 32767;
    ELSIF fe < -32767 THEN
      fe := -32767;
    END_IF;
    fe_i := DINT_TO_INT(fe);
    CASE WORD_TO_INT(cnt AND 16#F) OF
      0: S_R00_POS_LO := DINT_LO(pos_u); S_R00_POS_HI := DINT_HI(pos_u); S_R00_TMS_LO := DINT_LO(AX_TMS); S_R00_FERR := fe_i; S_R00_SEG := S_RUN * 4 + S_ACT;
      1: S_R01_POS_LO := DINT_LO(pos_u); S_R01_POS_HI := DINT_HI(pos_u); S_R01_TMS_LO := DINT_LO(AX_TMS); S_R01_FERR := fe_i; S_R01_SEG := S_RUN * 4 + S_ACT;
      2: S_R02_POS_LO := DINT_LO(pos_u); S_R02_POS_HI := DINT_HI(pos_u); S_R02_TMS_LO := DINT_LO(AX_TMS); S_R02_FERR := fe_i; S_R02_SEG := S_RUN * 4 + S_ACT;
      3: S_R03_POS_LO := DINT_LO(pos_u); S_R03_POS_HI := DINT_HI(pos_u); S_R03_TMS_LO := DINT_LO(AX_TMS); S_R03_FERR := fe_i; S_R03_SEG := S_RUN * 4 + S_ACT;
      4: S_R04_POS_LO := DINT_LO(pos_u); S_R04_POS_HI := DINT_HI(pos_u); S_R04_TMS_LO := DINT_LO(AX_TMS); S_R04_FERR := fe_i; S_R04_SEG := S_RUN * 4 + S_ACT;
      5: S_R05_POS_LO := DINT_LO(pos_u); S_R05_POS_HI := DINT_HI(pos_u); S_R05_TMS_LO := DINT_LO(AX_TMS); S_R05_FERR := fe_i; S_R05_SEG := S_RUN * 4 + S_ACT;
      6: S_R06_POS_LO := DINT_LO(pos_u); S_R06_POS_HI := DINT_HI(pos_u); S_R06_TMS_LO := DINT_LO(AX_TMS); S_R06_FERR := fe_i; S_R06_SEG := S_RUN * 4 + S_ACT;
      7: S_R07_POS_LO := DINT_LO(pos_u); S_R07_POS_HI := DINT_HI(pos_u); S_R07_TMS_LO := DINT_LO(AX_TMS); S_R07_FERR := fe_i; S_R07_SEG := S_RUN * 4 + S_ACT;
      8: S_R08_POS_LO := DINT_LO(pos_u); S_R08_POS_HI := DINT_HI(pos_u); S_R08_TMS_LO := DINT_LO(AX_TMS); S_R08_FERR := fe_i; S_R08_SEG := S_RUN * 4 + S_ACT;
      9: S_R09_POS_LO := DINT_LO(pos_u); S_R09_POS_HI := DINT_HI(pos_u); S_R09_TMS_LO := DINT_LO(AX_TMS); S_R09_FERR := fe_i; S_R09_SEG := S_RUN * 4 + S_ACT;
      10: S_R10_POS_LO := DINT_LO(pos_u); S_R10_POS_HI := DINT_HI(pos_u); S_R10_TMS_LO := DINT_LO(AX_TMS); S_R10_FERR := fe_i; S_R10_SEG := S_RUN * 4 + S_ACT;
      11: S_R11_POS_LO := DINT_LO(pos_u); S_R11_POS_HI := DINT_HI(pos_u); S_R11_TMS_LO := DINT_LO(AX_TMS); S_R11_FERR := fe_i; S_R11_SEG := S_RUN * 4 + S_ACT;
      12: S_R12_POS_LO := DINT_LO(pos_u); S_R12_POS_HI := DINT_HI(pos_u); S_R12_TMS_LO := DINT_LO(AX_TMS); S_R12_FERR := fe_i; S_R12_SEG := S_RUN * 4 + S_ACT;
      13: S_R13_POS_LO := DINT_LO(pos_u); S_R13_POS_HI := DINT_HI(pos_u); S_R13_TMS_LO := DINT_LO(AX_TMS); S_R13_FERR := fe_i; S_R13_SEG := S_RUN * 4 + S_ACT;
      14: S_R14_POS_LO := DINT_LO(pos_u); S_R14_POS_HI := DINT_HI(pos_u); S_R14_TMS_LO := DINT_LO(AX_TMS); S_R14_FERR := fe_i; S_R14_SEG := S_RUN * 4 + S_ACT;
      15: S_R15_POS_LO := DINT_LO(pos_u); S_R15_POS_HI := DINT_HI(pos_u); S_R15_TMS_LO := DINT_LO(AX_TMS); S_R15_FERR := fe_i; S_R15_SEG := S_RUN * 4 + S_ACT;
    END_CASE;
    S_SMP_N := WORD_TO_INT(cnt);
  END_IF;

END_PROGRAM
