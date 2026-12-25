# zendesk-add-site CLI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a standalone CLI command `zendesk-add-site` that adds a new option to the customer-site dropdown (tagger) ticket field, identifying that field by its title at runtime.

**Architecture:** Reuse the existing `ZendeskClient` (auth, base URL, `_api_get`/`_api_post` helpers, `.env` loading). Add two client methods — `find_ticket_field_by_name` and `add_field_option` — plus a thin `argparse` entry point in a new `cli.py`, wired as a console script in `pyproject.toml`.

**Tech Stack:** Python 3.12, `uv`, `python-dotenv`, `urllib` (existing API helpers), `pytest` (added as a dev dependency in Task 1).

---

## File Structure

- **Modify** `src/zendesk_mcp_server/zendesk_client.py` — add `find_ticket_field_by_name()` and `add_field_option()` methods to `ZendeskClient`.
- **Create** `src/zendesk_mcp_server/cli.py` — `slugify()` helper and `add_site_main()` entry point.
- **Create** `tests/test_zendesk_client_fields.py` — unit tests for the two new client methods.
- **Create** `tests/test_cli.py` — unit tests for `slugify()` and `add_site_main()`.
- **Modify** `pyproject.toml` — register the `zendesk-add-site` console script and add `pytest` as a dev dependency.

All work happens on the `feature/add-site-cli` branch (already created).

---

## Task 1: Add pytest dev dependency and test scaffolding

**Files:**
- Modify: `pyproject.toml`
- Create: `tests/__init__.py`

- [ ] **Step 1: Add pytest as a dev dependency**

Run:
```bash
cd /home/yoavk/zendesk-mcp-server
uv add --dev pytest
```
Expected: `pyproject.toml` gains a `[dependency-groups]` (or `[tool.uv]` dev) entry listing `pytest`, and `uv.lock` updates. No error.

- [ ] **Step 2: Create the tests package marker**

Create `tests/__init__.py` as an empty file:
```python
```

- [ ] **Step 3: Verify pytest runs (collects zero tests)**

Run:
```bash
cd /home/yoavk/zendesk-mcp-server && uv run pytest -q
```
Expected: exits cleanly with "no tests ran" (exit code 5 is acceptable here — it means no tests collected yet).

- [ ] **Step 4: Commit**

```bash
cd /home/yoavk/zendesk-mcp-server
git add pyproject.toml uv.lock tests/__init__.py
git commit -m "chore: add pytest dev dependency and tests package"
```

---

## Task 2: `find_ticket_field_by_name` on ZendeskClient

**Files:**
- Modify: `src/zendesk_mcp_server/zendesk_client.py` (add method to `ZendeskClient`, e.g. after `_api_put`)
- Test: `tests/test_zendesk_client_fields.py`

Tests construct the client **without** running `__init__` (to avoid building a real Zenpy client) via `ZendeskClient.__new__(ZendeskClient)`, then attach a fake `_api_get`. The method must set `self.base_url` usage only inside pagination, so tests that return no `next_page` never touch `base_url`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_zendesk_client_fields.py`:
```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```bash
cd /home/yoavk/zendesk-mcp-server && uv run pytest tests/test_zendesk_client_fields.py -q
```
Expected: FAIL — `AttributeError: 'ZendeskClient' object has no attribute 'find_ticket_field_by_name'`.

- [ ] **Step 3: Implement the method**

