#!/usr/bin/env python3
"""The two peristaltic pumps, pump1 on dcmt0 motor 2 and pump2 on dcmt1
motor 2, run the same logic: Run now, an optional schedule, and a direction
held for each pulse.

Runs the bioreactor-dual-dosing automation config and behavior tree on a local
anolis-runtime, against anolis-provider-bread and anolis-provider-ezo in mock
mode, as check_invalid_pump_schedule.py does, then, with the impeller running
and the turbidity sampler off, for each pump in turn:

1. expects it off with no request and its schedule off (the default);
2. increases pumpN_run_requests, as the Run now button does, and expects one
   pulse at PWM 255 lasting pumpN_run_now_s (3 s, read as 2-4.5 s), and no
   second pulse;
3. presses three times at once and expects one such pulse (max_queued 1),
   not two back to back;
4. sets pumpN_reverse and presses, clears it on the pulse's first read, and
   expects the whole pulse at -255; then presses and expects 255;
5. switches its schedule on (first pulse after 1 s, every 10 s, 4 s each),
   sets pumpN_reverse on the first pulse's first read and expects that pulse
   at 255 to its end and the next at -255; switches the schedule off and
   expects the pump off;
6. at the end, expects the device's other motor unchanged: the impeller in
   closed speed at 60 on dcmt0, the turbidity motor at 0 on dcmt1.

The runtime polls every 200 ms here, so a pulse's length can be read.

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

    def pulse(start_within: float, during=None) -> tuple[list[int | None], float | None]:
        """The values of the next pulse, from its first nonzero read to the
        next 0, and its length; `during` runs once, on the pulse's first read."""
        deadline = time.monotonic() + start_within
        while pwm() == 0:
            if time.monotonic() > deadline:
                return [], None
            time.sleep(0.1)
        t0 = time.monotonic()
        values = [pwm()]
        if during is not None:
            during()
        while values[-1] != 0 and time.monotonic() - t0 < 20:
            time.sleep(0.1)
            values.append(pwm())
        return sorted(set(values), key=str), time.monotonic() - t0

    def expect(what: str, got, length, want: set, low: float, high: float) -> bool:
        good = length is not None and set(got) == want and low <= length <= high
        shown = "no pulse" if length is None else f"{got}, {length:.1f} s"
        print(f"{'PASS' if good else 'FAIL'} {p}: {what} ({shown}; want {sorted(want)}, {low}-{high} s)")
        return good

    print(f"INFO {p} ({device} motor 2)")
    ok = stays(f"{p}: no request, schedule off: off", lambda: pwm() == 0, 3)

    # pumpN_run_now_s is 3: a pulse reads 2-4.5 s, given the 2 Hz tick and the
    # 200 ms poll; two back-to-back pulses read 6 s.
    press()
    ok &= expect("Run now: one forward pulse of pumpN_run_now_s", *pulse(5), {255, 0}, 2.0, 4.5)
    ok &= stays(f"{p}: no second pulse without a second press", lambda: pwm() == 0, 4)

    press(3)
    ok &= expect("three presses at once: one pulse (max_queued 1)", *pulse(5), {255, 0}, 2.0, 4.5)
    ok &= stays(f"{p}: and no second one", lambda: pwm() == 0, 5)

    api.set_param(f"{p}_reverse", True)
    press()
    ok &= expect(
        f"Run now with {p}_reverse, cleared mid-pulse: the pulse runs backwards to its end",
        *pulse(5, lambda: api.set_param(f"{p}_reverse", False)),
        {-255, 0},
        2.0,
        4.5,
    )
    press()
    ok &= expect("the next Run now runs forward", *pulse(5), {255, 0}, 2.0, 4.5)

    # A scheduled pulse holds its direction too: reverse set mid-pulse leaves
    # it forward, and the next scheduled pulse runs backwards.
    for name, value in [
        (f"{p}_startup_delay_s", 1),
        (f"{p}_interval_s", 10),
        (f"{p}_pulse_s", 4),
        (f"{p}_schedule_enable", True),
    ]:
        api.set_param(name, value)
    ok &= expect(
        f"a scheduled pulse with {p}_reverse set mid-pulse runs forward to its end",
        *pulse(5, lambda: api.set_param(f"{p}_reverse", True)),
        {255, 0},
        3.0,
        5.5,
    )
    ok &= expect("the next scheduled pulse runs backwards", *pulse(10), {-255, 0}, 3.0, 5.5)
    api.set_param(f"{p}_schedule_enable", False)
    api.set_param(f"{p}_reverse", False)
    ok &= stays(f"{p}: schedule off: off", lambda: pwm() == 0, 12)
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
        config = write_configs(workdir, args.bread, args.ezo, args.port, args.tree, poll_ms=200)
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
