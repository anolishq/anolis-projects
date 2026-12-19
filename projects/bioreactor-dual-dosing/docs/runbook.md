# Dual-dosing bioreactor: runbook

## Hardware

| Slot   | Device | Type                                 | I²C address |
| ------ | ------ | ------------------------------------ | ----------- |
| bread0 | rlht0  | RLHT (relay heater; TC1 in the liquid, TC2 on the heater pad) | 0x13 |
| bread0 | dcmt0  | DCMT (impeller m1, encoder on port 1; pump1 m2): Slice_DCMT env `gen1_nano_m1enc_speed` with `-DI2C_ADR=20` | 0x14 |
| bread0 | dcmt1  | DCMT (turbidity motor m1, sensor on port 1 B; pump2 m2): env `gen1_nano_analog1` | 0x15 |
| ezo0   | ph0    | Atlas EZO-pH                         | 0x63        |
| ezo0   | do0    | Atlas EZO-DO                         | 0x61        |
| adafruit0 | room0 | BME280 room air (temperature, pressure, humidity), beside the vessel | 0x76 |

- **Bus**: Raspberry Pi `/dev/i2c-1`, at 50 kHz with the core clock pinned. Run
  `host/prep-raspberrypi-os.sh` once on a new Pi (and reboot if it says so) before
  launching anything; `--check` reports without changing.
- **No level shifter**: the slices, the EZO carriers and the BME280 connect
  straight to the Pi's I²C pins. The hardware e-stop cuts the slices' power but
  not the BME280's, which is on the Pi's 5 V. In a 10 s test at 20:05 on
  2026-11-09, reads of the slices and of the BME280 failed, and all four devices
  recovered afterwards.
- **Bus voltage**: SDA and SCL read 3.8–3.9 V to ground at the Pi's pins (pins 3
  and 5), measured with a multimeter on 2026-12-07 while the runtime was polling.
  That is above the Pi's 3.3 V supply, so something on the bus pulls up to a
  higher voltage; which device has not been found yet. The Pi's GPIO pins are
  3.3 V pins and not 5 V tolerant.
- **bread0**: CRUMBS controller — bread provider on I²C bus
- **ezo0**: each EZO circuit on an Atlas Scientific electrically isolated EZO
  carrier, in I²C mode — ezo provider on the same bus
- **adafruit0**: a BME280 breakout (GY-BMEP, pins VIN, GND, SCL and SDA) on the
  same bus — anolis-provider-adafruit (0.2.0 or later; 0.1.0 does not load the
  BME280 on a Raspberry Pi)

## Repository layout (sibling checkout)

```
<parent>/
├── anolis/                     ← runtime + build output
├── anolis-projects/            ← this repo
├── anolis-provider-bread/      ← bread provider binary
└── anolis-provider-ezo/        ← ezo provider binary
```

All repos must be direct siblings of a shared parent directory. The runtime YAML
files reference provider executables and configs with `../` relative paths.

## Build prerequisites

See each provider repo's README for build instructions:

- [anolis-provider-bread](../../../../anolis-provider-bread/README.md)
- [anolis-provider-ezo](../../../../anolis-provider-ezo/README.md)
- [anolis](../../../../anolis/README.md)

Target preset for hardware: `dev-release` (bread), `dev-linux-hardware-release` (ezo)

Expected binary paths (from inside `anolis/`):

```
../anolis-provider-bread/build/dev-release/anolis-provider-bread
../anolis-provider-ezo/build/dev-linux-hardware-release/anolis-provider-ezo
build/dev-release/core/anolis-runtime
```

## Launch sequence

Run from the `anolis/` directory:

### Manual (no telemetry, no automation)

```sh
./build/dev-release/core/anolis-runtime \
  --config ../anolis-projects/projects/bioreactor-dual-dosing/config/anolis-runtime.bioreactor.manual.yaml
```

### With telemetry (InfluxDB required)