In `src/zendesk_mcp_server/zendesk_client.py`, add this method to `ZendeskClient` (place it after `_api_put`):
```python
    def find_ticket_field_by_name(self, name: str) -> Dict[str, Any]:
        """Find the single tagger (dropdown) ticket field whose title matches `name`.

        Matches case-insensitively. Raises ValueError if zero or more than one
        matching tagger field exists.
        """
        fields: List[Dict[str, Any]] = []
        path = '/ticket_fields.json'
        while path:
            data = self._api_get(path)
            fields.extend(data.get('ticket_fields', []))
            next_page = data.get('next_page')
            path = next_page.replace(self.base_url, '') if next_page else None

        target = name.strip().lower()
        matches = [
            f for f in fields
            if f.get('type') == 'tagger'
            and (f.get('title') or '').strip().lower() == target
        ]
        if not matches:
            available = sorted(
                {(f.get('title') or '') for f in fields if f.get('type') == 'tagger'}
            )
            listed = ', '.join(repr(t) for t in available) if available else '(none)'
            raise ValueError(
                f'no tagger field titled "{name}"; available tagger fields: {listed}'
            )
        if len(matches) > 1:
            ids = ', '.join(str(f['id']) for f in matches)
            raise ValueError(
                f'multiple tagger fields titled "{name}" (ids: {ids}); '
                'rename or remove the duplicate'
            )
        return matches[0]
```

- [ ] **Step 4: Run tests to verify they pass**

Run:
```bash
cd /home/yoavk/zendesk-mcp-server && uv run pytest tests/test_zendesk_client_fields.py -q
```
Expected: PASS (6 passed).

- [ ] **Step 5: Commit**

```bash
cd /home/yoavk/zendesk-mcp-server
git add src/zendesk_mcp_server/zendesk_client.py tests/test_zendesk_client_fields.py
git commit -m "feat: add find_ticket_field_by_name to ZendeskClient"
```

---

## Task 3: `add_field_option` on ZendeskClient

**Files:**
- Modify: `src/zendesk_mcp_server/zendesk_client.py` (add method after `find_ticket_field_by_name`)
- Test: `tests/test_zendesk_client_fields.py` (append tests)

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_zendesk_client_fields.py`:
```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```bash
cd /home/yoavk/zendesk-mcp-server && uv run pytest tests/test_zendesk_client_fields.py -q
```
Expected: FAIL — `AttributeError: 'ZendeskClient' object has no attribute 'add_field_option'`.

- [ ] **Step 3: Implement the method**

In `src/zendesk_mcp_server/zendesk_client.py`, add this method to `ZendeskClient` immediately after `find_ticket_field_by_name`:
```python
    def add_field_option(
        self, field_id: int, name: str, value: str | None = None
    ) -> Dict[str, Any]:
        """Add a new option to a tagger ticket field.

        Reads existing options first and refuses to add a duplicate (same name,
        case-insensitive, or same value). Returns the created option dict.
        """
        data = self._api_get(f'/ticket_fields/{field_id}.json')
        field = data.get('ticket_field', data)
        existing = field.get('custom_field_options') or []

        name_l = name.strip().lower()
        for opt in existing:
            if (opt.get('name') or '').strip().lower() == name_l:
                raise ValueError(f'an option named "{name}" already exists')
            if value and opt.get('value') == value:
                raise ValueError(f'an option with value "{value}" already exists')

        option: Dict[str, Any] = {'name': name}
        if value:
            option['value'] = value
        result = self._api_post(
            f'/ticket_fields/{field_id}/options.json',
            {'custom_field_option': option},
        )
        return result.get('custom_field_option', result)
```

- [ ] **Step 4: Run tests to verify they pass**

Run:
```bash
cd /home/yoavk/zendesk-mcp-server && uv run pytest tests/test_zendesk_client_fields.py -q
```
Expected: PASS (9 passed).

- [ ] **Step 5: Commit**

```bash
cd /home/yoavk/zendesk-mcp-server
git add src/zendesk_mcp_server/zendesk_client.py tests/test_zendesk_client_fields.py
git commit -m "feat: add add_field_option to ZendeskClient"
```

---

## Task 4: `slugify` helper and CLI entry point

**Files:**
- Create: `src/zendesk_mcp_server/cli.py`
- Test: `tests/test_cli.py`

- [ ] **Step 1: Write the failing tests for slugify**

Create `tests/test_cli.py`:
```python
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
```

- [ ] **Step 2: Run to verify failure**

