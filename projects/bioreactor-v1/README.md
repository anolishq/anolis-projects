# Bioreactor v1

Stirred bioreactor with closed-loop impeller speed, dosing, turbidity sampling,
temperature control, pH, and dissolved oxygen sensing.

## Hardware topology

| Provider | Device | Role |
|---|---|---|
| bread0 (CRUMBS) | rlht0 (0x13) | Temperature (thermocouple inputs, relay heater control) |
| bread0 (CRUMBS) | dcmt0 (0x14) | Impeller (m1, closed-loop speed on its encoder), dose pump (m2) |
| bread0 (CRUMBS) | dcmt1 (0x15) | Turbidity motor (m1; sensor on port 1 B), sample pump (m2) |
| ezo0 (EZO) | ph0 (0x63) | pH sensor |
| ezo0 (EZO) | do0 (0x61) | Dissolved oxygen sensor |

The Slice boards are gen1. The DCMTs run module major 5 (per-motor modes): the
one at 0x14 is built from env `gen1_nano_m1enc_speed` with `-DI2C_ADR=20
-DMOTOR1_CPR=672`, the one at 0x15 from `gen1_nano_analog1`. The gen1 RLHT has one relay, on D6: relay 2 (D7)
is not connected, so `relay2_on` and the channel-2 duty drive nothing. The
board generation is a build flag and cannot be read over the bus.

## Runtime variants

| Variant | Telemetry | Automation | Config file |
|---|---|---|---|
| manual | ✗ | ✗ | `config/anolis-runtime.bioreactor.manual.yaml` |
| telemetry | ✓ | ✗ | `config/anolis-runtime.bioreactor.telemetry.yaml` |
| automation | ✓ | ✓ | `config/anolis-runtime.bioreactor.automation.yaml` |
| full | ✓ | ✓ | `config/anolis-runtime.bioreactor.full.yaml` |

## Behavior tree

`behaviors/bioreactor_stir_dual_dosing.xml` — holds the impeller at `impeller_rpm` in closed-loop
speed, runs the dose pump on its schedule and the turbidity motor in fixed bursts, runs the sample pump on
"Sample now", and holds the heater only while the impeller stirs (see docs/runbook.md).

## Quick start

To install on a Pi as an appliance, follow [docs/quickstart-on-pi.md](docs/quickstart-on-pi.md):
host prep (`host/prep-raspberrypi-os.sh`), then anolis's `install.sh`. For running
from sibling source builds, see [docs/runbook.md](docs/runbook.md).
