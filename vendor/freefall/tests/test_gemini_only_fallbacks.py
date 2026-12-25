"""Use Gemini for speech and decisions only after a deliberate choice (#2900)."""

import pytest
from freefall import cli, config
from test_firstrun import _clear_keys

from freefall.cli import serve_notes
from freefall.config import Config


def test_single_vendor_is_opt_in(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setattr(config, "CONFIG_PATHS", [])
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-key")
    p = cli.build_parser()
    args = ["serve", "--provider", "gemini:fixture"]
    cfg = cli._config_from_args(p.parse_args(args))
    serve_notes(cfg)
    assert cfg.decider == "local" and cfg.stt == "off"
    selected = cli._config_from_args(p.parse_args(args + ["--gemini-only"]))
    serve_notes(selected)
    assert selected.stt == "gemini:gemini-3.5-flash-lite"
    assert selected.decider == "gemini-decision:gemini-decision-2"


def test_invalid_single_vendor_selection_is_refused(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setattr(config, "CONFIG_PATHS", [])
    p = cli.build_parser()
    for spec in (["gemini:fixture"], ["vllm:local"], ["gemini:fixture", "--stt", "off"]):
        with pytest.raises(config.ConfigError):
            cli._config_from_args(p.parse_args(["serve", "--gemini-only", "--provider", *spec]))


def test_gemini_planner_without_a_gemini_key_still_drops_offline(monkeypatch):
    _clear_keys(monkeypatch)
    cfg = Config(provider="gemini:gemini-4-argon", decider="openai:gpt-6-luna", stt="openai:gpt-4o-mini-transcribe")
    notes = serve_notes(cfg)
    assert cfg.decider == "local" and cfg.stt == "off"
    assert any("offline 'local' checker" in n for n in notes)
    assert any("push to talk is off" in n for n in notes)


def test_gemini_stt_with_its_own_key_is_kept(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-key")
    cfg = Config(provider="gemini:gemini-4-argon", decider="local", stt="gemini:gemini-3.5-flash-lite")
    notes = serve_notes(cfg)
    assert cfg.stt == "gemini:gemini-3.5-flash-lite"
    assert not any("has no key" in n for n in notes)
