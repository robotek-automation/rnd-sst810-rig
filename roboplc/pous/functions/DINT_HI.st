(* DINT_HI - the high word of a DINT as an INT register (sent second). *)

FUNCTION DINT_HI : INT
  VAR_INPUT
    V : DINT;
  END_VAR

DINT_HI := WORD_TO_INT(DWORD_TO_WORD(SHR(DINT_TO_DWORD(V), 16)));

END_FUNCTION
