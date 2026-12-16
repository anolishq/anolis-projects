# Bioreactor v1 mechanical twin

Two vessels side by side with [bioreactor-v1](../bioreactor-v1/)'s stirring and heating, for testing
stirring, heating and the exhaust conditioner. It has none of v1's sensors: no pH, dissolved oxygen,
room air or turbidity. The exhaust conditioner is passive, cooled by a cold tap-water line, and
nothing here drives it.

**Not deployable yet:** the I2C addresses are `TBD` in
`config/provider-bread.mechtwin.yaml`, and the provider refuses the config until they are filled in.

## Hardware topology

| Provider | Device | Role |
|---|---|---|
| bread0 (CRUMBS) | rlht0 (TBD) | Vessel A: TC1 in the liquid, TC2 on the heater pad, relay 1 the pad |
| bread0 (CRUMBS) | rlht1 (TBD) | Vessel B: as vessel A |
| bread0 (CRUMBS) | dcmt0 (TBD) | Stirrers: m1 vessel A, m2 vessel B, both open loop, no encoders |

The Slice boards are gen2, on Arduino Nano (ATmega328P). The RLHTs are built from Slice_RLHT env
`gen2_nano`; relay 2 on each is not connected. The DCMT is built from Slice_DCMT env
`gen2_nano_noenc`. The board generation is a build flag and cannot be read over the bus.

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

The last command runs in an anolis checkout. Add `--with-observability` for the telemetry
variant's InfluxDB and Grafana.
