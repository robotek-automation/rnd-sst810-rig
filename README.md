# SST810 rig: does the inclinometer hold its angle, and do its readings make sense?

A practical check of a Vigor SST810 / SST811 dynamic inclinometer on one servo axis, not a lab
test. The axis (an AKD on EtherCAT, robocnc) turns the sensor through known angles; its drive
feedback is the reference. The sensor is read by the **SST810 Monitor** on the same PC (its own
CSV log); the PLC never talks to the sensor.

| folder | what |
|---|---|
| `robostudio/` | the RoboStudio project: one AKD axis `ROLL`, axis_id 0, degrees, +-35 deg, 60 deg/s, 400 deg/s2, no I/O cards |
| `roboplc/` | the RoboPLC program (the rig): bring-up, the test plan, the axis' position and speed for the UI |
| `ui/` | **SST810 Rig**, the rig's screen (Windows installer): switch on, enable, reference, go to, the test plan, Start / Stop, the log, and the comparison with the sensor's log |

## What it checks

The sensor does not have to sit on the motor shaft: every point of a rigid body turns by the same
angle at the same rate, so its **angle** and **gyro rate** must equal the axis' wherever it is
mounted. Only the **accelerations** see the lever arm (r x alpha sideways, r x omega^2 toward the
shaft), and the comparison uses that: it estimates the lever arm from the data (check it against
the real mount), and it compares the sensor's angle with the raw accelerometer's tilt while
swinging (a real dynamic sensor rejects the sideways acceleration; a fake one is just as wrong).

1. **Holds** at a list of angles (default 0, 10, 20, 30, 0, -10, -20, -30, 0; 30 s each): the
   reading matches the axis within the threshold (0.10 deg), is quiet (1 sigma <= 0.02 deg) and
   does not creep (<= 0.05 deg in a hold); the last 0 matches the first; at rest |a| = 1 g, the
   accelerometer's tilt agrees, the gyro reads about 0.
2. **Swings**: back and forth between +A and -A, N cycles, at a few speeds (ordinary moves: the axis
   stops for a moment at each end); then a hold at 0. The angle follows the axis (latency taken
   out, p99 error <= 0.5 deg), the gyro reads the axis speed (gain 1 +- 5 %), the output is alive.
3. **Return** hold at 0.

Also: the angle's scale (a sensor turned 1 deg must read 1 deg: off = a scale error or a sensor
axis not parallel to the shaft), the stream (>= 90 Hz, no gaps), the latency (0 .. 200 ms).
Every threshold is set on the screen; the report says PASS / FAIL per check, with the holds and
swings in tables and two plots, and is saved beside the logs (Documents\SST810 Rig).

## Running a test

1. **RoboStudio**: open `robostudio/`, check the placeholders in its note (the AKD's bus address,
   direction, gear ratio, soft limits against the sensor cable), set the homing method so that
   Reference makes the levelled rig 0 deg, Apply. **RoboPLC Suite**: open `roboplc/`, upload.
2. Sensor powered at least 20 minutes before (warm-up). **SST810 Monitor**: connect, motion
   values on (Set up sensor), **Start CSV log**.
3. **SST810 Rig**: PLC address, Switch on, Enable, Reference; the plan; **Start test**. The UI
   records the axis while the test runs (Documents\SST810 Rig\rig-<date>.csv). Keep the UI open:
   without it for 3 s the PLC stops the test.
4. When it is done: stop the Monitor's log; in **Compare with the sensor** pick the rig log and
   the Monitor's CSV, **Compare**.

Both logs carry this PC's clock; the PLC stamps every axis sample with the board's time, and the
UI maps that to the PC's clock (the fastest poll of the last 10 s), so the poll's delay does not
land in the comparison. The remaining constant delay is measured as the latency.

## The register contract (:502)

`ui/rigui/contract.py` is the one definition: holding registers 100..143 the UI writes
(heartbeat, command, the plan), 200..226 the PLC writes (state, position, speed, board time).
`ui/tools/gen_project.py` writes them into `roboplc/project.json` as located globals
(`--check` in the builds). Commands: 1 on, 2 off, 3 enable, 4 disable, 5 reference, 6 start,
7 stop, 8 go to, 9 clear fault, 10 reset. The PLC refuses what it cannot do and says why.

## Building and testing

- `roboplc/tests/run.sh`: compiles the PLC program (the Suite's headless build) and builds
  `sim_server`, the program with a simulated robocnc on a Modbus/TCP port (trapezoid moves,
  feedback 2 ms late).
- `ui/tests/e2e.py <sim_server>`: the UI against it, a short plan end to end, then the
  comparison against synthetic sensor logs: a good sensor must pass; a wrong scale, an
  accelerometer-only "angle" and a stuck output must fail. Run both outside `/mnt/c`
  (copy `ui/` to a scratch folder).
- `ui/installer/build-installer.sh`: the Windows installer `ui/installer/Output/SST810-Rig-Setup-<ver>.exe`
  (its own Python; per-user, no admin rights).
- Trying the UI on a PC without a board: run `sim_server 15502`, then
  `python3 ui/server.py --port 8096` with `plc_host` 127.0.0.1, `plc_port` 15502.
