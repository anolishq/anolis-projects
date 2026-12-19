#!/usr/bin/env python3
"""A pump schedule whose pulse is not shorter than its interval must not stop
the bioreactor's motor writes (anolishq/anolis-projects#103).

Runs the bioreactor-dual-dosing automation config and behavior tree on a local
anolis-runtime, against anolis-provider-bread and anolis-provider-ezo in mock
mode, then, on dcmt0 (motor 1 the impeller in closed speed, motor 2 pump1):

1. puts pump1 mid-pulse with the impeller running, and expects motor 1 in
   closed speed at impeller_rpm and motor 2 at PWM 255, and the runtime's log
   to show set_brake(false, false), then set_speed_ff, succeeded before the
   first set_motor_modes; and, after several keepalives, exactly one
   set_brake success on each DCMT (the tree releases the brakes once per
   entry to AUTO, not on every write); the set_speed_ff with the
   impeller_ff_* defaults (static 0, 1494, trim 20; motor 2 zeros); then sets
   impeller_ff_static_pwm 5, impeller_ff_rpm_per_pwm_x1000 1500 and
   impeller_ff_trim_pwm 25, and expects set_speed_ff sent again with them (the mock cannot read the
   feedforward back, so the runtime's call log is read);
2. with pump1's schedule disabled, gives it an invalid schedule, and expects the
   impeller still to turn off and on: a disabled schedule cannot fail the
   tree;
3. sets pump1_interval_s below pump1_pulse_s with the schedule on, and expects
   pump1 commanded to 0 and the impeller still running;
4. turns the impeller off, and expects motor 1 back in open loop at 0, so
   the writes still run.

What a motor was commanded is read back from the mock DCMT (bread 0.16.0),
which reports a closed-loop motor at its setpoint.
Needs an anolis-runtime built with automation (0.18.0, for `sent`), and PyYAML.

Usage:
  check_invalid_pump_schedule.py --runtime PATH --bread PATH --ezo PATH [--port N] [--tree PATH]

Exit status: 0 if every check passes, 1 if one fails, 2 on a setup error.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

import yaml

PROJECT = pathlib.Path(__file__).resolve().parent.parent
AUTOMATION_CONFIG = PROJECT / "config" / "anolis-runtime.bioreactor.automation.yaml"
BREAD_CONFIG = PROJECT / "config" / "provider-bread.bioreactor.yaml"
EZO_CONFIG = PROJECT / "config" / "provider-ezo.bioreactor.yaml"
TREE = PROJECT / "behaviors" / "bioreactor_stir_dual_dosing.xml"


def write_configs(
    workdir: pathlib.Path, bread: str, ezo: str, port: int, tree: pathlib.Path, poll_ms: int | None = None
) -> pathlib.Path:
    bread_doc = yaml.safe_load(BREAD_CONFIG.read_text(encoding="utf-8"))
    bread_doc["hardware"]["bus_path"] = "mock://bioreactor-pump-check"
    bread_doc["hardware"].pop("max_bus_hz", None)
    for device in bread_doc["devices"]:
        device.pop("command_watchdog_ms", None)
    bread_path = workdir / "provider-bread.yaml"
    bread_path.write_text(yaml.safe_dump(bread_doc, sort_keys=False), encoding="utf-8")

    # The tree calls ezo0 (pH and DO compensation), and the runtime refuses a
    # tree that names a provider the config does not declare (anolis#808).
    ezo_doc = yaml.safe_load(EZO_CONFIG.read_text(encoding="utf-8"))
    ezo_doc["hardware"]["bus_path"] = "mock://bioreactor-pump-check-ezo"
    ezo_path = workdir / "provider-ezo.yaml"
    ezo_path.write_text(yaml.safe_dump(ezo_doc, sort_keys=False), encoding="utf-8")

    doc = yaml.safe_load(AUTOMATION_CONFIG.read_text(encoding="utf-8"))
    doc["runtime"]["data_dir"] = str(workdir / "data")
    doc["http"]["port"] = port
    doc["providers"] = [
        {
            "id": "bread0",
            "command": bread,
            "args": ["--config", str(bread_path)],
            "timeout_ms": 5000,
            "hello_timeout_ms": 2000,
            "ready_timeout_ms": 10000,
        },
        {
            "id": "ezo0",
            "command": ezo,
            "args": ["--config", str(ezo_path)],
            "timeout_ms": 5000,
            "hello_timeout_ms": 5000,
            "ready_timeout_ms": 10000,
        },
    ]
    doc["telemetry"] = {"enabled": False}
    if poll_ms is not None:
        doc["polling"]["interval_ms"] = poll_ms
    doc.pop("health", None)
    doc["automation"]["behavior_tree"] = str(tree.resolve())
    runtime_path = workdir / "runtime.yaml"
    runtime_path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return runtime_path


class Api:
    def __init__(self, port: int) -> None:
        self.base = f"http://127.0.0.1:{port}"

    def get(self, path: str) -> dict:
        with urllib.request.urlopen(self.base + path, timeout=5) as resp:
            return json.loads(resp.read())

    def post(self, path: str, body: dict) -> dict:
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read())

    def set_param(self, name: str, value: object) -> None:
        self.post("/v0/parameters", {"name": name, "value": value})

    def signal(self, device: str, signal: str) -> dict | None:
        state = self.get(f"/v0/state/bread0/{device}")
        for value in state.get("values", []):
            if value.get("signal_id") == signal:
                return value["value"]
        return None

    def motor(self, device: str, signal: str) -> int | None:
        value = self.signal(device, signal)
        return None if value is None else int(value["int64"])

    def mode(self, device: str, motor: int) -> str | None:
        value = self.signal(device, f"motor{motor}_mode")
        return None if value is None else value["string"]


def eventually(what: str, check, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        try:
            last = check()
            if last is True:
                print(f"PASS {what}")
                return True
        except (urllib.error.URLError, OSError, KeyError, ValueError) as error:
            last = error
        time.sleep(0.5)
    print(f"FAIL {what} (last: {last})")
    return False


def stays(what: str, check, seconds: float) -> bool:
    """`check` holds on every read for `seconds`."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check() is not True:
            print(f"FAIL {what}")
            return False
        time.sleep(0.5)
    print(f"PASS {what}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runtime", required=True, help="anolis-runtime binary, built with automation")
    parser.add_argument("--bread", required=True, help="anolis-provider-bread binary")
    parser.add_argument("--ezo", required=True, help="anolis-provider-ezo binary")
    parser.add_argument("--port", type=int, default=18491)
    parser.add_argument("--tree", type=pathlib.Path, default=TREE, help="behavior tree to run (default: this project's)")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="bioreactor-pump-schedule-check-") as tmp:
        workdir = pathlib.Path(tmp)
        config = write_configs(workdir, args.bread, args.ezo, args.port, args.tree)
        log = (workdir / "runtime.log").open("w")
        proc = subprocess.Popen([args.runtime, "--config", str(config)], stdout=log, stderr=subprocess.STDOUT)
        api = Api(args.port)
        try:
            if not eventually("the runtime answers", lambda: api.get("/v0/runtime/status")["status"]["code"] == "OK", 30):
                return 2
            for name, value in [
                ("impeller_enable", True),
                ("impeller_rpm", 100),
                ("pump1_schedule_enable", True),
                ("pump1_startup_delay_s", 0),
                ("pump1_interval_s", 120),
                ("pump1_pulse_s", 60),
                ("command_keepalive_s", 2),
            ]:
                api.set_param(name, value)
            api.post("/v0/mode", {"mode": "MANUAL"})
            api.post("/v0/mode", {"mode": "AUTO"})

            impeller = lambda rpm: lambda: (  # noqa: E731
                api.mode("dcmt0", 1) == "closed_speed" and api.motor("dcmt0", "motor1_value") == rpm
            )
            stopped = lambda: api.mode("dcmt0", 1) == "open_loop" and api.motor("dcmt0", "motor1_value") == 0  # noqa: E731
            ok = eventually("pump1 is mid-pulse (dcmt0 motor 2 at 255)", lambda: api.motor("dcmt0", "motor2_value") == 255, 15)
            ok &= eventually("the impeller runs in closed speed at 100", impeller(100), 15)
            if not ok:
                return 2
            log.flush()
            calls = [
                line.split("Call succeeded: ", 1)[1].split()[0]
                for line in (workdir / "runtime.log").read_text().splitlines()
                if "Call succeeded: bread0/dcmt0/" in line
            ]
            ff_first = (
                "bread0/dcmt0/set_brake" in calls
                and "bread0/dcmt0/set_speed_ff" in calls
                and "bread0/dcmt0/set_motor_modes" in calls
                and calls.index("bread0/dcmt0/set_brake")
                < calls.index("bread0/dcmt0/set_speed_ff")
                < calls.index("bread0/dcmt0/set_motor_modes")
            )
            print(f"{'PASS' if ff_first else 'FAIL'} set_brake, then set_speed_ff, succeeded before set_motor_modes ({calls[:5]})")
            time.sleep(6)  # the first emit and two 2 s keepalives
            text = (workdir / "runtime.log").read_text()
            counts = {
                name: text.count(f"Call succeeded: bread0/{name}")
                for name in ("dcmt0/set_brake", "dcmt1/set_brake", "dcmt0/set_open_loop", "dcmt1/set_open_loop")
            }
            once = (
                counts["dcmt0/set_brake"] == 1
                and counts["dcmt1/set_brake"] == 1
                and counts["dcmt0/set_open_loop"] >= 3
                and counts["dcmt1/set_open_loop"] >= 3
            )
            print(f"{'PASS' if once else 'FAIL'} each DCMT's brakes are released once, not on every write ({counts})")
            ff_first &= once
            ff_first &= eventually(
                "the brakes are released with set_brake(false, false)",
                lambda: re.search(r"\[CallRouter\] call bread0/dcmt0 set_brake\(motor1_brake=false, motor2_brake=false\) .*: OK",
                                  (workdir / "runtime.log").read_text()) is not None,
                5,
            )
            ff_call = r"\[CallRouter\] call bread0/dcmt0 set_speed_ff\(rpm_per_pwm1_x1000={}, rpm_per_pwm2_x1000=0, static1={}, static2=0, trim1={}, trim2=0\) .*: OK"
            sent = lambda pattern: lambda: re.search(pattern, (workdir / "runtime.log").read_text()) is not None  # noqa: E731
            ff_first &= eventually("set_speed_ff carries the defaults (1494, trim 20)", sent(ff_call.format(1494, 0, 20)), 5)
            api.set_param("impeller_ff_static_pwm", 5)
            api.set_param("impeller_ff_rpm_per_pwm_x1000", 1500)
            api.set_param("impeller_ff_trim_pwm", 25)
            ff_first &= eventually("new feedforward parameters are sent (static 5, 1500, trim 25)", sent(ff_call.format(1500, 5, 25)), 10)

            # A disabled schedule's inputs cannot fail the tree.
            api.set_param("pump1_schedule_enable", False)
            api.set_param("pump1_interval_s", 3)  # below pump1_pulse_s = 60, with the schedule off
            api.set_param("impeller_enable", False)
            ok = eventually(
                "with the schedule off and invalid, the impeller can be turned off (motor 1 open loop at 0)",
                stopped,
                10,
            )
            api.set_param("impeller_enable", True)
            ok &= eventually("the impeller runs again", impeller(100), 10)

            # An invalid schedule, switched on, turns the pump off.
            api.set_param("pump1_schedule_enable", True)
            ok &= eventually(
                "with pump1_pulse_s > pump1_interval_s, pump1 is commanded off (dcmt0 motor 2 at 0)",
                lambda: api.motor("dcmt0", "motor2_value") == 0,
                10,
            )
            ok &= eventually("the impeller still runs", impeller(100), 10)
            api.set_param("impeller_enable", False)
            ok &= eventually("the impeller can still be turned off", stopped, 10)
            mode = api.get("/v0/mode").get("mode")
            print(f"INFO mode at the end: {mode}")
            return 0 if ok and ff_first else 1
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            log.close()


if __name__ == "__main__":
    sys.exit(main())
