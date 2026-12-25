"""Run Freefall's two-terminal demo against an installed SkyUse launcher.

Use a disposable Linux container with only a loopback interface and an
empty user profile. Install with --with-freefall, then build the native
client before this check. No real display, microphone or model is needed.
"""
from pathlib import Path
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time


def main():
    if not __debug__ or sys.platform != "linux" or len(sys.argv) != 2:
        raise SystemExit("Run in a disposable Linux container with the path to the freefall launcher.")
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise SystemExit("Run this test in an isolated network namespace with loopback only.")
    launcher = Path(sys.argv[1]).resolve(strict=True)
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "CARGO_HOME", "RUSTUP_HOME") if k in os.environ}
    env.update(CARGO_NET_OFFLINE="true", FREEFALL_STT="off", FREEFALL_PROVIDER="fake:demo",
               FREEFALL_DECIDER="local", XDG_SESSION_TYPE="x11")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 8765))

    def client(*args):
        result = subprocess.run([launcher, *args], env=env, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, timeout=40)
        output = result.stdout + result.stderr
        assert result.returncode == 0, output[-1500:]
        if "--text" in args:
            assert "ok=true" in output and "dry" in output.lower(), output[-800:]
        return output

    assert "freefall" in client("--version").lower()
    client("--fake", "--text", "hi")
    print("Private one-shot session returned ok=true in dry-run.", flush=True)
    with tempfile.TemporaryFile() as logs:
        brain = subprocess.Popen([launcher, "brain", "--provider", "fake:demo", "--decider", "local"],
                                 env=env, stdin=subprocess.DEVNULL, stdout=logs, stderr=subprocess.STDOUT,
                                 start_new_session=True)
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                log = os.pread(logs.fileno(), 8192, 0)
                if (b"brain listening on ws://127.0.0.1:8765/v1/session" in log
                        and b"provider=fake:demo" in log):
                    break
                assert brain.poll() is None, log[-1000:]
                time.sleep(.05)
            else:
                raise TimeoutError("The test brain did not become ready.")
            client("client", "--fake", "--mode", "dry-run", "--text", "hi")
            print("Two-terminal brain and client demo returned ok=true in dry-run.", flush=True)
        finally:
            if brain.poll() is None:
                os.killpg(brain.pid, signal.SIGINT)
                try:
                    brain.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(brain.pid, signal.SIGTERM)
                    brain.wait(timeout=5)
        with socket.socket() as probe:
            probe.settimeout(.5)
            assert probe.connect_ex(("127.0.0.1", 8765)) != 0, "Test listener still running."


if __name__ == "__main__":
    main()
