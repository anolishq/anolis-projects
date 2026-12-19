# Twin-vessel bioreactor

Two vessels side by side with [bioreactor-dual-dosing](../bioreactor-dual-dosing/)'s stirring and heating, for testing
stirring, heating and the exhaust conditioner. Of its sensors it has only the room-air BME280, on a
bus of its own: no pH, dissolved oxygen or turbidity. The exhaust conditioner is passive, cooled by a
cold tap-water line, and nothing here drives it.

## Hardware topology

| Provider | Device | Role |
|---|---|---|
| bread0 (CRUMBS) | rlht0 (0x13) | Vessel A: TC1 in the liquid, TC2 on the heater pad, relay 2 the pad |
| bread0 (CRUMBS) | rlht1 (0x14) | Vessel B: as vessel A |
| bread0 (CRUMBS) | dcmt0 (0x15) | Stirrers: m1 vessel A, m2 vessel B, both open loop, no encoders |
| adafruit0 | room0 (0x76) | Room air: temperature, humidity and pressure (BME280), on `/dev/i2c-3` |

The Slice boards are gen2, on Arduino Nano (ATmega328P). Each pad is on its RLHT's relay 2, and
relay 1 drives no heater. The board generation is a build flag and cannot be read over the bus.

## Slice firmware

Flash each board from its repo's `firmware/` with these builds. The RLHT flags are not optional:

| Slice | Address | Build |
| --- | --- | --- |
| RLHT, vessel A (rlht0) | 0x13 | `PLATFORMIO_BUILD_FLAGS="-DRLHT_NO_RISE_DELTA_C=-1.0e9" pio run -e gen2_nano -t upload` |
| RLHT, vessel B (rlht1) | 0x14 | `PLATFORMIO_BUILD_FLAGS="-DRLHT_NO_RISE_DELTA_C=-1.0e9 -DI2C_ADR=20" pio run -e gen2_nano -t upload` |
| DCMT, both stirrers (dcmt0) | 0x15 | `pio run -e gen2_nano_noenc -t upload` |

