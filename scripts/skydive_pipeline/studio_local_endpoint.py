"""The local-model diagnostic uses only the companion CLI and a per-check empty home."""
from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import json
import os
from pathlib import Path
import re
import tomllib

from .studio_commands import MODEL
from .studio_launcher import _check_path, _exists

SERVERS = {
    "ollama": ("Ollama", 11434),
    "vllm": ("vLLM", 8000),
    "lmstudio": ("LM Studio", 1234),
    "omlx": ("oMLX", 8000),
    "openai-compatible": ("OpenAI-compatible", 8000),
}
_STATES = {"passed", "mismatch", "empty", "timeout", "unreachable", "request failed", "skipped"}
_PRIVATE = re.compile(r"(?i)(?:^|[:/@])(?:sk[-_]|gh[pousr]_|github_pat_|hf_|bearer[:_-]|"
                      r"(?:token|secret|api[-_]?key|users|home|root|documents)(?:[:/_-]|$))")
_ENDPOINT = re.compile(r"(https?)://(localhost|\[::1\]|127(?:\.[0-9]{1,3}){3})"
                       r"(?::([1-9][0-9]{0,4}))?((?:/[a-zA-Z0-9_-]{1,32}){0,4})/?", re.ASCII)


def probe_environment(home: str) -> dict[str, str]:
    """No user config, credentials, proxy settings, API overrides or executable search path."""
    root = Path(home)
    if not root.is_absolute():
        raise ValueError("An isolated home is required.")
    env = {k: os.environ[k] for k in ("SystemRoot", "SystemDrive", "WINDIR") if k in os.environ}
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME",
                "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "TMP", "TEMP", "TMPDIR"):
        env[key] = str(root)
    env.update(LANG="C.UTF-8", LC_ALL="C.UTF-8")
    return env


def default_url(server: str) -> str:
    return f"http://127.0.0.1:{SERVERS[server][1]}/v1"


def endpoint(value: str) -> str:
    """Only numeric loopback reaches the CLI. Localhost is a display alias, never a DNS request."""
    match = _ENDPOINT.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise ValueError("url")
    scheme, host, port, path = match.groups()
    if host == "localhost":
        host = "127.0.0.1"
    if not ipaddress.ip_address(host.strip("[]")).is_loopback or (port and int(port) > 65535):
        raise ValueError("url")
    if port == ("443" if scheme == "https" else "80"):
        port = None
    if path and (not path.endswith("/v1") or _PRIVATE.search(path)):
        raise ValueError("url")
    return f"{scheme}://{host}{':' + port if port else ''}{path or '/v1'}"


def model_id(value: str) -> str:
    if (not isinstance(value, str) or not MODEL.fullmatch(value) or _PRIVATE.search(value)
            or ".." in value or "//" in value or ":/" in value
            or value.lower() == "cloud" or value.lower().endswith((":cloud", "-cloud"))):
        raise ValueError("model")
    return value


@dataclass(frozen=True)
class Target:
    server: str
    url: str
    model: str = ""

    def __post_init__(self):
        if self.server not in SERVERS or self.url != endpoint(self.url):
            raise ValueError("url")
        if self.model != "":
            model_id(self.model)

    @property
    def provider(self):
        return f"{self.server}:{self.model}"

    def command(self, scratch: Path):
        args = ["local-model", "--server", self.server, "--url", self.url, "--json"]
        if not self.model:
            return [*args, "--list"]
        return [*args, "--model", self.model, "--save", str(scratch / "profile.toml")]

    def _checked_toml(self, scratch: Path) -> bytes:
        # Keep the CLI's actual profile format. Disallow extra keys, comments
        # and unexpected payloads before a byte can reach the user's file.
        path = scratch / "profile.toml"
        if not _exists(path) or path.stat().st_size > 4096:
            raise ValueError("profile")
        content = path.read_text("utf-8")
        data = tomllib.loads(content)
        if (data.get("dry_run") is not True or "#" in content or data != {
            "provider": self.provider, "decider": "local", "stt": "whisper-local",
            "dry_run": True, "key_envs": {}, "base_urls": {self.server: self.url},
        }):
            raise ValueError("profile")
        return content.encode("utf-8")

    def read(self, code, output, scratch):
        """Reject replies from an earlier selection, changed endpoint or malformed CLI."""
        if len(output) > 1_048_576:
            raise ValueError("size")
        obj = json.loads(output)
        if (not isinstance(obj, dict) or obj.get("server") != self.server or obj.get("url") != self.url
                or "error" in obj):
            raise ValueError("response")
        if not self.model:
            if code != 0 or not isinstance(obj.get("models"), list):
                raise ValueError("list")
            ids = {}
            for entry in obj["models"]:
                try:
                    ids[model_id(entry)] = None
                except ValueError:
                    continue
                if len(ids) == 500:
                    break
            return list(ids)
        if code not in (0, 1) or obj.get("provider") != self.provider:
            raise ValueError("model")
        values = []
        for field in ("text", "vision"):
            item = obj.get(field)
            if not isinstance(item, dict):
                raise ValueError("result")
            status, ms = item.get("status"), item.get("elapsed_ms")
            if (not isinstance(status, str) or status not in _STATES or type(ms) is not int
                    or not 0 <= ms <= 3_600_000):
                raise ValueError("result")
            values.append((status, ms))
        passed = all(state == "passed" for state, _ in values)
        if obj.get("passed") is not passed or (code == 0) != passed:
            raise ValueError("result")
        return (*values, self._checked_toml(scratch) if passed else None)


def save_new(path: Path, data: bytes):
    """Only an explicit local destination. Never follow links, open a device or replace a file."""
    if (path.suffix.lower() != ".toml" or any(":" in p for p in path.parts[1:])
            or path.name.casefold().split(".")[0] in {"con", "aux", "prn", "nul", "conin$", "conout$"}
            or re.match(r"(?i)^(?:com|lpt)[0-9¹²³]\.", path.name)):
        raise ValueError("path")
    _check_path(path)
    if _exists(path):
        raise FileExistsError
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600),
                   "wb") as stream:
        stream.write(data)
