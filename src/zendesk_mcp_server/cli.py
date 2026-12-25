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
            '(default: $ZENDESK_SITE_FIELD_NAME or "Airport code")'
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
