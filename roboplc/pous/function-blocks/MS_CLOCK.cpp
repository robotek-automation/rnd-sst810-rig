(* MS_CLOCK - the board's monotonic clock in ms (CLOCK_MONOTONIC, low 31 bits: wraps after 24.8
   days of uptime). Every time in this program (holds, move timeouts, the UI heartbeat) is a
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
    T = (IEC_DINT)(((int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000) & 0x7FFFFFFF);
}

END_FUNCTION_BLOCK
