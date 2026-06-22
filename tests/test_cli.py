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


def test_add_site_main_happy_path(monkeypatch, capsys):
    captured = {}

    class FakeClient:
        def __init__(self, **kwargs):
            captured["init"] = kwargs

        def find_ticket_field_by_name(self, name):
            captured["field_name"] = name
            return {"id": 360025231317, "title": "Airport code"}

        def add_field_option(self, field_id, name, value=None):
            captured["add"] = (field_id, name, value)
            return {"id": 500, "name": name, "value": value}

    monkeypatch.setattr(cli, "ZendeskClient", FakeClient)
    monkeypatch.setenv("ZENDESK_SUBDOMAIN", "sub")
    monkeypatch.setenv("ZENDESK_EMAIL", "e@example.com")
    monkeypatch.setenv("ZENDESK_API_KEY", "tok")

    rc = cli.add_site_main(["Acme Corp"])

    assert rc == 0
    assert captured["field_name"] == "Airport code"
    assert captured["add"] == (360025231317, "Acme Corp", "acme_corp")
    out = capsys.readouterr().out
    assert 'Added "Acme Corp"' in out
    assert "id: 500" in out


def test_add_site_main_reports_error(monkeypatch, capsys):
    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def find_ticket_field_by_name(self, name):
            raise ValueError('no tagger field titled "Airport code"')

    monkeypatch.setattr(cli, "ZendeskClient", FakeClient)
    monkeypatch.setenv("ZENDESK_SUBDOMAIN", "sub")
    monkeypatch.setenv("ZENDESK_EMAIL", "e@example.com")
    monkeypatch.setenv("ZENDESK_API_KEY", "tok")

    rc = cli.add_site_main(["Acme Corp"])

    assert rc == 1
    err = capsys.readouterr().err
    assert "error: no tagger field" in err


def test_add_site_main_uses_custom_value(monkeypatch, capsys):
    captured = {}

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def find_ticket_field_by_name(self, name):
            captured["field_name"] = name
            return {"id": 360025231317, "title": "Airport code"}

        def add_field_option(self, field_id, name, value=None):
            captured["add"] = (field_id, name, value)
            return {"id": 500, "name": name, "value": value}

    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(cli, "ZendeskClient", FakeClient)
    monkeypatch.setenv("ZENDESK_SUBDOMAIN", "sub")
    monkeypatch.setenv("ZENDESK_EMAIL", "e@example.com")
    monkeypatch.setenv("ZENDESK_API_KEY", "tok")

    rc = cli.add_site_main(["Acme Corp", "--value", "custom_tag"])

    assert rc == 0
    assert captured["add"][2] == "custom_tag"


def test_add_site_main_uses_custom_field_name(monkeypatch, capsys):
    captured = {}

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def find_ticket_field_by_name(self, name):
            captured["field_name"] = name
            return {"id": 99, "title": "Some Other Field"}

        def add_field_option(self, field_id, name, value=None):
            return {"id": 500, "name": name, "value": value}

    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(cli, "ZendeskClient", FakeClient)
    monkeypatch.setenv("ZENDESK_SUBDOMAIN", "sub")
    monkeypatch.setenv("ZENDESK_EMAIL", "e@example.com")
    monkeypatch.setenv("ZENDESK_API_KEY", "tok")

    rc = cli.add_site_main(["Acme Corp", "--field-name", "Some Other Field"])

    assert rc == 0
    assert captured["field_name"] == "Some Other Field"


def test_add_site_main_uses_env_field_name(monkeypatch, capsys):
    captured = {}

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def find_ticket_field_by_name(self, name):
            captured["field_name"] = name
            return {"id": 77, "title": "Env Field"}

        def add_field_option(self, field_id, name, value=None):
            return {"id": 500, "name": name, "value": value}

    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(cli, "ZendeskClient", FakeClient)
    monkeypatch.setenv("ZENDESK_SUBDOMAIN", "sub")
    monkeypatch.setenv("ZENDESK_EMAIL", "e@example.com")
    monkeypatch.setenv("ZENDESK_API_KEY", "tok")
    monkeypatch.setenv("ZENDESK_SITE_FIELD_NAME", "Env Field")

    rc = cli.add_site_main(["Acme Corp"])

    assert rc == 0
    assert captured["field_name"] == "Env Field"


def test_add_site_main_missing_env_var(monkeypatch, capsys):
    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def find_ticket_field_by_name(self, name):
            raise AssertionError("should never be called")

    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(cli, "ZendeskClient", FakeClient)
    monkeypatch.delenv("ZENDESK_SUBDOMAIN", raising=False)
    monkeypatch.setenv("ZENDESK_EMAIL", "e@example.com")
    monkeypatch.setenv("ZENDESK_API_KEY", "tok")

    rc = cli.add_site_main(["Acme Corp"])

    assert rc == 1
    err = capsys.readouterr().err
    assert "error:" in err
    assert "ZENDESK_SUBDOMAIN" in err
