"""Bind a Studio-approved planner to one worker. No desktop or companion imports at startup."""
from __future__ import annotations

import json
import os

from .studio_commands import Plan
from .studio_i18n import tr
from .studio_local_endpoint import Target
from .protected_planner import CHAT, Checked, checked, require

MARKER = "SKYUSE_STUDIO_LOCAL_PLAN"
OPTION = "--studio-local-url"


def _identity(action, target):
    record = [action, target.provider, target.url]
    if isinstance(target, Checked):
        require(target)
        record.append(["local-wsl", target.binding])
    return json.dumps(record, separators=(",", ":"), ensure_ascii=True)


def with_target(plan: Plan, target: Target) -> Plan:
    notice = tr(
        "Lokaler Planer\n{url}\nNur lokale Prüfregeln, kein Ausweichdienst. Der Server erhält den Auftrag und Ausschnitte.",
        "Local planner\n{url}\nLocal rules only, no fallback. The server receives the task and window regions.",
    ).format(url=target.url)
    if plan.args[:2] == ("freefall", "run") or "--whole-window" in plan.args or "--screen" in plan.args:
        notice = tr(
            "Lokaler Planer\n{url}\nDer geprüfte lokale Dienst erhält den Auftrag und das vollständige "
            "Bild der freigegebenen Fläche. Die Prüfregeln bleiben lokal.",
            "Local planner\n{url}\nThe checked local service receives the task and the complete "
            "image of the shared area. Checks stay local.",
        ).format(url=target.url)
    args = (*plan.args, OPTION, target.url)
    if args[0] == "freefall":
        from .studio_freefall import validate
        validate(args, target)
    return Plan(args, plan.disclosure + "\n\n" + notice, plan.interactive)


def job_environment(args, target: Target):
    """Allow only the host's runtime and desktop connection, never model or proxy credentials."""
    if not isinstance(target, Target) or not target.model or not args or args[0] not in ("live", "pilot", "freefall"):
        raise ValueError("Invalid local session.")
    if args[0] == "freefall":
        from .studio_freefall import validate
        validate(args, target)
    for opt, value in (("--provider", target.provider), ("--decider", "local"), (OPTION, target.url)):
        if (args.count(opt) != 1 or args[-1] == opt or args[args.index(opt)+1] != value
                or any(item.startswith(opt + "=") for item in args)):
            raise ValueError("Local session binding changed.")
    if any(item.partition("=")[0] in ("--allow-hosted", "--ground", "--watch", "--prepare-direct")
           for item in args):
        raise ValueError("Incompatible local session.")
    env = local_environment()
    env[MARKER] = _identity(args[0], target)
    return env


def local_environment():
    # Keep the actual user state directories for the shared input lease and
    # installed offline speech packs. Config loading is bypassed entirely.
    allowed = (
        "SystemRoot", "SystemDrive", "WINDIR", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE",
        "APPDATA", "LOCALAPPDATA", "XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
        "XDG_CACHE_HOME", "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE", "DISPLAY", "WAYLAND_DISPLAY",
        "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS", "LANG", "LC_CTYPE", "LC_ALL",
    )
    env = {key: os.environ[key] for key in allowed if key in os.environ}
    if os.name == "nt":
        # ctypes.util.find_library reads os.environ["PATH"] on Windows. The
        # sounddevice import needs that key before it can load its own DLL.
        # Do not inherit the user's executable search path or a blank entry.
        import ctypes
        from ctypes import wintypes
        get_system = ctypes.WinDLL("kernel32", winmode=0x800).GetSystemDirectoryW
        get_system.argtypes = [wintypes.LPWSTR, wintypes.UINT]
        get_system.restype = wintypes.UINT
        directory = ctypes.create_unicode_buffer(32768)
        if not 0 < get_system(directory, len(directory)) < len(directory):
            raise ValueError("The Windows system directory is unavailable.")
        env["PATH"] = directory.value
        # Verify app shortcuts in the shared Windows Start menu as well as
        # the user's menu. Never put either directory on the search path.
        common = os.environ.get("PROGRAMDATA", "")
        if os.path.isabs(common) and not common.startswith(("\\", "/")):
            env["PROGRAMDATA"] = common
    env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    return env


