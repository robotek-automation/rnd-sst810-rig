(* DINT_LO - the low word of a DINT as an INT register (sent first). *)

FUNCTION DINT_LO : INT
  VAR_INPUT
    V : DINT;
  END_VAR

DINT_LO := WORD_TO_INT(DWORD_TO_WORD(DINT_TO_DWORD(V)));

END_FUNCTION