The InfluxDB token comes from the `INFLUXDB_TOKEN` environment variable —
never from the config file, which is world-readable. On a provisioned device
`install.sh --with-observability` writes a write-scoped token into
`/etc/anolis/runtime.env`; on a dev bench export it yourself (e.g.
`export INFLUXDB_TOKEN=dev-token` against the compose stack's defaults).
Then:

```sh
./build/dev-release/core/anolis-runtime \
  --config ../anolis-projects/projects/bioreactor-dual-dosing/config/anolis-runtime.bioreactor.telemetry.yaml
```

### With automation

```sh
./build/dev-release/core/anolis-runtime \
  --config ../anolis-projects/projects/bioreactor-dual-dosing/config/anolis-runtime.bioreactor.automation.yaml
```

### Full (telemetry + automation)

```sh
./build/dev-release/core/anolis-runtime \
  --config ../anolis-projects/projects/bioreactor-dual-dosing/config/anolis-runtime.bioreactor.full.yaml
```

## Workbench (anolis-workbench)

Launch the workbench, then open <http://127.0.0.1:3010> and select/import this
project from the UI (the CLI has no `session`/`--system` flags; it only takes
`--host` / `--port` / `--no-browser` / `--version`):

```sh
anolis-workbench
```

For a fresh Raspberry Pi (workbench-on-Pi + provisioning), follow
[`docs/quickstart-on-pi.md`](./quickstart-on-pi.md).

## Probe calibration (pH and DO)

`ph0` and `do0` calibrate through their own functions, from Operate or the
runtime API. Needs anolis-provider-ezo 0.5.0 or later for `calibrate` and
`clear_calibration`, and 0.5.1 or later for the calibration-level signals used
below to check the result.

**Before you start**

- Never run the ADPP conformance harness against these probes: it calls
  `calibrate` and `clear_calibration` and overwrites their calibration.
- The software stop must be clear. While it is latched the runtime refuses both
  functions, like any CONFIG function.
- Let the probe reach its operating temperature (DO: about 10 minutes) and sit
  in the reference solution, or in air for DO atmospheric, until the reading in
  Operate's Readings panel or Grafana is steady. Calibrate only once it is.
- Use the value printed on the solution's label for `reference_ph`.
- Allow time. On the reference rig on 2026-11-02, pH took about 20 minutes to
  settle in each buffer, and DO 20 to 30 minutes in air, longer after the
  zero-oxygen solution. A reading still moving by more than its minute-to-minute
  noise is not ready.
- Check pH 10 buffer against an independent one before calibrating `high`. It
  degrades in air: two old bottles read 8.99 and 9.26 where a fresh lab buffer
  read 9.93, and calibrating `high` on them would have set a badly wrong
  alkaline slope.

**Mode.** Both functions run only in MANUAL.

- With automation enabled (the `automation` and `full` variants, and any
  installed `/opt/anolis/config/runtime.yaml` with `automation.enabled: true`):
  in Operate, set the mode to MANUAL. IDLE refuses every call, and so does
  AUTO under this project's `manual_gating_policy: BLOCK` ("Manual call blocked
  in AUTO mode"). The functions themselves also refuse any mode but MANUAL.
- With automation disabled (`manual`, `telemetry`) there is no mode manager and
  the runtime treats calls as MANUAL, so there is no mode step.

`install.sh` keeps an existing `runtime.yaml`, so check what is installed
rather than the variant you asked for: it says "`--variant ... NOT applied`"
when it kept one.

**Calibrate.** In Operate, open Devices, pick `ph0` or `do0`, then `calibrate`.

- pH: `mid` first, because calibrating the midpoint clears the low and high
  points. A full calibration is `mid`, then `low`, then `high`, each with the
  probe in that solution and `reference_ph` set to its printed value.
- DO: `atmospheric` alone is a valid single-point calibration. For two points,
  do `zero` (zero-oxygen solution) first, then `atmospheric`. In the zero
  solution the probe reads 0.0 as its floor, so its settling cannot be watched:
  give it a few minutes, then calibrate. `calibrate` runs at the default
  compensation (20 °C, salinity 0, 101.3 kPa), as the datasheet expects, then
  sends back the compensation set before (anolis-provider-ezo 0.6.0+).
- Compensation: the tree sets both probes to `compensation_temp_c` on each
  entry to AUTO and whenever the value changes, replacing any value set by hand
  in MANUAL.

**Check the result.**

- A rejected calibration fails the call with the device's error next to the
  form, for example "device rejected the command (response code 2, syntax
  error)". The probe's calibration is unchanged.
- `ph_calibration_level` (0 to 3) and `do_calibration_level` (0 to 2) show the
  points the probe now holds. After a pH `mid` it reads 1, after `low` 2, after
  `high` 3; after DO `atmospheric` alone, 1. If it reads unavailable, the
  provider could not read it back: the calibration may still have taken, so
  check the reading against the solution.
- Every call that reaches a provider is logged by the runtime.

