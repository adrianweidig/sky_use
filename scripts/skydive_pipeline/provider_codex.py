"""Windows bridge to the user's signed native Codex CLI. No credential file access."""
import asyncio
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from .studio_bound_planner import local_environment


def _executable():
    root = Path(os.environ["APPDATA"]) / "npm/node_modules/@openai/codex"
    for arch in ("arm64", "x64"):
        triple = "aarch64" if arch == "arm64" else "x86_64"
        package = root / "node_modules/@openai" / ("codex-win32-" + arch) / "vendor"
        for directory in ("bin", "codex"):
            exe = package / (triple + "-pc-windows-msvc") / directory / "codex.exe"
            if exe.is_file():
                return exe.resolve(strict=True)
    raise ValueError("codex_not_installed")


def _signed(path, env):
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    code = ("$s=Get-AuthenticodeSignature -LiteralPath $env:SKYUSE_CODEX_EXE; "
            "if($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch "
            "'^CN=\"?OpenAI (OpCo|Global), (LLC|L\\.L\\.C\\.)\"?,'){exit 1}")
    status = subprocess.run([str(shell), "-NonInteractive", "-NoProfile", "-Command", code],
                            env=dict(env, SKYUSE_CODEX_EXE=str(path)), stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
    if status.returncode != 0:
        raise ValueError("codex_signature")


def _windows_args(cwd):
    from freefall.providers import chatgpt as cli
    exe = _executable()
    env = local_environment()
    before = exe.stat()
    _signed(exe, env)

    def run(argv, timeout=15):
        return subprocess.run(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, encoding="utf8", errors="strict", timeout=timeout,
                              creationflags=subprocess.CREATE_NO_WINDOW)

    argv = cli.launch_argv(str(exe), run=run)
    after = exe.stat()
    if not os.path.samestat(before, after) or before.st_mtime_ns != after.st_mtime_ns:
        raise ValueError("codex_changed")
    return argv, env


def adapter(model, *, advice=False):
    from freefall.providers import chatgpt as cli
    if sys.platform != "win32":
        raise ValueError("codex_windows_required")

    class Pipe(cli.ProcessTransport):
        async def start(self):
            self.proc = await asyncio.create_subprocess_exec(
                *self.argv, cwd=self.cwd, env=self.env, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                limit=32 * 1024 * 1024, creationflags=subprocess.CREATE_NO_WINDOW)

    class Native(cli.ChatGPTProvider):
        def __init__(self):
            super().__init__(model=model, effort="low", argv=[])
            self.temp = None
            self.peer = None

        async def _client(self):
            if self.peer and not self.peer.closed:
                return self.peer
            await self.close()
            self.temp = tempfile.TemporaryDirectory(prefix="skyuse-codex-")
            try:
                argv, env = await asyncio.to_thread(_windows_args, self.temp.name)
                channel = Pipe(argv, self.temp.name, env)
                await channel.start()
                self.peer = cli.CodexClient(channel)
                await self.peer.start()
                await cli.verify_no_mcp(self.peer, cli.disabled_mcp_servers(argv))
                if not self.peer.account:
                    raise ValueError("codex_sign_in")
                return self.peer
            except BaseException:
                await self.close()
                raise

        def _thread_params(self, instructions):
            if advice:
                instructions = instructions.removeprefix(cli.TOOL_PREAMBLE)
            params = super()._thread_params(instructions)
            params["cwd"] = self.temp.name
            if advice:
                params["dynamicTools"] = []
            return params

        async def close(self):
            if self.peer:
                await self.peer.close()
                self.peer = None
            if self.temp:
                self.temp.cleanup()
                self.temp = None

        async def stream(self, *args, **kwargs):
            try:
                async for part in super().stream(*args, **kwargs):
                    yield part
            finally:
                await self.close()

    return Native()