def request_target(options):
    """The CLI argument and the one-process launch record must agree before capture."""
    url = getattr(options, "studio_local_url", None)
    if url is None and MARKER not in os.environ:
        return None
    # The companion launcher consumes SKYUSE_STUDIO_WRAPPER for signal handling.
    # Only the independent per-process binding is forwarded to the worker.
    if (not url or not options.provider
            or options.decider != "local" or options.allow_hosted or options.core_only):
        raise ValueError("Invalid local session.")
    server, _, model = options.provider.partition(":")
    target = Target(server, url, model)
    action = "live" if getattr(options, "studio_live", False) else "pilot"
    return resolve_marker(action, target)


def resolve_marker(action, target):
    marker = os.environ.get(MARKER, "")
    if target == CHAT and marker != _identity(action, target):
        if len(marker) > 512:
            raise ValueError("Invalid local session.")
        try:
            tail = json.loads(marker)[3]
        except (ValueError, KeyError, TypeError, IndexError, RecursionError):
            raise ValueError("Invalid local session.") from None
        if not isinstance(tail, list) or len(tail) != 2 or tail[0] != "local-wsl":
            raise ValueError("Invalid local session.")
        target = checked(target, tail[1])
    if not target.model or marker != _identity(action, target):
        raise ValueError("Local session binding changed.")
    return target


def build_brain(factory, cfg, *args, **kwargs):
    """Keep anonymous and local-only instant commands on Freefall's normal path."""
    if isinstance(getattr(cfg, "_skyuse_external", None), str):
        from .provider_service import brain
        return brain(factory, cfg, *args, **kwargs)
    target = getattr(cfg, "_skyuse_checked", None)
    if not isinstance(target, Checked):
        return factory(*args, **kwargs)
    return _protected_brain(factory, cfg, target, *args, **kwargs)


def _protected_brain(factory, cfg, target, provider=None, decider=None, planning=False,
                     model=None, region_frame=None, selection=None):
    from freefall.server.session import NoModel
    from .protected_planner import adapter
    if (provider not in (None, target.provider) or decider not in (None, "local")
            or cfg.base_url(target.server) != target.url
            or (model is not None and type(model) is not NoModel)):
        raise ValueError("Local session binding changed.")
    if model is None:
        model = adapter(target)
    return factory(provider, decider, planning=planning, model=model, region_frame=region_frame,
                   selection=selection)


def local_config(target: Target, *, live: bool):
    """Construct a closed planner configuration instead of merging a profile or shell defaults."""
    from freefall.config import Config, ConfigError
    from freefall.safety.egress import screen_stays_local

    class PinnedConfig(Config):
        _skyuse_checked = target if isinstance(target, Checked) else None

        def base_url_unchecked(self, vendor):
            if vendor != target.server:
                return ""
            if self._skyuse_checked is not None:
                require(self._skyuse_checked)
            if (self.provider != target.provider or self.decider != "local"
                    or self.key_envs or self.fallback or self.allowed_providers or self.allowed_deciders
                    or self.base_urls != {target.server: target.url}
                    or super().base_url_unchecked(vendor) != target.url):
                raise ConfigError("Local session binding changed.")
            return target.url

        def api_key(self, vendor):
            return None

    cfg = PinnedConfig(
        provider=target.provider, base_urls={target.server: target.url}, decider="local", key_envs={},
        fallback=[], allowed_providers=[], allowed_deciders=[], app_notes=False, log_sessions=False,
        dry_run=not live, drive_allowed=live, stt="off", live_provider="", pointer="", grounder="",
        confirmations=True, risk_check="mutating", mcp_servers={}, browser_lane={},
    )
    if cfg.base_url(target.server) != target.url or not screen_stays_local(cfg):
        raise ValueError("Invalid local session.")
    cfg.ring_size = min(cfg.ring_size, 16)
    return cfg