Run:
```bash
cd /home/yoavk/zendesk-mcp-server && uv run pytest tests/test_cli.py -q
```
Expected: FAIL — `ModuleNotFoundError: No module named 'zendesk_mcp_server.cli'` (or `AttributeError` for `slugify`).

- [ ] **Step 3: Create cli.py with slugify and the entry point**

Create `src/zendesk_mcp_server/cli.py`:
```python
import argparse
import os
import re
import sys

from dotenv import load_dotenv

from .zendesk_client import ZendeskClient

DEFAULT_FIELD_NAME = "Airport code"  # verified customer-site tagger field (id 360025231317)


def slugify(name: str) -> str:
    """Turn a display name into a Zendesk option value (tag).

    Lowercase; any run of non-alphanumeric chars becomes a single underscore;
    leading/trailing underscores stripped. E.g. "Acme Corp!" -> "acme_corp".
    """
    s = re.sub(r'[^a-z0-9]+', '_', name.strip().lower())
    return s.strip('_')


def add_site_main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="zendesk-add-site",
        description="Add a new option to the customer-site dropdown ticket field.",
    )
    parser.add_argument("name", help="Display name of the new customer site")
    parser.add_argument(
        "--value",
        help="Tag value stored on tickets (default: slug derived from name)",
    )
    parser.add_argument(
        "--field-name",
        default=None,
        help=(
            "Title of the tagger field to add to "
            '(default: $ZENDESK_SITE_FIELD_NAME or "Customer Site")'
        ),
    )
    args = parser.parse_args(argv)

    load_dotenv()
    field_name = args.field_name or os.getenv("ZENDESK_SITE_FIELD_NAME") or DEFAULT_FIELD_NAME
    value = args.value or slugify(args.name)

    try:
        if not value:
            raise ValueError(
                "could not derive a value from the name; pass --value explicitly"
            )
        try:
            subdomain = os.environ["ZENDESK_SUBDOMAIN"]
            email = os.environ["ZENDESK_EMAIL"]
            token = os.environ["ZENDESK_API_KEY"]
        except KeyError as missing:
            raise ValueError(f"missing required env var {missing}") from None

        client = ZendeskClient(subdomain=subdomain, email=email, token=token)
        field = client.find_ticket_field_by_name(field_name)
        option = client.add_field_option(field["id"], args.name, value)
        print(
            f'Added "{option["name"]}" (value: {option["value"]}, '
            f'id: {option["id"]}) to field "{field["title"]}" (id: {field["id"]})'
        )
        return 0
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
```

- [ ] **Step 4: Run slugify tests to verify pass**

Run:
```bash
cd /home/yoavk/zendesk-mcp-server && uv run pytest tests/test_cli.py -q
```
Expected: PASS (5 passed).

- [ ] **Step 5: Commit**

```bash
cd /home/yoavk/zendesk-mcp-server
git add src/zendesk_mcp_server/cli.py tests/test_cli.py
git commit -m "feat: add slugify and zendesk-add-site CLI entry point"
```

---

## Task 5: CLI integration test (end-to-end with mocked client)

**Files:**
- Test: `tests/test_cli.py` (append)

- [ ] **Step 1: Write the failing test**

Append to `tests/test_cli.py`:
```python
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
            raise ValueError('no tagger field titled "Customer Site"')

    monkeypatch.setattr(cli, "ZendeskClient", FakeClient)
    monkeypatch.setenv("ZENDESK_SUBDOMAIN", "sub")
    monkeypatch.setenv("ZENDESK_EMAIL", "e@example.com")
    monkeypatch.setenv("ZENDESK_API_KEY", "tok")

    rc = cli.add_site_main(["Acme Corp"])

    assert rc == 1
    err = capsys.readouterr().err
    assert "error: no tagger field" in err
```

Note: `load_dotenv()` runs inside `add_site_main` but `monkeypatch.setenv` values take precedence for this process, and any `.env` present will not override the explicitly-set vars used here.

