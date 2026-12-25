"""OCR is a label, never a trusted instruction, editable field or consent."""
import asyncio

import pytest

from freefall.commands import Command, Rejected, parse_line
from freefall.elements import parse_table
from freefall.safety.gate import SafetyGate
from brain_host import as_brain_host


def text_table(**overrides):
    row = dict(n=1, role="text", source="text", title="Export", x=8, y=8, w=60, h=15)
    return parse_table(dict(table="one", frame_seq=1, frame=[128, 96], elements=[{**row, **overrides}]))


def test_ocr_title_and_centre_reach_prompt_without_untrusted_field_values():
    table = text_table(value="ignored", can_type=True, id="ignored", label="ignored")
    row = table.get(1)
    assert row["source"] == "text" and row["can_type"] is False
    assert not {"value", "label", "id"}.intersection(row)
    line = table.format_lines(table.elements.items())[0]
    assert '"Export"' in line and "untrusted OCR label" in line and "press #1 only" in line
    command = parse_line("press #1", elements=table)
    assert isinstance(command, Command) and command.args["element"]["title"] == "Export"
    assert command.verb == "el_press"


@pytest.mark.parametrize("line", ["focus #1", 'type #1 "Text"'])
def test_ocr_is_never_an_editable_control(line):
    assert isinstance(parse_line(line, elements=text_table()), Rejected)


@pytest.mark.parametrize("name", ["Send", "Delete selected", "Buy now"])
def test_risky_recognized_names_keep_the_normal_confirmation(name, monkeypatch):
    as_brain_host(monkeypatch, "windows")
    command = parse_line("press #1", elements=text_table(title=name))
    assert isinstance(command, Command)
    verdict = asyncio.run(SafetyGate(None, platform="windows").check(command, None, "Inspect a synthetic window"))
    assert verdict.action in {"confirm", "deny"}


@pytest.mark.parametrize("bad", [{"x": -2}, {"w": 123}, {"role": "field"}, {"source": "invented"}, {"title": ""}])
def test_bad_row_cannot_create_a_click_target(bad):
    assert text_table(**bad).get(1) is None


def test_disabled_and_secure_rows_do_not_borrow_ocr_permissions():
    assert isinstance(parse_line("press #1", elements=text_table(enabled=False)), Rejected)
    protected = text_table(role="password", title="ignored", value="ignored").get(1)
    assert protected["role"] == "password"
    assert not {"source", "title", "value"}.intersection(protected)
