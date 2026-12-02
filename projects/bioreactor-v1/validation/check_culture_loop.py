#!/usr/bin/env python3
"""The culture loop sets the heater's pad setpoint from the liquid thermocouple.

Runs the bioreactor-v1 automation config and behavior tree on a local
anolis-runtime, against anolis-provider-bread and anolis-provider-ezo in mock
mode. The mock RLHT's t1_c always reads 25.0 C with quality OK. With the
impeller and the heater on, a 29 C heater_pad_setpoint_c (a value no step
below computes) and
culture_interval_s 5, it:

1. leaves heater_culture_loop off, and expects the pad held at 29 C;
2. turns the loop on with culture_t1_offset_c 0, culture_setpoint_c 26,
   culture_kp 10, culture_ki_per_h 0 and heater_pad_max_c 40, and expects
   26 + 10 x (26 - 25) = 36 C;
3. sets culture_setpoint_c 20, and expects the pad held at 20 C, the
   setpoint, not 20 + 10 x (20 - 25) = -30 C;
4. sets culture_setpoint_c 30 and heater_pad_max_c 33, and expects 33 C,
   not 80 C;
5. sets culture_setpoint_c 25 and culture_t1_offset_c 1.0 (a liquid of
   24 C), and expects 25 + 10 x 1 = 35 C;
6. sets culture_interval_s 600 and lets that sample pass. Then, with the
   next sample 10 minutes away, lowers heater_pad_max_c to 33 and expects
   33 C at once, not 35; restores 40, sets culture_setpoint_c 24 and expects
   24 + 10 x 0 = 24 C at once, not 35; then restores 25 and 5 s;
7. sets culture_kp 0, culture_t1_offset_c 0, culture_setpoint_c 24 (an
   error of -1) and culture_ki_per_h 72, and expects 24 C; after 20 s sets
   culture_setpoint_c 26 (an error of 1), and expects the pad at 26.1 C
   within 8 s, one sample, then about 0.1 C more per 5 s sample. Reaching
   26.1 that soon shows the integral was held at 0: driven to -0.4, it would
   sit at the 26 C floor for about four samples. The rate shows one update
   per sample at ki x error x interval / 3600;
8. sets culture_ki_per_h 100 and culture_setpoint_c 35, waits with the pad at heater_pad_max_c 40, then
   sets culture_setpoint_c 25 (an error of 0), and expects 25 + 5 = 30 C: the
   integral stopped at heater_pad_max_c - 35 = 5 while the pad was held at
   40, rather than growing about 1.4 C each 5 s;
9. sets heater_pad_setpoint_c 31 and turns the loop off, and expects the
   pad at 31 C.

Not covered: a t1_c that does not read OK (the mock's always does), and the
integral holding while the heater is off.
Needs an anolis-runtime built with automation, and PyYAML.

Usage:
  check_culture_loop.py --runtime PATH --bread PATH --ezo PATH [--port N]

Exit status: 0 if every check passes, 1 if one fails, 2 on a setup error.
"""

from __future__ import annotations

import argparse
import pathlib
import re
import subprocess
import sys
import tempfile
import time