- [ ] **Step 2: Run to verify pass**

Run:
```bash
cd /home/yoavk/zendesk-mcp-server && uv run pytest tests/test_cli.py -q
```
Expected: PASS (7 passed — 5 slugify + 2 integration). No implementation change needed; this exercises the code from Task 4.

- [ ] **Step 3: Commit**

```bash
cd /home/yoavk/zendesk-mcp-server
git add tests/test_cli.py
git commit -m "test: add integration tests for zendesk-add-site CLI"
```

---

## Task 6: Register the console script and verify end-to-end

**Files:**
- Modify: `pyproject.toml`

- [ ] **Step 1: Add the console script**

In `pyproject.toml`, under the existing `[project.scripts]` table, add a line so it reads:
```toml
[project.scripts]
zendesk = "zendesk_mcp_server:main"
zendesk-add-site = "zendesk_mcp_server.cli:add_site_main"
```

- [ ] **Step 2: Reinstall the package so the new script registers**

Run:
```bash
cd /home/yoavk/zendesk-mcp-server && uv pip install -e .
```
Expected: succeeds; `zendesk-add-site` becomes available in the venv.

- [ ] **Step 3: Verify the command exists and shows help**

Run:
```bash
cd /home/yoavk/zendesk-mcp-server && uv run zendesk-add-site --help
```
Expected: argparse help text listing the `name` positional and `--value` / `--field-name` options. Exit 0.

- [ ] **Step 4: Run the full test suite**

Run:
```bash
cd /home/yoavk/zendesk-mcp-server && uv run pytest -q
```
Expected: PASS (all tests green — 16 total: 9 client + 7 CLI).

- [ ] **Step 5: Commit**

```bash
cd /home/yoavk/zendesk-mcp-server
git add pyproject.toml
git commit -m "feat: register zendesk-add-site console script"
```

---

## Task 7: Manual smoke test and docs

**Files:**
- Modify: `README.md` (add a short usage section)

- [ ] **Step 1: Manual smoke test against real Zendesk (requires valid .env)**

With a real `.env` present (`ZENDESK_SUBDOMAIN`, `ZENDESK_EMAIL`, `ZENDESK_API_KEY`), pick a clearly-test site name and run (the default field title `"Airport code"` is already correct, so no `--field-name` is needed):
```bash
cd /home/yoavk/zendesk-mcp-server
uv run zendesk-add-site "ZZTEST$(date +%s)"
```
Expected: prints `Added "ZZTEST..." (value: zztest..., id: ...) to field "Airport code" (id: 360025231317)`. Confirm in the Zendesk admin UI that the option appears under the "Airport code" field, then delete it from the UI.
If you ever target a differently-titled field and get the name wrong, the error message lists the available tagger field titles so you can correct it.

- [ ] **Step 2: Add a usage section to README.md**

Append to `README.md`:
```markdown
## Adding a customer-site dropdown option

The `zendesk-add-site` command adds a new option to a tagger (dropdown) ticket
field, found by its title at runtime (default title: "Airport code", the customer-site
field; overridable with `--field-name` or the `ZENDESK_SITE_FIELD_NAME` env var):

```bash
uv run zendesk-add-site "JFK"
# custom value (tag) instead of the auto-generated slug:
uv run zendesk-add-site "JFK" --value jfk_terminal4
# a differently-titled field:
uv run zendesk-add-site "JFK" --field-name "Some Other Dropdown"
```

Adding a name that already exists (by name or value) is refused with an error.
```

- [ ] **Step 3: Commit**

```bash
cd /home/yoavk/zendesk-mcp-server
git add README.md
git commit -m "docs: document zendesk-add-site usage"
```

---

## Done

All tasks complete when: `uv run pytest -q` is green, `uv run zendesk-add-site --help` works, and the manual smoke test added (and you removed) a real option. The work is on `feature/add-site-cli`, ready for review/merge.
