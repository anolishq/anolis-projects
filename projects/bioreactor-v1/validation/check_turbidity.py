#!/usr/bin/env python3
"""The turbidity sampler on dcmt1 motor 1 runs one burst per interval:
turbidity_kick_pwm for the first second, then turbidity_run_pwm, off at
18.5 s.

Runs the bioreactor-v1 automation config and behavior tree on a local
anolis-runtime, against anolis-provider-bread and anolis-provider-ezo in mock
mode, as check_invalid_dose_schedule.py does, with the runtime polling every
200 ms so the burst's steps can be timed, then:

1. with the impeller running, sets turbidity_kick_pwm 200 and
   turbidity_run_pwm 150 (not their defaults, so the burst shows they are
   used), enables the turbidity sampler at a 60 s interval and records
   dcmt1 motor 1 through the first burst;
2. expects 200 first, then 150, then 0, with 150 reached within 2 s of the
   start and 0 between 17.5 s and 20 s after it (the 2 Hz tick and the poll
   each add up to a step's worth of delay);
3. expects no second burst before the interval, and the sample pump
   (motor 2) at 0 throughout;
4. disables it mid-burst and expects motor 1 at 0.
5. back in MANUAL, with the sampler enabled, a new compensation temperature
   and a new impeller speed, enters AUTO and expects both set_compensation
   calls to succeed before the impeller's set_setpoint and the burst's kick:
   they can take seconds, and must come before every motor write.

Needs an anolis-runtime built with automation (0.18.0), and PyYAML.

Usage:
  check_turbidity.py --runtime PATH --bread PATH --ezo PATH [--port N] [--tree PATH]

Exit status: 0 if every check passes, 1 if one fails, 2 on a setup error.
"""

from __future__ import annotations

import argparse
import pathlib
import subprocess
import sys
import tempfile
import time

from check_invalid_dose_schedule import TREE, Api, eventually, stays, write_configs
from check_heater import Log, logged


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runtime", required=True, help="anolis-runtime binary, built with automation")
    parser.add_argument("--bread", required=True, help="anolis-provider-bread binary")
    parser.add_argument("--ezo", required=True, help="anolis-provider-ezo binary")
    parser.add_argument("--port", type=int, default=18492)
    parser.add_argument("--tree", type=pathlib.Path, default=TREE, help="behavior tree to run (default: this project's)")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="bioreactor-turbidity-check-") as tmp:
        workdir = pathlib.Path(tmp)
        config = write_configs(workdir, args.bread, args.ezo, args.port, args.tree, poll_ms=200)
        log_path = workdir / "runtime.log"
        log = log_path.open("w")
        proc = subprocess.Popen([args.runtime, "--config", str(config)], stdout=log, stderr=subprocess.STDOUT)
        api = Api(args.port)
        motor1 = lambda: api.motor("dcmt1", "motor1_value")  # noqa: E731
        motor2 = lambda: api.motor("dcmt1", "motor2_value")  # noqa: E731
        try:
            if not eventually("the runtime answers", lambda: api.get("/v0/runtime/status")["status"]["code"] == "OK", 30):
                return 2
            for name, value in [
                ("impeller_enable", True),
                ("impeller_rpm", 60),
                ("turbidity_enable", False),
                ("turbidity_interval_s", 60),
                ("turbidity_kick_pwm", 200),
                ("turbidity_run_pwm", 150),
                ("command_keepalive_s", 2),
                ("command_min_spacing_ms", 200),
            ]:
                api.set_param(name, value)
            api.post("/v0/mode", {"mode": "MANUAL"})
            api.post("/v0/mode", {"mode": "AUTO"})
            if not eventually("the impeller runs (dcmt0 motor 1 at 60)", lambda: api.motor("dcmt0", "motor1_value") == 60, 15):
                return 2
            ok = stays("disabled: the turbidity motor stays off", lambda: motor1() == 0, 3)

            api.set_param("turbidity_enable", True)
            t0 = time.monotonic()
            samples: list[tuple[float, int, int]] = []
            while time.monotonic() - t0 < 30:
                samples.append((time.monotonic() - t0, motor1(), motor2()))
                time.sleep(0.1)

            steps: list[tuple[float, int]] = []
            for t, pwm, _ in samples:
                if not steps or steps[-1][1] != pwm:
                    steps.append((t, pwm))
            print("INFO steps: " + ", ".join(f"{t:.1f}s={pwm}" for t, pwm in steps))
            values = [pwm for _, pwm in steps]
            if values[:1] == [0]:
                values, steps = values[1:], steps[1:]
            shape = values == [200, 150, 0]
            print(f"{'PASS' if shape else 'FAIL'} one burst: kick 200, then run 150, then 0 ({values})")
            ok &= shape
            if shape:
                start, half, end = steps[0][0], steps[1][0], steps[2][0]
                timed = half - start <= 2.0 and 17.5 <= end - start <= 20.0
                print(
                    f"{'PASS' if timed else 'FAIL'} 150 after {half - start:.1f} s (<= 2), "
                    f"0 after {end - start:.1f} s (17.5-20)"
                )
                ok &= timed
            pump_off = all(m2 == 0 for _, _, m2 in samples)
            print(f"{'PASS' if pump_off else 'FAIL'} the sample pump (motor 2) stays at 0")
            ok &= pump_off

            ok &= stays("no second burst before the interval", lambda: motor1() == 0, 5)
            ok &= eventually("the next burst starts at the interval", lambda: motor1() == 200 or motor1() == 150, 35)
            api.set_param("turbidity_enable", False)
            ok &= eventually("disabled mid-burst: the turbidity motor stops", lambda: motor1() == 0, 5)

            # On AUTO entry the pH and DO compensation calls go out before the
            # impeller's and the turbidity sampler's writes: on the rig they
            # take seconds, and after the kick they held it at 255 for 6.5 s.
            # This checks the order of the calls; it does not see where the
            # dose window ticks. A new temperature and impeller speed make
            # the router log those calls again; the log is read up to here
            # first, so a tick still running as MANUAL lands can't hide them.
            api.post("/v0/mode", {"mode": "MANUAL"})
            calls = Log(log_path)
            calls.calls()
            api.set_param("compensation_temp_c", 30.0)
            api.set_param("impeller_rpm", 90)
            api.set_param("turbidity_enable", True)
            api.post("/v0/mode", {"mode": "AUTO"})
            ok &= eventually(
                "on AUTO entry: compensation, then the impeller, then the kick",
                logged(
                    calls,
                    [],
                    [
                        r"ezo0/ph0 set_compensation\(temperature_c=30(\.0+)?\) .*: OK",
                        r"ezo0/do0 set_compensation\(temperature_c=30(\.0+)?\) .*: OK",
                        r"bread0/dcmt0 set_setpoint\(.*motor1_target=90\b.*: OK",
                        r"bread0/dcmt1 set_open_loop\(.*motor1_pwm=200\b.*: OK",
                    ],
                ),
                10,
            )
            return 0 if ok else 1
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            log.close()


if __name__ == "__main__":
    sys.exit(main())
