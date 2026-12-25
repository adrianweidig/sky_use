"""Short multilingual instructions share the same command and input boundaries."""
import pytest
from freefall import instant


@pytest.mark.parametrize("localized,english", [
    ("bitte klicke hier", "click"), ("Doppelklick", "double click"), ("rechtsklick", "right click"),
    ("eine Seite nach unten", "scroll down a page"), ("noch einmal", "again"),
    ("SkyUse, öffne Editor", "open Editor"), ("mach das rückgängig", "undo"),
    ("Schreibe „L’été à Zürich!“", 'type "L’été à Zürich!"'),
    ("Saisis «déjà vu»", 'type "déjà vu"'), ("nouvel onglet", "new tab"),
    ("滚动", None), ("请向上滚动", "scroll up"), ("上一页", "scroll up a page"),
    ("输入「测试」", 'type "测试"'), ("撤销", "undo"),
    ('type "don’t change ’ this"', 'type "don’t change ’ this"'),
])
def test_local_match(localized, english):
    options = dict(platform="windows", app="chrome.exe", last_scroll=(1, 0, 360), now=2)
    result = instant.match(localized, **options)
    if english is None:
        assert result is None
        return
    assert result is not None and result == instant.match(english, **options)


@pytest.mark.parametrize("value", [
    "neuer Tab", "seite neu laden", "clique ici puis envoie", "新建标签页", "öffne Ordner und lösche",
    "gib ein Passwort ein", "Schreibe eine Antwort", "输入一个密码", "tippe „unvollständig", "输入「测试」并提交",
    "press here then submit", "klicke hier und danach auf Senden",
])
def test_ambiguous_or_inappropriate_commands_stay_with_planner(value):
    assert instant.match(value, app="Editor", platform="windows") is None
