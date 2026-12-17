# Bioreactor v1 mechanical twin

Two vessels side by side with [bioreactor-v1](../bioreactor-v1/)'s stirring and heating, for testing
stirring, heating and the exhaust conditioner. It has none of v1's sensors: no pH, dissolved oxygen,
room air or turbidity. The exhaust conditioner is passive, cooled by a cold tap-water line, and
nothing here drives it.

## Hardware topology

| Provider | Device | Role |
|---|---|---|
| bread0 (CRUMBS) | rlht0 (0x13) | Vessel A: TC1 in the liquid, TC2 on the heater pad, relay 2 the pad |
| bread0 (CRUMBS) | rlht1 (0x14) | Vessel B: as vessel A |
| bread0 (CRUMBS) | dcmt0 (0x15) | Stirrers: m1 vessel A, m2 vessel B, both open loop, no encoders |

The Slice boards are gen2, on Arduino Nano (ATmega328P). The RLHTs are built from Slice_RLHT env
`gen2_nano`; each pad is on relay 2, and relay 1 drives no heater. The DCMT is built from Slice_DCMT env
`gen2_nano_noenc`. The board generation is a build flag and cannot be read over the bus.

Each board needs its own address, set at build time with `-DI2C_ADR=<addr>`. Built without it,
every RLHT answers at 0x13 (19) and the DCMT at 0x15 (21), so the two RLHTs collide: build at
least one of them with the flag, and write the addresses into
`config/provider-bread.mechtwin.yaml`.

## Heaters in MANUAL

The pad is on relay 2, so channel 2 is the heater. A gen2 RLHT boots with each channel's loop on
its own thermocouple, so channel 2 follows TC2, the pad, with no `set_tc_select`. On vessel A on
2026-12-17, relay 2 at 85 % open loop took TC2 from 23.5 to 29.8 °C in 180 s, and TC1 from 23.8 to
25.0 °C; relay 1 at 85 % for 180 s left both within 1 °C of the room.

Before closed loop, on each of rlht0 and rlht1, make the calls in bioreactor-v1's
[runbook](../bioreactor-v1/docs/runbook.md#heater-rlht0), "Heater (rlht0)", for channel 2 instead
of channel 1: `set_periods_ms` with `period2_ms` 10000, `set_pid_pct_x100` with the pad gains on
channel 2 and 0 on channel 1, `set_mode` `closed_loop`, then `set_setpoints` with `setpoint1_c` 0
and `setpoint2_c` the pad setpoint. Those gains are from bioreactor-v1's pad and are not tuned for
these pads. The slice keeps the period and gains in RAM only: send them again after any power loss
to the slices.

## The I2C bus

The slices are on a Loaf backplane behind a BSS138 level shifter. On that bus the Pi 4's hardware
I2C controller lost about 14 % of replies, and the `i2c-gpio` software controller lost none
([feastorg/CRUMBS#161](https://github.com/feastorg/CRUMBS/issues/161)), so
`host/prep-raspberrypi-os.sh` turns `i2c_arm` off and serves bus 1 with `i2c-gpio` on GPIO 2/3 at
about 50 kHz. Those runs were on a gen2 Nano Every DCMT; this machine's gen2 Nano boards have not
been run on it yet.

## Runtime variants

| Variant | Telemetry | Automation | Config file |
|---|---|---|---|
| manual | ✗ | ✗ | `config/anolis-runtime.mechtwin.manual.yaml` |
| telemetry | ✓ | ✗ | `config/anolis-runtime.mechtwin.telemetry.yaml` |

The automation variant comes next, once its setpoints and limits are decided.

## Install on the Pi

Host prep first, then anolis's `install.sh`, as for
[bioreactor-v1](../bioreactor-v1/docs/quickstart-on-pi.md):

```bash
sudo projects/bioreactor-v1-mechtwin/host/prep-raspberrypi-os.sh --check   # what is missing
sudo projects/bioreactor-v1-mechtwin/host/prep-raspberrypi-os.sh           # then reboot if it says so
sudo tools/install.sh --project /path/to/anolis-projects/projects/bioreactor-v1-mechtwin
```

The last command runs in an anolis checkout and installs the manual variant. For the telemetry
variant, add `--variant telemetry --with-observability`, which also installs InfluxDB and Grafana;
`--with-observability` alone leaves the runtime on manual, which sends InfluxDB nothing. On a
machine already installed, an upgrade keeps its `runtime.yaml` and ignores `--variant`: re-run with
`--replace-config`, or edit `/opt/anolis/config/runtime.yaml` in place (anolis
`docs/deploy/install-sh.md`, "Choosing a runtime variant").
