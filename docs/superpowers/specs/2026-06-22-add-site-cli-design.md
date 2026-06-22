# Design: `zendesk-add-site` CLI

**Date:** 2026-06-22
**Status:** Approved

## Problem

The Zendesk instance has a custom dropdown (tagger) ticket field used to select a
customer site. This field is titled **"Airport code"** (field id `360025231317`,
verified live — it holds ~83 site options). Adding a new customer site today means
editing the field's options through the Zendesk admin UI. We want a fast, scriptable
way to add a new site from the terminal.

## Goal

A standalone CLI command that adds a single new option to the customer-site tagger
field, identifying that field by its title at runtime.

Out of scope (explicitly): listing, renaming, removing/deactivating options, and any
MCP-tool interface. Only **add** is in scope.

## Approach

Reuse the existing `ZendeskClient` (auth, base URL, `.env` loading, and the
`_api_get`/`_api_post` helpers already in the project) and add a thin `argparse` CLI
entry point. This avoids duplicating auth/URL logic and keeps all Zendesk calls in one
place. The new client methods are also reusable if MCP tools are ever desired later.

## Components

### 1. New methods on `ZendeskClient` (`src/zendesk_mcp_server/zendesk_client.py`)

#### `find_ticket_field_by_name(name: str) -> dict`
- Fetches ticket fields via `GET /api/v2/ticket_fields` (paginated using the existing
  request helpers).
- Filters to fields with `type == "tagger"` whose `title` matches `name`
  case-insensitively.
- Returns the single matching field dict.
- Raises a clear `ValueError`:
  - on **zero** matches: `no tagger field titled "<name>"`, followed by the list of
    available tagger field titles to aid discovery (guessing the wrong title is the
    most likely real-world snag).
  - on **multiple** matches: message listing the matching field IDs so the caller can
    disambiguate.

#### `add_field_option(field_id: int, name: str, value: str | None = None) -> dict`
- Reads the field's current `custom_field_options` (from the field dict / a
  `GET /api/v2/ticket_fields/{field_id}`).
- Duplicate guard: if an option already exists with the same `name`
  (case-insensitive) **or** the same `value`, raise a `ValueError` (`option already
  exists`). No silent re-add.
- Otherwise `POST /api/v2/ticket_fields/{field_id}/options` with payload
  `{"custom_field_option": {"name": name, "value": value}}`.
- Returns the created option dict (including its new `id` and `value`).

### 2. CLI entry point (`src/zendesk_mcp_server/cli.py`, function `add_site_main`)

Usage:
```
zendesk-add-site "JFK" [--value jfk] [--field-name "Airport code"]
```

Behavior:
- `--field-name` defaults to env var `ZENDESK_SITE_FIELD_NAME`, falling back to the
  literal `"Airport code"` (the verified customer-site field title).
- `--value`, if omitted, is auto-generated as a slug from the site name: lowercase,
  any run of non-alphanumeric characters collapsed to a single underscore, leading and
  trailing underscores stripped. Example: `"Acme Corp!"` → `acme_corp`. The value is
  the tag stored on tickets when the option is selected.
- Loads `.env` the same way the server does, constructs `ZendeskClient` from the
  required env vars (`ZENDESK_SUBDOMAIN`, `ZENDESK_EMAIL`, `ZENDESK_API_KEY`).
- Calls `find_ticket_field_by_name` then `add_field_option`.
- On success prints, e.g.:
  `Added "JFK" (value: jfk, id: 98765) to field "Airport code" (id: 360025231317)`
  and exits 0.
- On any error (missing env, field not found, ambiguous field, duplicate option, API
  failure) prints a single-line message to stderr and exits non-zero.

### 3. Wiring (`pyproject.toml`)

Add to `[project.scripts]`:
```
zendesk-add-site = "zendesk_mcp_server.cli:add_site_main"
```

## Data flow

```
site name + field-name
  → find tagger field by title (case-insensitive, exactly-one)
  → check existing options for duplicate name/value
  → POST new option
  → print confirmation
```

## Error handling

All failures surface as a single-line stderr message plus a non-zero exit code. The
ambiguous-field and duplicate-option cases are explicit guards rather than generic API
errors, because those are the most likely real-world snags.

## Testing

The project currently has no test suite. Add a lightweight one (no heavy framework
beyond what these tests need):

- Unit test for the slug generator across representative inputs (spaces, punctuation,
  mixed case, leading/trailing separators).
- Unit tests for `find_ticket_field_by_name` (zero / one / multiple matches, type
  filtering, case-insensitivity) and `add_field_option` (duplicate-by-name,
  duplicate-by-value, happy path), mocking the HTTP request helpers.
- A documented manual smoke test against the real Zendesk instance.

## Defaults chosen (not separately confirmed)

- Option `value` is auto-slugged from the name unless `--value` is given.
- A duplicate (by name or value) is a hard error, not a silent no-op.
