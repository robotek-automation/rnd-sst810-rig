(* MS_CLOCK - ms since the PLC program started (CLOCK_MONOTONIC): wraps only after 24.8 days of
   the program running, whatever the board's uptime (a 24 h hold must not meet the wrap; the
   board's own uptime can be anything). Every time in this program (holds, move timeouts, the UI heartbeat) is a
   difference of two readings of it. EN is the implicit IEC 61131-3 enable pin -- do not re-test EN. *)

FUNCTION_BLOCK MS_CLOCK
  VAR_OUTPUT
    T : DINT;
  END_VAR
#include <time.h>

void setup() {}

void loop() {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    static int64_t start = -1;
    const int64_t now = (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
    if (start < 0) start = now;
    T = (IEC_DINT)((now - start) & 0x7FFFFFFF);
}

END_FUNCTION_BLOCK
