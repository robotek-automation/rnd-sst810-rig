(* BIT_IS_SET - bit N (0 = least significant) of W. *)

FUNCTION BIT_IS_SET : BOOL
  VAR_INPUT
    W : WORD;
    N : INT;
  END_VAR

BIT_IS_SET := (W AND SHL(WORD#1, N)) <> 0;

END_FUNCTION