import re

import pytest
from streamlit.testing.v1 import AppTest

# A markdown element that only opens or closes a <div> renders as an empty box (B-06).
UNBALANCED_DIV = re.compile(r"^\s*(<div[^>]*>|</div>)\s*$")


@pytest.fixture(scope="module")
def app():
    at = AppTest.from_file("app.py", default_timeout=60).run()
    assert not at.exception
    return at


def test_no_markdown_with_only_div_tag(app):
    offenders = [m.value for m in app.markdown if UNBALANCED_DIV.match(m.value)]
    assert offenders == []


def _keyed_blocks(node, found):
    block_id = getattr(getattr(node, "proto", None), "id", "")
    if block_id:
        found[block_id] = node
    for child in getattr(node, "children", {}).values():
        _keyed_blocks(child, found)
    return found


@pytest.mark.parametrize("key", ["search-shell", "card-location", "card-decision", "card-region-analysis"])
def test_cards_are_containers_with_content(app, key):
    blocks = _keyed_blocks(app._tree, {})
    matches = [node for block_id, node in blocks.items() if block_id.endswith(f"-{key}")]
    assert len(matches) == 1
    assert matches[0].children, f"{key} container is empty"
