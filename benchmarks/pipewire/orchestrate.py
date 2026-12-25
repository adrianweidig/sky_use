"""Create two artificial video sources and stop only the selected publisher."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import time


def stop(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(2)
        except sp.TimeoutExpired:
            child.kill()
            child.wait(1)


def sources():
    rows = json.loads(sp.check_output(["pw-dump"], timeout=4))
    return {p["node.name"]: (row["id"], p["object.serial"]) for row in rows
            if row.get("type") == "PipeWire:Interface:Node"
            and (p := row["info"]["props"]).get("media.class") == "Video/Source"}


def wait_for(predicate, child):
    deadline = time.monotonic() + 6
    while not predicate():
        if child.poll() is not None or time.monotonic() >= deadline:
            raise RuntimeError(f"Fixture unavailable: {child.args[0]}")
        time.sleep(.04)


def run(mode, cleanup):
    def launch(*args):
        log = cleanup.enter_context(open(f"/tmp/video-{len(logs)}.log", "w"))
        logs.append(Path(log.name))
        child = sp.Popen(args, stdin=sp.DEVNULL, stdout=log, stderr=sp.STDOUT)
        cleanup.callback(stop, child)
        return child

    daemon = launch("pipewire")
    wait_for(Path("/tmp/skyuse-runtime/pipewire-0").is_socket, daemon)
    manager = launch("wireplumber")
    # Verify the policy manager registered before publishing either source.
    def policy_ready():
        rows = json.loads(sp.check_output(["pw-dump"], timeout=4))
        return any(row.get("type") == "PipeWire:Interface:Client" and
                   "wireplumber" in row["info"]["props"].get("application.name", "").lower()
                   for row in rows)
    wait_for(policy_ready, manager)

    env = dict(os.environ, PYTHONUNBUFFERED="1", SKYUSE_PW_STOP_MODE=mode)
    for key in ("DBUS_SESSION_BUS_ADDRESS", "DBUS_SESSION_BUS_PID"):
        env.pop(key, None)
    publishers = {}
    for color in ("red", "blue"):
        name = "fixture-" + color
        child = launch("gst-launch-1.0", "-q", "videotestsrc", "is-live=true", "pattern=" + color,
                       "!", "video/x-raw,format=BGRA,width=320,height=180,framerate=12/1",
                       "!", "pipewiresink", "mode=provide", "sync=false",
                       f"stream-properties=props,node.name={name},node.description={name},media.class=Video/Source")
        wait_for(lambda: name in sources(), child)
        prefix = f"SKYUSE_PW_{color.upper()}_"
        node, serial = sources()[name]
        env.update({prefix+"ID": str(node), prefix+"SERIAL": str(serial), prefix+"PID": str(child.pid)})
        publishers[color] = child
    if set(sources()) != {"fixture-red", "fixture-blue"}:
        raise RuntimeError("Unexpected video source")

    if mode == "native":
        cmd = ["/testbin/verify-pw", "--ignored", "--exact", "--nocapture", "--test-threads=1",
               "pw::synthetic_raw_video::blue_serial_stops_without_fallback"]
    else:
        cmd = ["python3", "-I", "-B", "/probe/consumer.py"]
    client = sp.Popen(cmd, stdin=sp.DEVNULL, stdout=sp.PIPE, env=env, text=True, bufsize=1)
    cleanup.callback(stop, client)
    ready = False
    for line in client.stdout:
        print(line.rstrip(), flush=True)
        if line.strip() == "READY_BLUE":
            if ready or any(p.poll() is not None for p in publishers.values()):
                raise RuntimeError("Both colors must still be live when the consumer is ready")
            ready = True
            if mode != "closed":
                stop(publishers["blue"])
    if client.wait(5) or not ready:
        raise RuntimeError("Consumer failed to confirm the blue stream")
    if publishers["red"].poll() is not None or "fixture-red" not in sources():
        raise RuntimeError("The unselected red stream did not survive")
    print(f"{mode}: selected stream closed, red still live")


if __name__ == "__main__":
    if (sys.argv[1:] not in (["loss"], ["closed"], ["native"])
            or os.environ.get("SKYUSE_PRIVATE_SOURCE_FIXTURE") != "1"
            or os.environ.get("XDG_RUNTIME_DIR") != "/tmp/skyuse-runtime"
            or os.getuid() == 0 or not Path("/.dockerenv").is_file()
            or set(os.listdir("/sys/class/net")) != {"lo"}):
        raise SystemExit("Use the isolated fixture launcher.")
    logs = []
    try:
        with ExitStack() as cleanup:
            run(sys.argv[1], cleanup)
    except Exception:
        for path in logs:
            print(path.read_text(errors="replace")[-350:], file=sys.stderr)
        raise
