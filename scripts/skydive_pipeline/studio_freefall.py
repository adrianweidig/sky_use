"""Use the checked Studio endpoint in one isolated Freefall CLI process.

The CLI owns the capture loop, consent prompts, input monitor and key release.
Its regular config loader is intentionally not called for a pinned run.
"""
from __future__ import annotations

from .studio_bound_planner import OPTION, Checked, Target, local_config, resolve_marker
from .studio_commands import BUNDLED_STT
from .studio_i18n import tr


def validate(args, target):
    """Accept just the argument shapes emitted by Studio. No extra CLI switches."""
    args = tuple(args)
    if (len(args) not in (12, 13) or args[:5] != ("freefall", "run", "--provider", target.provider, "--stt")
            or args[-4:] != ("--decider", "local", OPTION, target.url)
            or args[-5] not in ("--dry-run", "--live")):
        raise ValueError("Invalid bound Freefall arguments.")
    source = args[6:-5]
    if len(source) == 2 and (not source[1].strip() or source[1].startswith("-")):
        raise ValueError("Invalid Freefall input.")
    if source[0] == "--text" and len(source) == 2 and args[5] == "off":
        return
    if (source == ("--voice",) or (source[0] == "--voice-file" and len(source) == 2)):
        if args[5] in BUNDLED_STT:
            return
        raise ValueError(tr("Wähle für den lokalen Planer eine lokale Spracherkennung.",
                            "Choose local speech recognition for the local planner."))
    raise ValueError("Invalid Freefall input.")


def run(argv):
    """Called solely by skyuse_bound_run in its own, one-use Python interpreter."""
    if len(argv) not in (11, 12):
        raise ValueError("Incomplete bound run.")
    server, _, model = argv[2].partition(":")
    target = Target(server, argv[-1], model)
    validate(("freefall", *argv), target)
    target = resolve_marker("freefall", target)
    from freefall import cli, providers

    parsed = cli.build_parser().parse_args(argv[:-2])
    live = argv[-5] == "--live"
    if (parsed.func is not cli.cmd_run or parsed.live != live or parsed.provider != target.provider
            or parsed.decider != "local" or parsed.stt != argv[4] or parsed.yes_live
            or parsed.no_tap or getattr(parsed, "no_confirm", False)):
        raise ValueError("Freefall arguments changed.")
    cfg = local_config(target, live=live)
    cfg.stt = parsed.stt
    original_config, original_provider = cli._config_from_args, providers.get_provider

    def fixed_config(options):
        if options is not parsed:
            raise ValueError("Unexpected Freefall command.")
        return cfg

    def fixed_provider(spec, config=None):
        if (config is not cfg or spec != target.provider or cfg.base_url(target.server) != target.url
                or not cfg.confirmations or cfg.dry_run != (not live)):
            raise ValueError("Local session binding changed.")
        if isinstance(target, Checked):
            from .protected_planner import adapter
            return adapter(target)
        return original_provider(spec, cfg)

    # Freefall imports get_provider inside _run_async. Keep these substitutions
    # confined to this worker and restore them even on an interrupted prompt.
    try:
        cli._config_from_args, providers.get_provider = fixed_config, fixed_provider
        return cli.cmd_run(parsed)
    finally:
        cli._config_from_args, providers.get_provider = original_config, original_provider
