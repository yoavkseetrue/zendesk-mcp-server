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


def make_client_for_option(field_options, post_result):
    """Stub _api_get to return a ticket_field with given options, and _api_post."""
    client = ZendeskClient.__new__(ZendeskClient)
    client.base_url = "https://example.zendesk.com/api/v2"
    client._api_get = lambda path: {
        "ticket_field": {"id": 42, "custom_field_options": field_options}
    }
    posted = {}
    def fake_post(path, payload):
        posted["path"] = path
        posted["payload"] = payload
        return {"custom_field_option": post_result}
    client._api_post = fake_post
    client._posted = posted
    return client


def test_add_field_option_happy_path():
    client = make_client_for_option(
        [],
        {"id": 500, "name": "Acme Corp", "value": "acme_corp"},
    )
    opt = client.add_field_option(42, "Acme Corp", "acme_corp")
    assert opt["id"] == 500
    assert client._posted["path"] == "/ticket_fields/42/options.json"
    assert client._posted["payload"] == {
        "custom_field_option": {"name": "Acme Corp", "value": "acme_corp"}
    }


def test_add_field_option_rejects_duplicate_name():
    client = make_client_for_option(
        [{"id": 1, "name": "Acme Corp", "value": "old_value"}],
        {"id": 500, "name": "Acme Corp", "value": "acme_corp"},
    )
    with pytest.raises(ValueError, match='already exists'):
        client.add_field_option(42, "acme corp", "acme_corp")


def test_add_field_option_rejects_duplicate_value():
    client = make_client_for_option(
        [{"id": 1, "name": "Other", "value": "acme_corp"}],
        {"id": 500, "name": "Acme Corp", "value": "acme_corp"},
    )
    with pytest.raises(ValueError, match='already exists'):
        client.add_field_option(42, "Acme Corp", "acme_corp")


def test_find_field_paginates_across_pages():
    client = make_client([
        {
            "ticket_fields": [{"id": 1, "type": "tagger", "title": "Other"}],
            "next_page": "https://example.zendesk.com/api/v2/ticket_fields.json?page=2",
        },
        {
            "ticket_fields": [{"id": 2, "type": "tagger", "title": "Airport code"}],
        },
    ])
    field = client.find_ticket_field_by_name("Airport code")
    assert field["id"] == 2
