(* RIG_AXIS - what the rig needs of its axis beyond RCNC_READ: the commanded position and the
   feedback speed, read together with the feedback position, and the board's time of that read.
   FC4 input registers (robocnc NC_Macros.h, AXES_COUNT 50, REAL lo-word-first):
     POSIN 0 + 2*ADDR (the drive's feedback position), POSOUT 100 + 2*ADDR (commanded),
     VELIN 200 + 2*ADDR (the drive's feedback speed, units/s).
   T_MS is CLOCK_MONOTONIC in ms (low 31 bits) at the read: the UI places every sample by it, so
   the delay of its own poll does not land in the comparison with the sensor.
   OK is FALSE when a read failed; the outputs then keep their last values.
   EN is the implicit IEC 61131-3 enable pin -- do not re-test EN. *)

FUNCTION_BLOCK RIG_AXIS
  VAR_INPUT
    ADDR : INT;
  END_VAR
  VAR_OUTPUT
    OK : BOOL;
    POS : REAL;
    CMDPOS : REAL;
    VEL : REAL;
    T_MS : DINT;
  END_VAR
#include <robocnc_link.h>
#include <time.h>

void setup() {}

static float rig_axis_real(const uint16_t *w) {
    uint32_t bits = ((uint32_t)w[1] << 16) | w[0];
    float f;
    memcpy(&f, &bits, sizeof(f));
    return f;
}

void loop() {
    const int a = (int)ADDR;
    uint16_t p[2], c[2], v[2];
    if (a < 0 || a >= 50 || rcnc_read_input_regs(2 * a, 2, p) != 0 ||
        rcnc_read_input_regs(100 + 2 * a, 2, c) != 0 || rcnc_read_input_regs(200 + 2 * a, 2, v) != 0) {
        OK = (IEC_BOOL)0;
        return;
    }
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    T_MS = (IEC_DINT)(((int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000) & 0x7FFFFFFF);
    POS = rig_axis_real(p);
    CMDPOS = rig_axis_real(c);
    VEL = rig_axis_real(v);
    OK = (IEC_BOOL)1;
}

END_FUNCTION_BLOCK