**Clearing.** `clear_calibration` deletes every calibration point on the probe
in one click, with no confirmation (anolis-workbench#799). Use it only to start
over, and calibrate straight after.

**Finish.** Return the mode to where it was: IDLE, or AUTO to resume the
automation.

## Heater (rlht0)

rlht0 drives the heater pads through relay 1 (gen1 boards have one relay) and
reads two thermocouples: TC1 in the liquid (`t1_c`) and TC2 on the pad surface
(`t2_c`). Nothing in the runtime or the gen1 firmware limits temperature
beyond the loop's own setpoint (feastorg/Slice_RLHT#49). For an unattended
run, start `scripts/heater_guard.py` first; it is described at the end of this
section.

**Power.** Two 12 V / 20 W pads on an 8 L fill, measured on the reference rig
in November 2026:

| Wiring at 12 V | Current | Power | Result |
| --- | --- | --- | --- |
| Series | about 0.77 A | about 9 W | Liquid rose about 3 °C in 8 h, from room: too little to hold a culture temperature |
| Parallel | about 3 A | about 34 W | Liquid to about 41 °C at a 62 °C pad, stirred and aerated |

The supply must deliver the parallel current on top of the rest of the bus. An
undersized supply showed up as 2.6 A instead of 3 A.

**Control.** Close the loop on the pad, not the liquid. The pad setpoint
then caps the pad temperature, and an open pad thermocouple stops the heater.

In AUTO the behavior tree does this. On the operator panel, set the
**Heater** group's pad setpoint and turn it on. While it is on, the tree sends
the five settings below on every entry to AUTO (each starts the tree afresh,
anolis 0.18.0), whenever the setpoint changes, and again every
`command_keepalive_s` (30 s). While it is off, the tree turns the heater off.

**The tree heats only while the impeller stirs** (#165). Turn the **Stirring**
group on as well. The tree turns the heater off within a tick when the
impeller is switched off, or when dcmt0's motor 1
(the impeller, in closed speed) reads braked, reads a speed of 0, or has a
reading that is not OK. A watchdog trip, an e-stop hold and a motor fault each
engage that brake, zero the speed setpoint and keep the motor's mode. While
that hold is in force, dcmt0 refuses the tree's writes, and the tree sends a refused
write again every `command_min_spacing_ms` (`sent`, anolis 0.18.0), so three
refusals put the run in FAULT within about a second of the next write:
at most `command_keepalive_s` after the hold. Recovery is outside AUTO, where
the BLOCK gating policy lets the operator call: leave AUTO, clear the trip or
fault, and enter AUTO again. Each entry to AUTO starts the tree afresh, and
its first write to each DCMT starts by releasing that board's brakes, so its first
tick drives the impeller at `impeller_rpm` again, and the heater comes back on
once the impeller turns. The firmware refuses that release while its hold or
latched fault is still in force, so clear it first. The tree releases the
brakes only once per entry to AUTO: a brake the firmware engages during the
run (its e-stop, watchdog or stall latch) stays on, even after the hold
lifts, until an operator leaves AUTO and enters it again. Releasing a hold
resumes nothing.

**FAULT, the e-stop and startup brake the motors.** The `* -> FAULT` hook
and the software safe state stop both DCMTs (open loop, PWM 0) and then
engage all four brakes, so the impeller and the pumps are held, not
coasting. The runtime runs that safe state on the software e-stop, at every
start (`safety.on_startup`), and when a device comes back, so after a reboot,
an upgrade or a runtime restart the motors are braked. Slice_DCMT accepts engaging a brake even under its own hold. In
MANUAL the brakes stay engaged until an operator releases them
(`set_brake(false, false)`). Entering AUTO releases them: the tree's first
write to each DCMT releases both its brakes, whoever engaged them, so a brake
set in MANUAL is not a lockout for AUTO. The operator panel's Run no longer
asks for the brakes to be released first.

The heater's mode-transition behaviour:

- AUTO → MANUAL leaves the heater as the tree last set it, so a routine
  hand-off doesn't cool the culture;
- MANUAL → IDLE, FAULT and the software e-stop turn it off;
- Stop on the operator panel turns the heater setting off, as it does the
  motors.

**After a hardware e-stop or any slice power loss in AUTO, go MANUAL → AUTO.**
Nothing comes back on by itself. When the slices answer again, the runtime
drives their safe state (heater and motors off) and refuses automation's calls
to them until AUTO is entered again. Operate shows "came back after a loss.
Automation won't drive them until you go MANUAL → AUTO", with a button to
Mode. After three refused calls the run goes to FAULT: since anolis 0.18.0 the
tree sends a refused call again every `command_min_spacing_ms`, so that is about
a second after the first refusal, where it was about 60 s at the 30 s keepalive.
The way back is then FAULT → MANUAL → AUTO. Either way, each entry to AUTO starts
the tree afresh and its first tick sends the five settings again, so nothing
needs retyping.
With the percent gains the pad loop answers within seconds: a 2 °C error is
already full duty. The timings below are from before them. Measured on the
reference rig on 2026-11-07, before anolis 0.18.0: a 10 s e-stop (bus errors from 19:58:50), the
first refused call at 19:59:05, FAULT at 20:00:05, AUTO at 20:00:26, and the
pad rising again from 20:02.

`validation/check_heater.py` checks the tree and these hooks against the mock
providers.

In MANUAL, nothing re-sends the settings. Make these calls on rlht0. Operate
lists each function's arguments in the order below, as the provider declares
them (anolis 0.11.0 with anolis-workbench 0.33.3 or later). Earlier releases
sorted them alphabetically (anolis#731, anolis-workbench#807), so check each
box's label before sending.

1. `set_periods_ms`: `period1_ms` 10000, `period2_ms` 10000. A 10 s window
   saves relay wear, and the liquid's response is hours, not seconds.
2. `set_tc_select`: `channel1_thermocouple` 2, `channel2_thermocouple` 1.
   `channel1_thermocouple` picks the thermocouple that channel 1's loop
   follows, so 2 means the pad. Channel 2 has no relay on gen1. Don't send
   2 / 2: firmware may come to refuse two channels on one thermocouple
   (feastorg/Slice_RLHT#52). Current Slice_RLHT firmware also refuses a
   different selection while that channel's loop runs with a setpoint, which
   is why this step comes before 4 and 5; resending the selection in force is
   accepted.
3. `set_pid_pct_x100`: `kp1_x100` = `heater_pad_kp_pct_x100` (5000 by
   default, kp 50 % of the period per °C), `ki1_x100` =
   `heater_pad_ki_pct_x100` (50, ki 0.5 % per (°C·s)), `kd1_x100` 0, and 0 for
   all three channel 2 gains. The defaults are the pad sweep's
   (feastorg/Slice_RLHT `docs/bench/2026-12-01-pad-tuning.md` at 7e36cb8): at
   28–40 °C the last minute's mean pad reading was within 0.2 °C of setpoint,
   with `t2_c` itself swinging about ±0.7 °C (mostly the MAX6675's 0.25 °C
   steps), and upward steps overshot up to 1.0 °C. kp 50 was the top of the
   grid, each hold was 3 minutes, and the vessel held about 8 L of water, not
   culture. On older RLHT firmware, turning the heater on puts the run in
   FAULT within about 2 s, the log naming `Function not found:
   set_pid_pct_x100`: reflash the RLHT. This needs Slice_RLHT from 8be2ca3, which
   advertises `RLHT_CAP_PID_PERCENT`; bread doesn't offer the call on
   earlier firmware, and the heater's on-sequence then fails.
   `set_pid_x1000`'s ms gains top out at 65.5 ms/°C, about 0.66 % of the
   10 s period per °C, which left the pad loop running on its integral.
4. `set_mode`: `closed_loop`.
5. `set_setpoints`: `setpoint1_c` = the pad setpoint, `setpoint2_c` 0.

**In MANUAL, after any power loss to the slices, send all five again.** That
covers a hardware e-stop, a supply change, or the Pi losing power. The slice
keeps them in RAM only, and boots with defaults: period 1000 ms, gains
1 / 0 / 0, each channel on its own thermocouple. Until the provider re-applies
them (anolis-provider-bread#220), check them by reading back `period1_ms` and
`mode`, and `channel1_thermocouple`, which should read 2, and confirm the
relay comes on (`on1_ms` above 0). The gains have no readback. If the Pi
boots before the slices
answer, rlht0 isn't registered at all: restart the runtime once the slices
are powered (anolis-provider-bread#168).

**Choosing the pad setpoint.** At steady state the heat the pad puts through
the glass is the heat the vessel loses to the room, so the gap between pad and
liquid grows with how far the liquid is above room temperature:

    pad ≈ target + k × (target − room)

Three overnight runs on the reference rig (8 L, stirred) put k at about 1.1:

| Run | Pad | Liquid, steady (mercury) | Room | k |
| --- | --- | --- | --- | --- |
| 2026-11-04, daytime | 62 °C | about 41 °C | not recorded, about 22 °C | about 1.1 |
| 2026-11-07, overnight | 46 °C | 32.0 °C | not recorded | about 1.2 at 20.3 °C |
| 2026-11-08, overnight | 30 °C | 25.0 °C | 20.2–20.5 °C, measured | 1.04–1.11 |

Only the 2026-11-08 run recorded the room. The two earlier k values assume a
room like that night's, or the 2026-11-04 daytime value of about 22 °C. The runs
also differed in impeller speed (80 on 2026-11-04, 100 after), aeration, and
lights, which add heat. So:

1. Read the room temperature, and start at `target + 1.1 × (target − room)`.
   In a 20.5 °C room that is 30 °C for a 25 °C liquid, about 40.5 °C for
   30 °C, and about 55 °C for 37 °C. The 25 °C case is the one measured.
2. Let it settle. On 8 L that takes 10–14 hours. Both overnight runs were
   still rising about 0.03–0.05 °C/h after 12–14 hours.
3. Read the liquid with a reference thermometer. Correct the pad by about
   (1 + k) × the liquid's error: about 2 °C of pad for each 1 °C the liquid
   is low.

The heater can't cool, so a target at or below room temperature can't be
held. Whatever the target, the liquid follows the room by about
k / (1 + k), about 0.5 °C for each 1 °C the room moves. On 2026-11-08 the
room moved 0.3 °C overnight, from 23:00 on. Run the heater with the impeller,
aeration and lights set as they will be for the culture. Keep the impeller
on: unstirred, the vessel stratifies by about 2 °C top to bottom, and the pad
runs hotter for the same heat delivered.

**Reading the liquid temperature.** On the reworked gen1 board, `t1_c` reads
about 1.2 °C high, measured between +0.9 and +1.5 °C against a mercury
thermometer under heater load. On an unreworked gen1 board it reads 2.5 °C
high or more, and higher still while the relay is on: the MAX6675's cold
junction is measured on a board warmer than the thermocouple terminals
(feastorg/Slice_RLHT#86). Check `t1_c` against a reference thermometer before
relying on it.

**Culture loop.** With `heater_culture_loop` on, the tree holds the liquid
thermocouple's reading, `t1_c`, at `culture_setpoint_c`, rather than holding
a fixed pad. It still closes the RLHT's loop on the pad; it sets that loop's
setpoint itself, every `culture_interval_s` (60 s). `culture_setpoint_c` is
compared with `t1_c` as reported, with no correction: if `t1_c` reads off
the liquid's true temperature (see "Reading the liquid temperature"), set
the setpoint accordingly: on a board that reads 1 °C high, set it 1 °C above
the liquid temperature you want.

- the pad setpoint is `culture_setpoint_c + culture_kp × error + integral`,
  where the error is `culture_setpoint_c` less `t1_c`, and the integral grows
  by `culture_ki_per_h × error` per hour;
- the pad setpoint stays between `culture_setpoint_c` and
  `heater_pad_max_c`. Each sample keeps the `t1_c` reading and the integral,
  and the pad is worked out from them on every tick, so a changed setpoint,
  gain or cap applies at once. The integral stays between 0 and
  `heater_pad_max_c − culture_setpoint_c`, so it never holds more than the
  cap can use.

Set `heater_pad_max_c` a few degrees above the fixed pad that "Choosing the
pad setpoint" gives for the target: about 26 °C for 23 °C in a 20.5 °C room,
so the default is 30 °C; a 37 °C culture needs about 55 °C. Keep the margin
small: if TC1 reads wrong but OK, such as out of the liquid at room
temperature, the loop holds the pad at the cap, and the guard's TC1 checks
can't see it. At a 30 °C cap in a 20.5 °C room the liquid then settles near
25 °C. While `t1_c` does not read OK, the pad goes back to
`heater_pad_setpoint_c`, so set that too, as for a fixed pad. The integral
only moves while the heater is on and `t1_c` reads OK, and each entry to AUTO
starts it from 0.

The gains are estimates, not tuned on the rig: the liquid follows the pad
with a gain of about 1 / (1 + k) ≈ 0.48 and a time constant of about 3–4
hours, from a first-order fit to the overnight runs' settling. `culture_kp` 10 puts
about 10 °C on the pad per 1 °C of error, and `culture_ki_per_h` 2 puts the
integral's time constant at 5 hours. TC1 reads in 0.25 °C steps, so each
step moves the pad setpoint about 2.5 °C at `culture_kp` 10; expect
`setpoint1_c` to move by that much from one interval to the next while the
liquid itself barely moves. With the percent pad gains, `t2_c` follows each
upward step within seconds, overshooting up to about 1 °C, and cools back
from a downward one over a minute or two: the heater can't cool. On the first run, watch `setpoint1_c` and `t1_c`
in telemetry. Set the guard's `--pad-max` at about `heater_pad_max_c` + 15 and
`--liquid-max` a few degrees above the target (see "The guard").
`validation/check_culture_loop.py` checks the arithmetic, the bounds, the
integral's rate and limit, and a lowered cap applying at once, against the
mock RLHT, whose `t1_c` always reads 25.0 °C.

**Firmware.** Current Slice_RLHT firmware adds over-temperature, no-rise and
sensor faults. Its no-rise check needs about 1 °C/min at 90 % output or more,
and trips on this vessel in every configuration above
(feastorg/Slice_RLHT#88, open). Anolis reads those faults as
`bread0/rlht0/faults` and clears them with `clear_faults` (bread 0.14.0 and
later, on firmware advertising `RLHT_CAP_FAULTS`), but a no-rise trip still
latches the heater off mid-run. Until #88 is resolved, this rig's RLHT is built
with `-DRLHT_NO_RISE_DELTA_C=-1.0e9`, which keeps the no-rise check from ever
latching while overtemp and sensor faults still do (docs/quickstart-on-pi.md,
"Slice firmware"). That removes the one firmware check for a pad
thermocouple (TC2) that has come off the pad: it reads near room temperature,
the loop drives full output, and neither overtemp nor the sensor fault can see
it, since both read that same probe. With the override, run
`scripts/heater_guard.py`: its detach check (`--detach-delta`,
`--detach-seconds`) and `--liquid-max` both read the liquid thermocouple (TC1),
which still catches it. Set `--liquid-max` for the culture; it defaults to
45 °C.

**The guard.** `scripts/heater_guard.py` polls rlht0 every 31 s and appends a
CSV row. A row is one instant, not an average. The 31 s steps through the
relay's 10 s cycle. At 30 s every row caught the relay at nearly the same
point, drifting only by each request's few milliseconds: on
the reference rig on 2026-11-07, the guard read it on in nearly every row from
05:00 while the duty was 54–57 %. Take the duty from the telemetry.

The guard sends the software e-stop, whose safe-state hooks turn the heater
off, and confirms the latch, when:

- the pad goes over `--pad-max` (default 70 °C; use about setpoint + 15);
- the liquid goes over `--liquid-max` (default 45 °C);
- there is no good reading for 120 s;
- the pad reads below the liquid for 30 min, meaning its thermocouple is off
  the pad.

Run it under the runtime's environment, so it outlives your shell:

```bash
sudo systemd-run --unit=heater-guard \
  --property=EnvironmentFile=/etc/anolis/runtime.env \
  /usr/bin/python3 -u scripts/heater_guard.py ~/heater-run.csv --pad-max 70
# stop it after the run:
sudo systemctl stop heater-guard
```

It also stops when the slices lose power for 2 minutes: an e-stop, a supply
change, or rework. Restart it after.

## Automation parameter reference

All parameters are runtime-tunable over HTTP (`POST /v0/parameters` on the
runtime, directly or through the workbench and its `/v0` proxy) while running
the `automation` or `full` profile; there is no dedicated CLI for them.

| Parameter                   | Type  | Default | Description                           |
| --------------------------- | ----- | ------- | ------------------------------------- |
| `impeller_enable`           | bool  | false   | Enable the impeller (dcmt0 motor 1)   |
| `impeller_rpm`              | int64 | 190     | Impeller speed in closed loop, 30–200 RPM, the range tested with the feedforward (see "Impeller speed loop"). `impeller_enable` stops it |
| `impeller_ff_static_pwm`    | int64 | 0       | Impeller feedforward static PWM, 0–255 (see "Impeller speed loop") |
| `impeller_ff_rpm_per_pwm_x1000` | int64 | 1494 | Impeller feedforward rpm per PWM x1000, 0–65535 |
| `impeller_ff_trim_pwm`      | int64 | 20      | Bound on the impeller speed loop's PI trim, PWM 0–255 |
| `pump1_reverse`            | bool  | false   | Run pump1 backwards (PWM −255); read when it starts and held until it stops (see "Pumps") |
| `pump1_run_requests`       | int64 | 0       | Run now counter: each increase runs pump1 once for `pump1_run_now_s` |
| `pump1_run_now_s`          | int64 | 5       | Length of a Run now pulse, 1–3600 s |
| `pump1_schedule_enable`    | bool  | false   | Run pump1 on its schedule |
| `pump1_startup_delay_s`    | int64 | 60      | Delay from enabling the schedule to its first pulse, 0–3600 s |
| `pump1_interval_s`         | int64 | 900     | Interval between scheduled pulses, 1–86400 s |
| `pump1_pulse_s`            | int64 | 5       | Length of a scheduled pulse, 1–3600 s; must be less than `pump1_interval_s` |
| `pump1_max_pulses_per_hour` | int64 | 0      | Rate cap on scheduled pulses (0 = unlimited) |
| `pump2_reverse`            | bool  | false   | Run pump2 backwards (PWM −255); read when it starts and held until it stops (see "Pumps") |
| `pump2_run_requests`       | int64 | 0       | Run now counter: each increase runs pump2 once for `pump2_run_now_s` |
| `pump2_run_now_s`          | int64 | 5       | Length of a Run now pulse, 1–3600 s |
| `pump2_schedule_enable`    | bool  | false   | Run pump2 on its schedule |
| `pump2_startup_delay_s`    | int64 | 60      | Delay from enabling the schedule to its first pulse, 0–3600 s |
| `pump2_interval_s`         | int64 | 900     | Interval between scheduled pulses, 1–86400 s |
| `pump2_pulse_s`            | int64 | 5       | Length of a scheduled pulse, 1–3600 s; must be less than `pump2_interval_s` |
| `pump2_max_pulses_per_hour` | int64 | 0      | Rate cap on scheduled pulses (0 = unlimited) |
| `turbidity_enable`          | bool  | false   | Enable the turbidity sampler (dcmt1 motor 1) |
| `turbidity_interval_s`      | int64 | 900     | Interval between turbidity bursts, 60–86400 s (see "Turbidity") |
| `turbidity_kick_pwm`        | int64 | 255     | Turbidity motor PWM for each burst's first second, 0–255 |
| `turbidity_run_pwm`         | int64 | 128     | Turbidity motor PWM for the rest of the burst, 0–255; it needs about 128 to move |
| `heater_enable`             | bool  | false   | Hold the heater at the pad setpoint while the impeller stirs; off turns the heater off (see "Heater") |
| `heater_pad_setpoint_c`     | double | 0.0    | Pad setpoint, 0–65 °C; 0 is off. The liquid settles well below it. With the culture loop on, the fallback while `t1_c` does not read OK |
| `heater_pad_kp_pct_x100`    | int64 | 5000    | RLHT pad loop kp x100, % of the relay period per °C, 0–65535 |
| `heater_pad_ki_pct_x100`    | int64 | 50      | RLHT pad loop ki x100, % of the relay period per (°C·s), 0–65535 |
| `heater_culture_loop`       | bool  | false   | Set the pad setpoint from the liquid thermocouple (see "Culture loop") |
| `culture_setpoint_c`        | double | 23.0   | The `t1_c` reading the culture loop holds, 0–45 °C, compared with `t1_c` as reported; also the pad setpoint's floor |
| `heater_pad_max_c`          | double | 30.0   | The culture loop's highest pad setpoint, 0–65 °C; keep it a few degrees above the pad the target needs |
| `culture_kp`                | double | 10.0   | Pad °C per °C of `t1_c` error, 0–50 |
| `culture_ki_per_h`          | double | 2.0    | Pad °C per °C of `t1_c` error per hour, 0–100 |
| `culture_interval_s`        | int64 | 60      | How often the culture loop sets the pad, 5–600 s |
| `compensation_temp_c`       | double | 25.0   | Temperature the pH and DO probes compensate for, 0–100 °C; sent on each entry to AUTO and on change |
| `command_keepalive_s`       | int64 | 30      | Keepalive interval for motor and heater commands |
| `command_min_spacing_ms`    | int64 | 500     | Minimum spacing between commands      |

### Pumps

bioreactor-dual-dosing has two peristaltic pumps with the same controls: pump1 on
dcmt0 motor 2 and pump2 on dcmt1 motor 2. What each is for (feed, sample,
harvest) is its label on the operator panel, in `machine-profile.yaml`; the
tree treats both alike. A pump runs on/off at PWM 255, since both barely turn
at 60, while its schedule's pulse or a Run now pulse is active. When both are
active it runs for as long as either lasts; they don't queue behind each
other.

- **Run now.** The panel's "Run pump N now" button increases
  `pumpN_run_requests` by one; in AUTO the tree runs the pump at once for
  `pumpN_run_now_s`. A press while that pulse runs adds nothing (`max_queued`
  1). The panel refuses a press outside AUTO, since the tree reads presses
  only while it runs, and while that pump's brake is engaged.
- **Schedule.** With `pumpN_schedule_enable` on, the pump runs for
  `pumpN_pulse_s` every `pumpN_interval_s`, the first pulse
  `pumpN_startup_delay_s` after the schedule is switched on or AUTO is
  entered, within `pumpN_max_pulses_per_hour`. Both schedules are off by
  default. The panel's Run switches neither on; its Stop switches both off.
- **Direction.** `pumpN_reverse` runs the pump backwards, at PWM −255, for a
  rig whose tubing is the other way round. The tree reads it when the pump
  starts and keeps that direction until it stops, so a change takes effect
  the next time it starts and a running pulse never reverses. Scheduled and
  Run now pulses that overlap are one run of the pump, in the direction it
  started with: a Run now press during a scheduled pulse runs in that
  pulse's direction, and a scheduled pulse that starts during a reversed Run
  now runs reversed until the pump stops. Nothing in the tree
  changes it: a reversed feed line pulls culture back up the tube.
- **Schedules with two pumps.** Nothing in this project senses the liquid
  level. A schedule that feeds with one pump and removes with the other
  relies on both pumps moving what their pulse lengths assume; if the
  removing pump stalls or its tube comes off, the feeding pump keeps going.
- **Parameters reset on restart.** Like every parameter here, both schedules
  are off again after a runtime restart (see "Parameters are not persisted"
  below); re-enable them after one.

The pump parameters replace the `dose_*` parameters, which were pump1's
schedule, and `sample_requests`, `sample_request_delay_s` and
`sample_request_pulse_s` with the "Sample now" button, which were pump2's
Run now. Values set under the old names don't carry over.
`validation/check_pumps.py` checks Run now, the schedule and the direction on
both pumps against mock bread and ezo providers.

> **A pulse must be shorter than its interval.** Each parameter is checked
> against its own range only, so `pump1_interval_s: 3` is accepted while
> `pump1_pulse_s` is 5. The tree then runs no scheduled pulse on that pump,
> whether or not its schedule is on; Run now still runs it, and the other
> motor on its DCMT is still written. The runtime
> stays in AUTO, and logs `[PeriodicPulseWindowNode] Invalid scheduling
> inputs` at ERROR every tick until the schedule is valid again
> (anolishq/anolis-projects#103). `validation/check_invalid_pump_schedule.py`
> checks this on pump1 against mock bread and ezo providers.

### Turbidity

`turbidity_enable` runs the turbidity motor (dcmt1 motor 1) in one burst every
`turbidity_interval_s`, from the first tick it is enabled:
`turbidity_kick_pwm` (255) for the first second, to break the motor free,
then `turbidity_run_pwm` (128) until 18.5 s, then off. The motor needs about
50 % duty (PWM 128) or more to move, and only whines at 60, so do not set
`turbidity_run_pwm` lower. The burst's timing is fixed in the tree. The
sensor reads on dcmt1's port 1 terminal B as the raw ADC counts
`bread0/dcmt1/input_p1b`; turning the counts into turbidity is the analysis'.
The operator panel shows that raw reading as last polled, every
`polling.interval_ms` (2.5 s), not an OD. Between bursts the sampler has
been seen resting both in the liquid and in air on the rig (2026-12-02), so
`input_p1b` between bursts is not a reading of the liquid.
The other three input pins are listed in the runtime config's
`health.excluded_signals`, so their `QUALITY_UNKNOWN` does not mark dcmt1
stale. `validation/check_turbidity.py` times one burst against the mock
providers. Changing `turbidity_interval_s` while the sampler runs keeps the
schedule's start, so the next burst can begin part-way in, at
`turbidity_run_pwm` without its first second at `turbidity_kick_pwm`, or be
cut short; change it with the sampler off, or let
one burst pass. Each entry to AUTO starts a burst at once, after the pH and
DO compensation calls, which take seconds on the rig. The tree sends them
before any motor or heater write, so on AUTO entry the burst and the pump
schedules start after them. A slow call during a later kick or pump pulse
still holds it until the next tick: compensation after a change of
`compensation_temp_c`, or its resend after a failed call.

### Impeller speed loop

Before it sets dcmt0's motor modes, the tree sends `set_speed_ff` each time it
writes the stirring state: motor 1's from `impeller_ff_static_pwm` (0),
`impeller_ff_rpm_per_pwm_x1000` (1494, 1.494 rpm per PWM) and
`impeller_ff_trim_pwm` (the PI trim's bound, 20 PWM), motor 2 all zeros. The
defaults are the bench values, recorded in feastorg/Slice_DCMT
`docs/bench/2026-12-01-rig-bring-up.md` (at 408ec63): in the vessel they held 30, 50, 70,
100 and 200 rpm, each within 5 % in 0.22 s (by 200 ms RPM; 1.02 s by 1 s RPM),
with no fault. `impeller_rpm`'s
range is that tested 30–200, with the default feedforward. The firmware keeps them in RAM only, so a dcmt0
reset loses them until the tree's next write. The PWM is about
`impeller_rpm / 1.494` plus at most 20 at the defaults. At 200 rpm the bench
held PWM 136–148; the worst case is about 154, over the run's 150 limit,
which is accepted. A different feedforward changes all of that. If the
feedforward plus the trim falls short of the PWM the impeller needs to turn
(too steep a slope, or a slope of 0, which is no speed term, with a small
nonzero static or trim), it stalls: the firmware's stall latch brakes both
dcmt0 motors and the run goes to FAULT (see "Impeller jams"). With all three
at 0 there is no drive at all: the impeller stays still and nothing faults,
since the stall latch watches only a nonzero drive. If the slope is too
shallow, the feedforward overshoots, and when the excess is more than the
trim's bound the loop cannot pull it back, so the impeller runs fast toward
full PWM and nothing refuses it. `impeller_ff_trim_pwm` 255 means no bound
on the trim. Change the feedforward only from a bench refit.
Speeds above 200 rpm need the feedforward refitted over PWM 30–255 first, and
speeds below 30 are untested.

Pump1 (dcmt0 motor 2) runs on/off at PWM 255 (see "Pumps").

### Impeller jams

The impeller runs closed-loop speed on its encoder. A jam shows without any
tree logic: the firmware's stall latch brakes the board and latches a fault,
which reads in `bread0/dcmt0/faults` and the FAULT flag, and the impeller's
speed (`motor1_value`) reads 0 while its encoder count (`motor1_position`)
stops advancing. The heater turns off with it, and the tree's refused writes
put the run in FAULT (see "Heater"). Leave AUTO, clear the fault with
`clear_faults`, and enter AUTO again: the fresh tree releases the brakes and
drives the impeller at its first tick.

> **Parameters are not persisted.** Every value above reverts to the default in
> this table whenever the runtime restarts — including across an upgrade. A
> setting you changed during a run is gone after a restart. At startup the
> runtime logs `[Runtime] Parameter '<name>' at config default <value>` for each
> parameter, and `GET /v0/parameters` reports `source: "default"` for every
> value not set since the restart. Re-apply anything you tuned before re-enabling
> actuation, and treat the defaults as what the machine will actually do the
> moment it comes back.
>
> The *current* value of every parameter, and whether it is a default or an
> operator value, is in `GET /v0/parameters`. While in AUTO, the behaviour tree
> logs each parameter it reads with `GetParameter` on every tick, but at
> debug level only (anolishq/anolis#612), so with this config's
> `logging: level: info` no such line appears. Parameters read with
> `GetParameterBool` or `GetParameterInt64` are not logged at all.

## DCMT channel map

| Device       | Channel | Assignment                                     |
| ------------ | ------- | ---------------------------------------------- |
| dcmt0 (0x14) | motor1  | Impeller (stirring): closed-loop speed, encoder on port 1, 848 counts per output turn (the firmware default) |
| dcmt0 (0x14) | motor2  | pump1: Run now and `pump1_*` schedule, open loop |
| dcmt1 (0x15) | motor1  | Turbidity motor: one burst per `turbidity_interval_s`, open loop |
| dcmt1 (0x15) | motor2  | pump2: Run now and `pump2_*` schedule, open loop |