**Turn the RLHT's no-rise check off, as bioreactor-dual-dosing does.** Slice_RLHT latches a no-rise fault
when, in closed loop at 90 % output or more, the loop's thermocouple gains less than 2 °C in 120 s
(`firmware/src/main.cpp`, `heaterFaultBits`). Here that thermocouple is TC2, on a pad pressed
against about 8 L of water, which slows the pad's rise long before the setpoint. It trips on this
load in every configuration measured on bioreactor-dual-dosing (feastorg/Slice_RLHT#88). On this rig on
2026-12-17, a default build latched it (H2_NO_RISE) about 4 minutes into heating vessel A to 40 °C,
with the pad at 32 °C. The fault holds both relays off and refuses every set, so the run went to
FAULT. `-DRLHT_NO_RISE_DELTA_C=-1.0e9` makes every reading at near-full output count as a rise, so
the check never latches; over-temperature and sensor faults still do. That also removes the only
firmware check for TC2 coming off the pad, as bioreactor-dual-dosing's
[runbook](../bioreactor-dual-dosing/docs/runbook.md), "Firmware", explains.

**Give each RLHT its own address.** Built without `-DI2C_ADR`, every RLHT answers at 0x13 (19) and
the DCMT at 0x15 (21), so the two RLHTs collide. The addresses above are the ones in
`config/provider-bread.mechtwin.yaml`.

The tree's `set_pid_pct_x100` needs Slice_RLHT from 8be2ca3, which advertises
`RLHT_CAP_PID_PERCENT`, as bioreactor-dual-dosing's quickstart says.

## Heaters in MANUAL

The pad is on relay 2, so channel 2 is the heater. A gen2 RLHT boots with each channel's loop on
its own thermocouple, so channel 2 follows TC2, the pad, with no `set_tc_select`. On vessel A on
2026-12-17, relay 2 at 85 % open loop took TC2 from 23.5 to 29.8 °C in 180 s, and TC1 from 23.8 to
25.0 °C; relay 1 at 85 % for 180 s left TC2 between 23.0 and 24.3 °C.

Before closed loop, on each of rlht0 and rlht1, make the calls in bioreactor-dual-dosing's
[runbook](../bioreactor-dual-dosing/docs/runbook.md#heater-rlht0), "Heater (rlht0)", for channel 2 instead
of channel 1: `set_periods_ms` with `period2_ms` 10000, `set_pid_pct_x100` with the pad gains on
channel 2 and 0 on channel 1, `set_mode` `closed_loop`, then `set_setpoints` with `setpoint1_c` 0
and `setpoint2_c` the pad setpoint. Those gains are from bioreactor-dual-dosing's pad and are not tuned for
these pads. The slice keeps the period and gains in RAM only: send them again after any power loss
to the slices.

## The I2C bus

The slices are on a Loaf backplane behind a BSS138 level shifter. On that bus the Pi 4's hardware
I2C controller lost about 14 % of replies, and the `i2c-gpio` software controller lost none
([feastorg/CRUMBS#161](https://github.com/feastorg/CRUMBS/issues/161)), so
`host/prep-raspberrypi-os.sh` turns `i2c_arm` off and serves bus 1 with `i2c-gpio` on GPIO 2/3 at
about 50 kHz. Those runs were on a gen2 Nano Every DCMT. On this machine's gen2 Nano boards, on
2026-12-17, a 120 s soak read the three slices 1,017 times with no failure.

The BME280 is on a second bus, `/dev/i2c-3`: the Pi 4's hardware `i2c3` controller on GPIO 4/5
(header pins 7 and 29), at 3.3 V with no shifter. Host prep adds `dtoverlay=i2c3,pins_4_5`. Kept
off the slice bus, a fault on the sensor or its cable cannot fail the slices' reads, which would
fault the run. The tree never calls the sensor, so once the runtime is up, losing it (its bus,
the device or the provider process) leaves the vessels running. At startup it is different: a
provider that cannot be started, or does not answer its Hello or WaitReady, stops the whole
runtime, vessels included. The hardware controller suits it: the BME280 does not clock-stretch. Until the next
reboot, `sudo dtoverlay i2c3` loads the bus without one.

With no `/dev/i2c-3` the provider starts with no devices and keeps running, with only warnings in
the log, so after any restart check that `GET /v0/devices` lists `adafruit0/room0` and that it
reads with quality OK. Fix a missing bus with host prep or `sudo dtoverlay i2c3`, never with the
provider's suggested `raspi-config nonint do_i2c 0`: that turns `i2c_arm` on over GPIO 2/3 at once,
beside `i2c-gpio`, mid-run, and does not create `/dev/i2c-3`.

## Runtime variants

| Variant | Telemetry | Automation | Config file |
|---|---|---|---|
| manual | ✗ | ✗ | `config/anolis-runtime.mechtwin.manual.yaml` |
| telemetry | ✓ | ✗ | `config/anolis-runtime.mechtwin.telemetry.yaml` |
| automation | ✓ | ✓ | `config/anolis-runtime.mechtwin.automation.yaml` |

## Behavior tree

`behaviors/mechtwin_stir_heat.xml`, in the automation variant, holds each vessel from its own
parameters (`stir_a_*`, `heater_a_enable`, `pad_a_setpoint_c`, and the same for B):

- **Stirrers:** dcmt0 motor 1 (vessel A) and motor 2 (vessel B) open loop at their PWM while
  enabled. The first write in each AUTO run releases both brakes.
- **Heaters:** rlht0 (vessel A) and rlht1 (vessel B) closed loop on channel 2, TC2, at the pad
  setpoint, with the gains in `heater_pad_kp_pct_x100` and `heater_pad_ki_pct_x100`. A heater runs
  only while its vessel is stirred: its enable on, its stirrer on, and that motor read with its
  brake released. When that stops holding, the heater gets the safe state's three off calls at the
  next emit, at most `command_min_spacing_ms` after the last one. A brake is read at each poll, every 2.5 s, so a brake the firmware engages is
  seen up to a poll later.
- **Resends:** each device's commands go out on change and every `command_keepalive_s`, and a
  failed send is retried.

Leaving AUTO for MANUAL, or MANUAL for IDLE, turns the heaters off and then stops the stirrers.
Unlike bioreactor-dual-dosing, which keeps its heater on into MANUAL, the heaters go off on leaving AUTO
too. Entering FAULT also brakes the stirrers. A hook call that fails vetoes the change and leaves
the run in AUTO, with whatever the hook had already turned off back on at the next keepalive; FAULT
or the software stop then leaves AUTO.

**A slice read that fails stops both vessels.** A device whose poll fails every retry is latched: the
runtime refuses automation calls to it, and after `max_consecutive_call_failures` (3) refused calls
the run enters FAULT, which stops both vessels. Three calls that fail on the bus do the same. On a
mock bus, an outage of about a second did this within one keepalive. When the device answers again
the runtime re-runs its safe state, and the run resumes only when an operator goes FAULT → MANUAL →
AUTO (anolis `docs/safety.md`).

A DCMT that resets between polls is not latched: it boots at PWM 0 with its brakes released, so
the heaters stay on with the stirrers stopped until the next keepalive sends the PWM again, up to
`command_keepalive_s` (30 s) later. The pad loops hold the pads at their setpoints meanwhile.

## Install on the Pi

Host prep first, then anolis's `install.sh`, as for
[bioreactor-dual-dosing](../bioreactor-dual-dosing/docs/quickstart-on-pi.md):

```bash
sudo projects/bioreactor-twin-vessel/host/prep-raspberrypi-os.sh --check   # what is missing
sudo projects/bioreactor-twin-vessel/host/prep-raspberrypi-os.sh           # then reboot if it says so
sudo tools/install.sh --project /path/to/anolis-projects/projects/bioreactor-twin-vessel
```

The last command runs in an anolis checkout and installs the manual variant. For the telemetry
variant, add `--variant telemetry --with-observability`, which also installs InfluxDB and Grafana;
`--with-observability` alone leaves the runtime on manual, which sends InfluxDB nothing. On a
machine already installed, an upgrade keeps its `runtime.yaml` and ignores `--variant`: re-run with
`--replace-config`, or edit `/opt/anolis/config/runtime.yaml` in place (anolis
`docs/deploy/install-sh.md`, "Choosing a runtime variant").

`install.sh` installs only an inert variant, so the automation variant is switched to by hand, as in
bioreactor-dual-dosing's [quickstart](../bioreactor-dual-dosing/docs/quickstart-on-pi.md), section 3. Install with
`--variant telemetry --with-observability` first: the automation variant records to InfluxDB, and
without it the runtime runs on and records nothing, logging one ERROR (`No API token configured`).
The installed copy already has its paths rewritten:

```bash
sudo cp /opt/anolis/projects/bioreactor-twin-vessel/config/anolis-runtime.mechtwin.automation.yaml \
        /opt/anolis/config/runtime.yaml
sudo systemctl restart anolis-runtime
```

Before starting a run, check `GET /v0/telemetry/status`: `running` true, `total_failed` 0, and
`total_written` rising between reads. `connected` alone is not enough: it is also true when
InfluxDB refuses the writes.

### Upgrading during a run

A runtime restart closes the open run as abandoned, starts in IDLE with the safe state applied, and
resets every parameter to its config default, so the enables come back off. To upgrade mid-run with
one restart, at a marked break:

1. Note the parameters (`GET /v0/parameters`).
2. Run host prep. It reports `REBOOT REQUIRED` for an overlay it adds, and the workbench shows a
   reboot pending until the next boot; load the overlay now with `sudo dtoverlay <name>` instead.
3. Run `install.sh` with the same project and `--keep-hostname`, plus `--no-start`: without it the
   install restarts the runtime itself, on the old `runtime.yaml`, and the run stops there. The
   upgrade keeps `runtime.yaml`, so a provider the change adds does not run until the automation
   config is copied over it.
4. Run each new provider binary as `anolis`, for example
   `sudo -u anolis /opt/anolis/bin/anolis-provider-adafruit --version` and
   `sudo -u anolis /opt/anolis/bin/anolis-provider-adafruit --check-host
   /opt/anolis/projects/bioreactor-twin-vessel/config/provider-adafruit.mechtwin.yaml`, and copy the
   current `runtime.yaml` aside to restore.
5. Mark the break in the run. Copy the automation config over `runtime.yaml` and restart (the
   break starts here). A provider that fails its Hello or its WaitReady stops the runtime, and
   systemd restarts it every 5 s with the vessels off: then restore the old `runtime.yaml` and
   restart.
6. Confirm every provider and device, and telemetry as above. Set the parameters again, go MANUAL →
   AUTO, and open a new run.
