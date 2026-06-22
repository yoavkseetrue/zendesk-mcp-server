import pytest

from zendesk_mcp_server.zendesk_client import ZendeskClient


def make_client(get_responses):
    """Build a ZendeskClient without __init__ and stub _api_get.

    get_responses: list of dicts returned in order on successive _api_get calls.
    """
    client = ZendeskClient.__new__(ZendeskClient)
    client.base_url = "https://example.zendesk.com/api/v2"
    calls = iter(get_responses)
    client._api_get = lambda path: next(calls)
    return client


def test_find_field_returns_single_match():
    client = make_client([
        {"ticket_fields": [
            {"id": 1, "type": "subject", "title": "Subject"},
            {"id": 42, "type": "tagger", "title": "Customer Site"},
        ]}
    ])
    field = client.find_ticket_field_by_name("Customer Site")
    assert field["id"] == 42


def test_find_field_is_case_insensitive():
    client = make_client([
        {"ticket_fields": [
            {"id": 42, "type": "tagger", "title": "Customer Site"},
        ]}
    ])
    field = client.find_ticket_field_by_name("customer site")
    assert field["id"] == 42


def test_find_field_ignores_non_tagger_fields():
    client = make_client([
        {"ticket_fields": [
            {"id": 7, "type": "text", "title": "Customer Site"},
        ]}
    ])
    with pytest.raises(ValueError, match='no tagger field titled "Customer Site"'):
        client.find_ticket_field_by_name("Customer Site")


def test_find_field_raises_on_no_match():
    client = make_client([{"ticket_fields": []}])
    with pytest.raises(ValueError, match='no tagger field titled "Customer Site"'):
        client.find_ticket_field_by_name("Customer Site")


def test_find_field_raises_on_multiple_matches():
    client = make_client([
        {"ticket_fields": [
            {"id": 42, "type": "tagger", "title": "Customer Site"},
            {"id": 99, "type": "tagger", "title": "customer site"},
        ]}
    ])
    with pytest.raises(ValueError, match="42.*99"):
        client.find_ticket_field_by_name("Customer Site")


def test_find_field_lists_available_titles_on_no_match():
    client = make_client([
        {"ticket_fields": [
            {"id": 1, "type": "tagger", "title": "Airport code"},
            {"id": 2, "type": "tagger", "title": "Country"},
        ]}
    ])
    with pytest.raises(ValueError, match="Airport code.*Country|Country.*Airport code"):
        client.find_ticket_field_by_name("Customer Site")