from check_heater import Api, eventually, heater, write_configs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runtime", required=True, help="anolis-runtime binary, built with automation")
    parser.add_argument("--bread", required=True, help="anolis-provider-bread binary")
    parser.add_argument("--ezo", required=True, help="anolis-provider-ezo binary")
    parser.add_argument("--port", type=int, default=18493)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="bioreactor-culture-check-") as tmp:
        workdir = pathlib.Path(tmp)
        config = write_configs(workdir, args.bread, args.ezo, args.port)
        log_path = workdir / "runtime.log"
        log_fh = log_path.open("w")
        proc = subprocess.Popen([args.runtime, "--config", str(config)], stdout=log_fh, stderr=subprocess.STDOUT)
        api = Api(args.port)
        try:
            if not eventually("the runtime answers", lambda: api.get("/v0/runtime/status")["status"]["code"] == "OK", 30):
                return 2
            if not eventually("rlht0 reads t1_c 25.0", lambda: api.rlht().get("t1_c") == 25.0, 15):
                return 2
            for name, value in [
                ("command_keepalive_s", 2),
                ("culture_interval_s", 5),
                ("impeller_enable", True),
                ("heater_pad_setpoint_c", 29.0),
                ("heater_enable", True),
            ]:
                api.set_param(name, value)
            api.mode("MANUAL")
            api.mode("AUTO")

            on = lambda c: heater(api, "closed_loop", c)  # noqa: E731
            ok = eventually("loop off: the pad is held at heater_pad_setpoint_c (29 C)", on(29.0), 15)

            for name, value in [
                ("culture_t1_offset_c", 0.0),
                ("culture_setpoint_c", 26.0),
                ("culture_kp", 10.0),
                ("culture_ki_per_h", 0.0),
                ("heater_pad_max_c", 40.0),
                ("heater_culture_loop", True),
            ]:
                api.set_param(name, value)
            ok &= eventually("loop on: 26 + 10 x (26 - 25) = 36 C", on(36.0), 15)

            api.set_param("culture_setpoint_c", 20.0)
            ok &= eventually("a liquid above the setpoint holds the pad at the setpoint (20 C)", on(20.0), 15)

            api.set_param("heater_pad_max_c", 33.0)
            api.set_param("culture_setpoint_c", 30.0)
            ok &= eventually("the pad is capped at heater_pad_max_c (33 C, not 80)", on(33.0), 15)

            api.set_param("heater_pad_max_c", 40.0)
            api.set_param("culture_setpoint_c", 25.0)
            api.set_param("culture_t1_offset_c", 1.0)
            ok &= eventually("culture_t1_offset_c 1.0: a liquid of 24 C gives 35 C", on(35.0), 15)

            api.set_param("culture_interval_s", 600)
            time.sleep(3)  # the interval change starts a sample; the next is 600 s on
            api.set_param("heater_pad_max_c", 33.0)
            ok &= eventually("a lowered heater_pad_max_c applies at once (33 C, not 35 until the next sample)", on(33.0), 5)
            api.set_param("heater_pad_max_c", 40.0)
            ok &= eventually("the cap raised again: 35 C", on(35.0), 5)
            api.set_param("culture_setpoint_c", 24.0)
            ok &= eventually("a changed culture_setpoint_c applies at once (24 C, not 35 until the next sample)", on(24.0), 5)
            api.set_param("culture_setpoint_c", 25.0)
            api.set_param("culture_interval_s", 5)
            ok &= eventually("cap and interval restored: 35 C", on(35.0), 15)

            for name, value in [
                ("culture_kp", 0.0),
                ("culture_t1_offset_c", 0.0),
                ("culture_setpoint_c", 24.0),
                ("culture_ki_per_h", 72.0),
            ]:
                api.set_param(name, value)
            ok &= eventually("an error of -1 with kp 0 holds the pad at the setpoint (24 C)", on(24.0), 15)
            time.sleep(20)  # four samples at an error of -1: the integral stays at 0
            api.set_param("culture_setpoint_c", 26.0)
            held = eventually("the integral was held at 0: 26.1 C within one sample of an error of 1", on(26.1), 8)
            ok &= held
            first = float(api.rlht().get("setpoint1_c"))
            time.sleep(15)
            later = float(api.rlht().get("setpoint1_c"))
            rate = held and 0.15 <= later - first <= 0.45
            print(f"{'PASS' if rate else 'FAIL'} the integral rises about 0.1 C per 5 s sample (+{later - first:.2f} C in 15 s)")
            ok &= rate

            api.set_param("culture_setpoint_c", 35.0)
            api.set_param("culture_ki_per_h", 100.0)
            ok &= eventually("the integral drives the pad to heater_pad_max_c (40 C)", on(40.0), 30)
            time.sleep(20)  # four more samples held at the cap
            api.set_param("culture_setpoint_c", 25.0)
            ok &= eventually("the integral stopped at 40 - 35 = 5: 25 + 5 = 30 C", on(30.0), 15)
            api.set_param("culture_ki_per_h", 0.0)

            api.set_param("heater_pad_setpoint_c", 31.0)
            api.set_param("heater_culture_loop", False)
            ok &= eventually("loop off: the pad is back at heater_pad_setpoint_c (31 C)", on(31.0), 15)

            text = log_path.read_text()
            failures = [r for r in re.findall(r"\[CallRouter\] (call .*)", text) if not r.endswith(": OK")]
            for record in failures:
                print(f"INFO not OK: {record}")
            print(f"INFO mode at the end: {api.get('/v0/mode').get('mode')}")
            return 0 if ok else 1
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            log_fh.close()


if __name__ == "__main__":
    sys.exit(main())
