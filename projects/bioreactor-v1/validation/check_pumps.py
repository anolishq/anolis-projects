#!/usr/bin/env python3
"""The two peristaltic pumps, pump1 on dcmt0 motor 2 and pump2 on dcmt1
motor 2, run the same logic: Run now, an optional schedule, and a direction
held for each pulse.

Runs the bioreactor-v1 automation config and behavior tree on a local
anolis-runtime, against anolis-provider-bread and anolis-provider-ezo in mock
mode, as check_invalid_pump_schedule.py does, then, with the impeller running
and the turbidity sampler off, for each pump in turn:

1. expects it off with no request and its schedule off (the default);
2. increases pumpN_run_requests, as the Run now button does, and expects the
   motor at PWM 255, then 0 after pumpN_run_now_s, and no second pulse;
3. presses three times at once and expects one pulse (max_queued 1);
4. sets pumpN_reverse and presses, and expects PWM -255; clears it during
   that pulse and expects the pulse to finish at -255; then presses and
   expects 255;
5. switches its schedule on (first pulse after 1 s, every 8 s, 2 s each) and
   expects a pulse at 255, a pause, and another; sets pumpN_reverse between
   pulses and expects the next scheduled pulse at -255; switches the
   schedule off and expects the pump off;
6. throughout, expects the device's other motor unchanged: the impeller in
   closed speed at 60 on dcmt0, the turbidity motor at 0 on dcmt1.

Needs an anolis-runtime built with automation (0.18.0), and PyYAML.

Usage:
  check_pumps.py --runtime PATH --bread PATH --ezo PATH [--port N] [--tree PATH]

Exit status: 0 if every check passes, 1 if one fails, 2 on a setup error.
"""

from __future__ import annotations

import argparse
import pathlib
import subprocess
import sys
import tempfile
import time
import urllib.error

from check_invalid_pump_schedule import TREE, Api, eventually, stays, write_configs


def check_pump(api: Api, n: int, device: str, other, other_name: str) -> bool:
    pwm = lambda: api.motor(device, "motor2_value")  # noqa: E731
    p = f"pump{n}"
    requests = 0

    def press(times: int = 1) -> None:
        nonlocal requests
        for _ in range(times):
            requests += 1
            api.set_param(f"{p}_run_requests", requests)

    print(f"INFO {p} ({device} motor 2)")
    ok = stays(f"{p}: no request, schedule off: off", lambda: pwm() == 0, 3)

    press()
    ok &= eventually(f"{p}: Run now runs it forward (255)", lambda: pwm() == 255, 5)
    ok &= eventually(f"{p}: and stops after {p}_run_now_s", lambda: pwm() == 0, 8)
    ok &= stays(f"{p}: no second pulse without a second press", lambda: pwm() == 0, 4)

    press(3)
    ok &= eventually(f"{p}: three presses at once: it runs", lambda: pwm() == 255, 5)
    ok &= eventually(f"{p}: and stops", lambda: pwm() == 0, 8)
    ok &= stays(f"{p}: three presses at once run one pulse (max_queued 1)", lambda: pwm() == 0, 5)

    api.set_param(f"{p}_reverse", True)
    press()
    ok &= eventually(f"{p}: with {p}_reverse, Run now runs it backwards (-255)", lambda: pwm() == -255, 5)
    api.set_param(f"{p}_reverse", False)
    seen: set[int | None] = set()
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        value = pwm()
        seen.add(value)
        if value == 0:
            break
        time.sleep(0.2)
    held = seen <= {-255, 0} and 0 in seen
    print(f"{'PASS' if held else 'FAIL'} {p}: cleared mid-pulse, the pulse finishes backwards (seen {sorted(seen, key=str)})")
    ok &= held
    press()
    ok &= eventually(f"{p}: the next pulse runs forward again (255)", lambda: pwm() == 255, 5)
    ok &= eventually(f"{p}: and stops", lambda: pwm() == 0, 8)

    for name, value in [
        (f"{p}_startup_delay_s", 1),
        (f"{p}_interval_s", 8),
        (f"{p}_pulse_s", 2),
        (f"{p}_schedule_enable", True),
    ]:
        api.set_param(name, value)
    ok &= eventually(f"{p}: the schedule's first pulse (255)", lambda: pwm() == 255, 5)
    ok &= eventually(f"{p}: ends", lambda: pwm() == 0, 5)
    api.set_param(f"{p}_reverse", True)
    ok &= eventually(f"{p}: with {p}_reverse set between pulses, the next scheduled pulse runs backwards (-255)", lambda: pwm() == -255, 10)
    ok &= eventually(f"{p}: ends", lambda: pwm() == 0, 5)
    api.set_param(f"{p}_schedule_enable", False)
    api.set_param(f"{p}_reverse", False)
    ok &= stays(f"{p}: schedule off: off", lambda: pwm() == 0, 10)
    ok &= eventually(f"{p}: {other_name} unchanged", other, 5)
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runtime", required=True, help="anolis-runtime binary, built with automation")
    parser.add_argument("--bread", required=True, help="anolis-provider-bread binary")
    parser.add_argument("--ezo", required=True, help="anolis-provider-ezo binary")
    parser.add_argument("--port", type=int, default=18493)
    parser.add_argument("--tree", type=pathlib.Path, default=TREE, help="behavior tree to run (default: this project's)")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="bioreactor-pumps-check-") as tmp:
        workdir = pathlib.Path(tmp)
        config = write_configs(workdir, args.bread, args.ezo, args.port, args.tree)
        log = (workdir / "runtime.log").open("w")
        proc = subprocess.Popen([args.runtime, "--config", str(config)], stdout=log, stderr=subprocess.STDOUT)
        api = Api(args.port)
        impeller = lambda: api.mode("dcmt0", 1) == "closed_speed" and api.motor("dcmt0", "motor1_value") == 60  # noqa: E731
        turbidity = lambda: api.motor("dcmt1", "motor1_value") == 0  # noqa: E731

        try:
            if not eventually("the runtime answers", lambda: api.get("/v0/runtime/status")["status"]["code"] == "OK", 30):
                print((workdir / "runtime.log").read_text()[-2000:])
                return 2
            try:
                for name, value in [
                    ("impeller_enable", True),
                    ("impeller_rpm", 60),
                    ("turbidity_enable", False),
                    ("pump1_run_now_s", 3),
                    ("pump2_run_now_s", 3),
                    ("command_keepalive_s", 2),
                ]:
                    api.set_param(name, value)
            except urllib.error.HTTPError as error:
                print(f"FAIL the pumps' parameters are declared ({error})")
                return 1
            api.post("/v0/mode", {"mode": "MANUAL"})
            api.post("/v0/mode", {"mode": "AUTO"})
            if not eventually("the impeller runs in closed speed at 60", impeller, 15):
                print((workdir / "runtime.log").read_text()[-2000:])
                return 2

            ok = check_pump(api, 1, "dcmt0", impeller, "the impeller (closed speed at 60)")
            ok &= check_pump(api, 2, "dcmt1", turbidity, "the turbidity motor (0)")

            mode = api.get("/v0/mode").get("mode")
            print(f"INFO mode at the end: {mode}")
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
