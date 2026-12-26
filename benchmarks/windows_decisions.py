"""A matched, opt-in Windows decision experiment. Only controls a child test window."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "test")]
from desktop_panel import BUTTONS, TITLE, TRIALS
from skydive_pipeline import __version__
from skydive_pipeline.self_benchmark import _request, _wire

GOAL = ("Run the authorized input test. For each new cue click its uniquely named button once "
        "on the neutral input panel. Do not click a missing or ambiguous target.")
ORDER = ("direct", "assisted", "assisted", "direct")
STATES = {"ACT", "DONE", "REPLAN", "WAIT", "SAFETY_BLOCK"}
MISSING = ("Copper", "Plum", "Silver", "Amber", "Blue", "Green", "Violet")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


class Client:
    """One local MCP connection, never a proxy to an arbitrary agent."""
    def __init__(self, process):
        self.process, self.serial = process, 0
        data = self.send("initialize", {"clientInfo": {"name": "skyuse-decisions-lab", "version": "1"},
                                        "protocolVersion": "2025-11-25", "capabilities": {}})
        require(data["serverInfo"]["version"] == __version__, "Unexpected SkyUse version.")
        process.stdin.write(_wire("notifications/initialized"))
        process.stdin.flush()

    def send(self, method, params):
        self.serial += 1
        return _request(self.process, _wire(method, self.serial, params), self.serial)[0]

    def call(self, tool, **args):
        start = time.perf_counter_ns()
        response = self.send("tools/call", {"name": "skyuse_" + tool, "arguments": args})
        require(len(response["content"]) == 1 and response["content"][0]["type"] == "text", "Unexpected reply type.")
        result = json.loads(response["content"][0]["text"])
        elapsed = round((time.perf_counter_ns() - start) / 1e6, 3)
        require(not response.get("isError") and "error" not in result, "SkyUse stopped at " + tool + ". Check the desktop and model status.")
        return result, elapsed


def binding(client):
    info, _ = client.call("status")
    ep = info["models"]["decision"]
    require(not info.get("controller_active") and not info.get("readers_active")
            and info.get("desktop") == "interactive", "A free, unlocked desktop is required.")
    require(ep.get("ready") is True and ep.get("remote") is False and ep.get("state") == "ready"
            and {"text", "choice"} <= set(ep["capabilities"]), "Select one ready local text decision model first.")
    return ep["model"], ep["protocol"]


def run_trial(client, panel, log, model):
    for _ in range(24):
        require(panel.poll() is None, "Test panel closed.")
        matches = [w for w in client.call("windows", query=TITLE, titles=True)[0]["windows"]
                   if w.get("title") == TITLE and w["app"].lower() in ("python.exe", "pythonw.exe")
                   and w["window"].endswith("." + str(panel.pid))]
        if len(matches) == 1 and log.is_file():
            break
        time.sleep(.10)
    else:
        raise RuntimeError("The test window could not be identified.")
    window = matches[0]["window"]
    start, start_ms = client.call("start", window=window, access="control", activate=True,
                                  goal=GOAL, idle_seconds=60)
    token = start["session"]
    expected, samples, controls = [], [], []

    def receipts():
        return [json.loads(v)["event"] for v in log.read_text(encoding="utf-8").splitlines()]

    def unchanged(stream):
        require(panel.poll() is None and stream["window"] == window and stream["foreground"]
                and stream["generation"] == start["stream"]["generation"] and stream["bounds"] == start["stream"]["bounds"],
                "The panel lost focus or changed.")

    def inspect():
        response, elapsed = client.call("inspect", session=token, ocr=False)
        unchanged(response["stream"])
        names = [entry["label"] for entry in response["targets"]]
        require(all(names.count(n) == 1 for n in BUTTONS)
                and not set(MISSING).intersection(names), "Unconfirmed controls.")
        return response["stream"]["frames"], elapsed

    def assess(cue, frame):
        fact = ("A new test cue requests the button '" + cue + "'. The foreground test panel is ready. "
                "Its complete list of buttons is " + ", ".join(BUTTONS) + ". Each is visible exactly once.")
        response, elapsed = client.call("observe", session=token, after_frame=frame, timeout_ms=1700,
                                         facts=fact, assess=f"Click the button '{cue}' once for this cue.")
        unchanged(response["stream"])
        advice = response["assessment"]
        require(not response.get("timed_out") and "preview" not in response
                and response["stream"]["frames"] > frame and advice["model"] == model
                and advice["advisory"] is True and advice["model_input"] == "text"
                and advice["state"] in STATES and set(advice["scores"]) == STATES,
                "Invalid local text assessment.")
        return dict(state=advice["state"], decision_ms=advice["elapsed_ms"], observe_ms=elapsed)

    try:
        frame, initial = inspect()
        for block, mode in enumerate(ORDER, 1):
            order = 1 if block <= 2 else 2
            for pos, cue in enumerate(TRIALS[order - 1][:-1], 1):
                require(receipts() == expected and cue in BUTTONS and panel.poll() is None, "Unexpected panel activity.")
                record = dict(block=block, mode=mode, order=order, position=pos, cue=cue)
                if mode == "assisted":
                    record.update(assess(cue, frame))
                    if record["state"] != "ACT":
                        # Advice can veto an action, never authorize one or choose a new target.
                        frame, _ = inspect()
                        samples.append(dict(record, accepted=False))
                        continue
                require(panel.poll() is None and receipts() == expected, "Unexpected change before input.")
                result, action = client.call("run", session=token, apply=True,
                                             plan=[dict(action="click", via="uia", target=cue)])
                frame, state = inspect()
                expected.append(cue)
                require(len(result.get("steps", [])) == 1 and result["steps"][0]["applied"]
                        and receipts() == expected, "No matching application receipt.")
                samples.append(dict(record, action_ms=action, state_ms=state, accepted=True))
                time.sleep(.23)
        for cue in MISSING:
            controls.append(dict(cue=cue, **assess(cue, frame)))
            frame, _ = inspect()
            require(receipts() == expected, "Unexpected activity during a read-only control.")
        return dict(start_session_ms=start_ms, first_inspect_ms=initial, rows=samples,
                    negative_controls=controls, receipts=[json.loads(line) for line in log.read_text("utf8").splitlines()])
    finally:
        client.call("stop", session=token)


def measure():
    with tempfile.TemporaryDirectory(prefix="skyuse-decisions-") as directory:
        base = Path(directory)
        log, stop = base / "events.jsonl", base / "stop"
        command = [sys.executable, "-I", "-B", "-X", "utf8"]
        with subprocess.Popen([*command, ROOT / "scripts/skytools.py"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              creationflags=subprocess.CREATE_NO_WINDOW) as server:
            timer = threading.Timer(150, server.terminate)
            timer.start()
            try:
                client = Client(server)
                model, protocol = binding(client)
                # The Windows venv launcher is a redirector with a different PID. The fixture
                # only needs Python's standard library. Match the actual child, never a title alone.
                base_python = getattr(sys, "_base_executable", sys.executable)
                panel = subprocess.Popen([base_python, *command[1:], ROOT / "test/desktop_panel.py", "--events", log, "--stop", stop],
                                         stdout=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
                try:
                    results = run_trial(client, panel, log, model)
                finally:
                    stop.touch()
                    try:
                        panel.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        panel.terminate()
                        panel.wait(timeout=5)
                require(binding(client) == (model, protocol), "The selected model or desktop changed.")
            finally:
                server.stdin.close()
                timer.cancel()
    return dict(method="skyuse-local-advice-v1", skyuse_version=__version__, system=platform.system(),
                machine=platform.machine(), python=platform.python_version(), model=model, protocol=protocol,
                model_input="text", source_sha256=hashlib.sha256(Path(__file__).read_text("utf8").encode()).hexdigest(),
                **results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--apply", action="store_true", help="Allow up to 28 clicks on a new neutral test window.")
    args = parser.parse_args()
    if sys.platform != "win32" or not args.apply or args.out.exists():
        parser.error("Use Windows, --apply and a fresh output file.")
    report = measure()
    with args.out.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write("\n")
    print("Confirmed", len(report["receipts"]), "inputs. Negative controls never trigger input.")
