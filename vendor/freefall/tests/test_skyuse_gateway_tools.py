"""Wire tools that lack a schema can express only single, native actions."""

import pytest

from freefall.providers.base import ProviderError
from freefall.providers.openai_compatible import _gateway_line


def test_native_tool_preserves_xy_even_if_vendor_sorts_keys_differently():
    assert _gateway_line("click", '{"y":13,"x":4}', []) == "click 4 13"


@pytest.mark.parametrize(("name", "arguments"), [
    ("click", '{"y":13,"x":true}'), ("click", '{"x":1}'), ("click", '{"x":2,"y":3,"button":2}'),
    ("other", '{"line":"click 4 7"}'), ("press", '{"key":"F4"}{}'), ("move", '{"x":-5,"y":0}'),
    ("click", ""), ("click", "null"), ("press", '{"key":14}'), ("click", "[3,5]"),
])
def test_unspecified_tool_is_rejected_if_ambiguous(name, arguments):
    with pytest.raises(ProviderError):
        _gateway_line(name, arguments, [])
