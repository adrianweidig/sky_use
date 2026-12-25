"""Bind a Studio-approved planner to just one window job. No desktop or companion imports at startup."""
from __future__ import annotations

import json
import os

from .studio_commands import Plan
from .studio_i18n import tr
from .studio_local_endpoint import Target

MARKER = "SKYUSE_STUDIO_LOCAL_PLAN"
OPTION = "--studio-local-url"


def _identity(action, target):
    return json.dumps([action, target.provider, target.url], separators=(",", ":"), ensure_ascii=True)


def with_target(plan: Plan, target: Target) -> Plan:
    notice = tr(
        "Nur dieser Start · {url}\nDer geprüfte Planer ersetzt vorübergehend die bisherige Auswahl. "
        "Nur lokale Prüfregeln, kein Ausweichdienst. Der Server erhält den Auftrag und Ausschnitte.",
        "This launch only · {url}\nThe checked planner temporarily replaces the previous selection. "
        "Local rules only, no fallback. The server receives the task and window regions.",
    ).format(url=target.url)
    return Plan((*plan.args, OPTION, target.url), plan.disclosure + "\n\n" + notice, plan.interactive)


def job_environment(args, target: Target):
    """Allow only the host's runtime and desktop connection, never model or proxy credentials."""
    if not isinstance(target, Target) or not target.model or not args or args[0] not in ("live", "pilot"):
        raise ValueError("Invalid local session.")
    for opt, value in (("--provider", target.provider), ("--decider", "local"), (OPTION, target.url)):
        if (args.count(opt) != 1 or args[-1] == opt or args[args.index(opt)+1] != value
                or any(item.startswith(opt + "=") for item in args)):
            raise ValueError("Local session binding changed.")
    if any(item.partition("=")[0] in ("--allow-hosted", "--ground", "--watch", "--prepare-direct")
           for item in args):
        raise ValueError("Incompatible local session.")
    # Keep the actual user state directories for the shared input lease and
    # installed offline speech packs. Config loading is bypassed entirely.
    allowed = (
        "SystemRoot", "SystemDrive", "WINDIR", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE",
        "APPDATA", "LOCALAPPDATA", "XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
        "XDG_CACHE_HOME", "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE", "DISPLAY", "WAYLAND_DISPLAY",
        "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS", "LANG", "LC_CTYPE", "LC_ALL",
    )
    env = {key: os.environ[key] for key in allowed if key in os.environ}
    env[MARKER] = _identity(args[0], target)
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
    if not model or os.environ.get(MARKER) != _identity(action, target):
        raise ValueError("Local session binding changed.")
    return target


def local_config(target: Target, *, live: bool):
    """Construct a closed planner configuration instead of merging a profile or shell defaults."""
    from freefall.config import Config, ConfigError
    from freefall.safety.egress import screen_stays_local

    class PinnedConfig(Config):
        def base_url_unchecked(self, vendor):
            if vendor != target.server:
                return ""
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
