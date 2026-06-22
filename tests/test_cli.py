import pytest

from zendesk_mcp_server import cli


@pytest.mark.parametrize("name,expected", [
    ("Acme Corp", "acme_corp"),
    ("Acme Corp!", "acme_corp"),
    ("  Big   Co. ", "big_co"),
    ("Foo/Bar-Baz", "foo_bar_baz"),
    ("ALLCAPS", "allcaps"),
])
def test_slugify(name, expected):
    assert cli.slugify(name) == expected
