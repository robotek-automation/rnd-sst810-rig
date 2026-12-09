(* UI_OUT - the axis and the rig's state into the UI's registers (GVL_UI_OUT; the test's own
   state, S_SEQ .. S_CMD_COUNT, is written by SEQ). Wide values are DINTs in two words, low
   word first: positions in micro-degrees, the speed in milli-degrees/s, the sample's board time
   in ms. *)

PROGRAM UI_OUT
  VAR
    fl : WORD;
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

END_PROGRAM
