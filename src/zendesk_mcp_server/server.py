import asyncio
import json
import logging
import os
from typing import Any, Dict

from cachetools.func import ttl_cache
from dotenv import load_dotenv
from mcp.server import InitializationOptions, NotificationOptions
from mcp.server import Server, types
from mcp.server.stdio import stdio_server
from pydantic import AnyUrl

from zendesk_mcp_server.zendesk_client import ZendeskClient

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger("zendesk-mcp-server")
logger.info("zendesk mcp server started")

load_dotenv()
zendesk_client = ZendeskClient(
    subdomain=os.getenv("ZENDESK_SUBDOMAIN"),
    email=os.getenv("ZENDESK_EMAIL"),
    token=os.getenv("ZENDESK_API_KEY")
)

server = Server("Zendesk Server")

TICKET_ANALYSIS_TEMPLATE = """
You are a helpful Zendesk support analyst. You've been asked to analyze ticket #{ticket_id}.

Please fetch the ticket info and comments to analyze it and provide:
1. A summary of the issue
2. The current status and timeline
3. Key points of interaction

Remember to be professional and focus on actionable insights.
"""

COMMENT_DRAFT_TEMPLATE = """
You are a helpful Zendesk support agent. You need to draft a response to ticket #{ticket_id}.

Please fetch the ticket info, comments and knowledge base to draft a professional and helpful response that:
1. Acknowledges the customer's concern
2. Addresses the specific issues raised
3. Provides clear next steps or ask for specific details need to proceed
4. Maintains a friendly and professional tone
5. Ask for confirmation before commenting on the ticket

The response should be formatted well and ready to be posted as a comment.
"""


@server.list_prompts()
async def handle_list_prompts() -> list[types.Prompt]:
    """List available prompts"""
    return [
        types.Prompt(
            name="analyze-ticket",
            description="Analyze a Zendesk ticket and provide insights",
            arguments=[
                types.PromptArgument(
                    name="ticket_id",
                    description="The ID of the ticket to analyze",
                    required=True,
                )
            ],
        ),
        types.Prompt(
            name="draft-ticket-response",
            description="Draft a professional response to a Zendesk ticket",
            arguments=[
                types.PromptArgument(
                    name="ticket_id",
                    description="The ID of the ticket to respond to",
                    required=True,
                )
            ],
        )
    ]


@server.get_prompt()
async def handle_get_prompt(name: str, arguments: Dict[str, str] | None) -> types.GetPromptResult:
    """Handle prompt requests"""
    if not arguments or "ticket_id" not in arguments:
        raise ValueError("Missing required argument: ticket_id")

    ticket_id = int(arguments["ticket_id"])
    try:
        if name == "analyze-ticket":
            prompt = TICKET_ANALYSIS_TEMPLATE.format(
                ticket_id=ticket_id
            )
            description = f"Analysis prompt for ticket #{ticket_id}"

        elif name == "draft-ticket-response":
            prompt = COMMENT_DRAFT_TEMPLATE.format(
                ticket_id=ticket_id
            )
            description = f"Response draft prompt for ticket #{ticket_id}"

        else:
            raise ValueError(f"Unknown prompt: {name}")

        return types.GetPromptResult(
            description=description,
            messages=[
                types.PromptMessage(
                    role="user",
                    content=types.TextContent(type="text", text=prompt.strip()),
                )
            ],
        )

    except Exception as e:
        logger.error(f"Error generating prompt: {e}")
        raise


@server.list_tools()
async def handle_list_tools() -> list[types.Tool]:
    """List available Zendesk tools"""
    return [
        types.Tool(
            name="get_ticket",
            description="Retrieve a Zendesk ticket by its ID",
            inputSchema={
                "type": "object",
                "properties": {
                    "ticket_id": {
                        "type": "integer",
                        "description": "The ID of the ticket to retrieve"
                    }
                },
                "required": ["ticket_id"]
            }
        ),
        types.Tool(
            name="create_ticket",
            description="Create a new Zendesk ticket",
            inputSchema={
                "type": "object",
                "properties": {
                    "subject": {"type": "string", "description": "Ticket subject"},
                    "description": {"type": "string", "description": "Ticket description"},
                    "requester_id": {"type": "integer"},
                    "assignee_id": {"type": "integer"},
                    "priority": {"type": "string", "description": "low, normal, high, urgent"},
                    "type": {"type": "string", "description": "problem, incident, question, task"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "custom_fields": {"type": "array", "items": {"type": "object"}},
                },
                "required": ["subject", "description"],
            }
        ),
        types.Tool(
            name="get_tickets",
            description="Fetch the latest tickets with pagination support",
            inputSchema={
                "type": "object",
                "properties": {
                    "page": {
                        "type": "integer",
                        "description": "Page number",
                        "default": 1
                    },
                    "per_page": {
                        "type": "integer",
                        "description": "Number of tickets per page (max 100)",
                        "default": 25
                    },
                    "sort_by": {
                        "type": "string",
                        "description": "Field to sort by (created_at, updated_at, priority, status)",
                        "default": "created_at"
                    },
                    "sort_order": {
                        "type": "string",
                        "description": "Sort order (asc or desc)",
                        "default": "desc"
                    }
                },
                "required": []
            }
        ),
        types.Tool(
            name="get_ticket_comments",
            description="Retrieve all comments for a Zendesk ticket by its ID",
            inputSchema={
                "type": "object",
                "properties": {
                    "ticket_id": {
                        "type": "integer",
                        "description": "The ID of the ticket to get comments for"
                    }
                },
                "required": ["ticket_id"]
            }
        ),
        types.Tool(
            name="create_ticket_comment",
            description="Create a new comment on an existing Zendesk ticket",
            inputSchema={
                "type": "object",
                "properties": {
                    "ticket_id": {
                        "type": "integer",
                        "description": "The ID of the ticket to comment on"
                    },
                    "comment": {
                        "type": "string",
                        "description": "The comment text/content to add"
                    },
                    "public": {
                        "type": "boolean",
                        "description": "Whether the comment should be public",
                        "default": True
                    }
                },
                "required": ["ticket_id", "comment"]
            }
        ),
        types.Tool(
            name="get_ticket_attachment",
            description="Fetch a Zendesk ticket attachment by its content_url and return the file as base64-encoded data. Use the attachment URLs returned by get_ticket_comments.",
            inputSchema={
                "type": "object",
                "properties": {
                    "content_url": {
                        "type": "string",
                        "description": "The content_url of the attachment from get_ticket_comments"
                    }
                },
                "required": ["content_url"]
            }
        ),
        types.Tool(
            name="list_triggers",
            description="List Zendesk triggers (business rules that fire on ticket create/update)",
            inputSchema={
                "type": "object",
                "properties": {
                    "active": {"type": "boolean", "description": "If true, only return active triggers"}
                },
                "required": []
            }
        ),
        types.Tool(
            name="get_trigger",
            description="Retrieve a single Zendesk trigger by its ID",
            inputSchema={
                "type": "object",
                "properties": {
                    "trigger_id": {"type": "integer", "description": "The ID of the trigger to retrieve"}
                },
                "required": ["trigger_id"]
            }
        ),
        types.Tool(
            name="list_automations",
            description="List Zendesk automations (business rules that run on a time-based schedule)",
            inputSchema={
                "type": "object",
                "properties": {
                    "active": {"type": "boolean", "description": "If true, only return active automations"}
                },
                "required": []
            }
        ),
        types.Tool(
            name="get_automation",
            description="Retrieve a single Zendesk automation by its ID",
            inputSchema={
                "type": "object",
                "properties": {
                    "automation_id": {"type": "integer", "description": "The ID of the automation to retrieve"}
                },
                "required": ["automation_id"]
            }
        ),
        types.Tool(
            name="create_trigger",
            description="Create a new Zendesk trigger (business rule that fires on ticket create/update)",
            inputSchema={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Trigger title"},
                    "conditions": {
                        "type": "object",
                        "description": "Dict with 'all' and/or 'any' lists of condition objects, e.g. {\"all\": [{\"field\": \"update_type\", \"operator\": \"is\", \"value\": \"Create\"}]}"
                    },
                    "actions": {
                        "type": "array",
                        "items": {"type": "object"},
                        "description": "List of action objects, e.g. [{\"field\": \"priority\", \"value\": \"normal\"}]"
                    },
                    "active": {"type": "boolean", "description": "Whether the trigger should be active on creation (default true)"}
                },
                "required": ["title", "conditions", "actions"]
            }
        ),
        types.Tool(
            name="list_sla_policies",
            description="List Zendesk SLA policies (first-reply/next-reply/resolution time targets per condition)",
            inputSchema={
                "type": "object",
                "properties": {},
                "required": []
            }
        ),
        types.Tool(
            name="get_sla_policy",
            description="Retrieve a single Zendesk SLA policy by its ID",
            inputSchema={
                "type": "object",
                "properties": {
                    "sla_policy_id": {"type": "integer", "description": "The ID of the SLA policy to retrieve"}
                },
                "required": ["sla_policy_id"]
            }
        ),
        types.Tool(
            name="get_ticket_metrics",
            description="Retrieve the SLA/metrics record for a single ticket (reply times, SLA policy applied, breach status)",
            inputSchema={
                "type": "object",
                "properties": {
                    "ticket_id": {"type": "integer", "description": "The ID of the ticket to get metrics for"}
                },
                "required": ["ticket_id"]
            }
        ),
        types.Tool(
            name="reorder_sla_policies",
            description="Reorder Zendesk SLA policies (evaluated top to bottom; put most-specific filters first so they aren't shadowed by broader ones)",
            inputSchema={
                "type": "object",
                "properties": {
                    "sla_policy_ids": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "Full list of SLA policy IDs in the desired order (most specific first)"
                    }
                },
                "required": ["sla_policy_ids"]
            }
        ),
        types.Tool(
            name="update_sla_policy",
            description="Replace the policy_metrics targets on an existing Zendesk SLA policy",
            inputSchema={
                "type": "object",
                "properties": {
                    "sla_policy_id": {"type": "integer", "description": "The ID of the SLA policy to update"},
                    "policy_metrics": {
                        "type": "array",
                        "items": {"type": "object"},
                        "description": "Full replacement list of policy metric objects (priority, metric, target, business_hours)"
                    }
                },
                "required": ["sla_policy_id", "policy_metrics"]
            }
        ),
        types.Tool(
            name="update_ticket",
            description="Update fields on an existing Zendesk ticket (e.g., status, priority, assignee_id)",
            inputSchema={
                "type": "object",
                "properties": {
                    "ticket_id": {"type": "integer", "description": "The ID of the ticket to update"},
                    "subject": {"type": "string"},
                    "status": {"type": "string", "description": "new, open, pending, on-hold, solved, closed"},
                    "priority": {"type": "string", "description": "low, normal, high, urgent"},
                    "type": {"type": "string"},
                    "assignee_id": {"type": "integer"},
                    "requester_id": {"type": "integer"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "custom_fields": {"type": "array", "items": {"type": "object"}},
                    "due_at": {"type": "string", "description": "ISO8601 datetime"}
                },
                "required": ["ticket_id"]
            }
        ),
        types.Tool(
            name="list_user_segments",
            description="List Zendesk Help Center user segments (used to restrict section/article visibility to specific customers)",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),
        types.Tool(
            name="create_user_segment",
            description="Create a Zendesk Help Center user segment to restrict section/article visibility (e.g. to a specific customer organization)",
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Segment name"},
                    "organization_ids": {"type": "array", "items": {"type": "integer"}, "description": "Restrict to users belonging to these organization IDs"},
                    "tags": {"type": "array", "items": {"type": "string"}, "description": "Restrict to users with these tags"},
                    "user_type": {"type": "string", "description": "'signed_in_users' (required for org/tag/group restriction) or 'everybody'", "default": "signed_in_users"},
                    "group_ids": {"type": "array", "items": {"type": "integer"}, "description": "Restrict to users in these organization groups"}
                },
                "required": ["name"]
            }
        ),
        types.Tool(
            name="list_sections",
            description="List all Zendesk Help Center sections (use to get section IDs before creating articles)",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),
        types.Tool(
            name="get_article",
            description="Retrieve a single Zendesk Help Center article by its ID",
            inputSchema={
                "type": "object",
                "properties": {
                    "article_id": {"type": "integer", "description": "The ID of the article to retrieve"}
                },
                "required": ["article_id"]
            }
        ),
        types.Tool(
            name="create_article",
            description="Create a new Zendesk Help Center article in a section",
            inputSchema={
                "type": "object",
                "properties": {
                    "section_id": {"type": "integer", "description": "The section to create the article in (use list_sections to find IDs)"},
                    "title": {"type": "string", "description": "Article title"},
                    "body": {"type": "string", "description": "Article body HTML"},
                    "locale": {"type": "string", "description": "Locale code, e.g. en-us", "default": "en-us"},
                    "draft": {"type": "boolean", "description": "Save as draft (true) or publish immediately (false)", "default": False}
                },
                "required": ["section_id", "title", "body"]
            }
        ),
        types.Tool(
            name="update_article",
            description="Update the title, body, or draft status of an existing Zendesk Help Center article",
            inputSchema={
                "type": "object",
                "properties": {
                    "article_id": {"type": "integer", "description": "The ID of the article to update"},
                    "title": {"type": "string", "description": "New article title"},
                    "body": {"type": "string", "description": "New article body HTML"},
                    "draft": {"type": "boolean", "description": "True to unpublish (draft), False to publish"},
                    "label_names": {"type": "array", "items": {"type": "string"}, "description": "Full replacement list of label names for the article (not additive)"},
                    "user_segment_id": {"type": "integer", "description": "Restrict visibility to this user segment (use list_user_segments/create_user_segment to find or create one)"}
                },
                "required": ["article_id"]
            }
        ),
    ]


@server.call_tool()
async def handle_call_tool(
        name: str,
        arguments: dict[str, Any] | None
) -> list[types.TextContent]:
    """Handle Zendesk tool execution requests"""
    try:
        if name == "get_ticket":
            if not arguments:
                raise ValueError("Missing arguments")
            ticket = zendesk_client.get_ticket(arguments["ticket_id"])
            return [types.TextContent(
                type="text",
                text=json.dumps(ticket)
            )]

        elif name == "create_ticket":
            if not arguments:
                raise ValueError("Missing arguments")
            created = zendesk_client.create_ticket(
                subject=arguments.get("subject"),
                description=arguments.get("description"),
                requester_id=arguments.get("requester_id"),
                assignee_id=arguments.get("assignee_id"),
                priority=arguments.get("priority"),
                type=arguments.get("type"),
                tags=arguments.get("tags"),
                custom_fields=arguments.get("custom_fields"),
            )
            return [types.TextContent(
                type="text",
                text=json.dumps({"message": "Ticket created successfully", "ticket": created}, indent=2)
            )]

        elif name == "get_tickets":
            page = arguments.get("page", 1) if arguments else 1
            per_page = arguments.get("per_page", 25) if arguments else 25
            sort_by = arguments.get("sort_by", "created_at") if arguments else "created_at"
            sort_order = arguments.get("sort_order", "desc") if arguments else "desc"

            tickets = zendesk_client.get_tickets(
                page=page,
                per_page=per_page,
                sort_by=sort_by,
                sort_order=sort_order
            )
            return [types.TextContent(
                type="text",
                text=json.dumps(tickets, indent=2)
            )]

        elif name == "get_ticket_comments":
            if not arguments:
                raise ValueError("Missing arguments")
            comments = zendesk_client.get_ticket_comments(
                arguments["ticket_id"])
            return [types.TextContent(
                type="text",
                text=json.dumps(comments)
            )]

        elif name == "create_ticket_comment":
            if not arguments:
                raise ValueError("Missing arguments")
            public = arguments.get("public", True)
            result = zendesk_client.post_comment(
                ticket_id=arguments["ticket_id"],
                comment=arguments["comment"],
                public=public
            )
            return [types.TextContent(
                type="text",
                text=f"Comment created successfully: {result}"
            )]

        elif name == "get_ticket_attachment":
            if not arguments:
                raise ValueError("Missing arguments")
            result = zendesk_client.get_ticket_attachment(arguments["content_url"])
            content_type = result["content_type"]
            if content_type.startswith("image/"):
                return [types.ImageContent(
                    type="image",
                    data=result["data"],
                    mimeType=content_type,
                )]
            else:
                return [types.TextContent(
                    type="text",
                    text=json.dumps({"content_type": content_type, "data_base64": result["data"]})
                )]

        elif name == "list_triggers":
            active = arguments.get("active") if arguments else None
            result = zendesk_client.list_triggers(active=active)
            return [types.TextContent(
                type="text",
                text=json.dumps(result, indent=2)
            )]

        elif name == "get_trigger":
            if not arguments:
                raise ValueError("Missing arguments")
            result = zendesk_client.get_trigger(arguments["trigger_id"])
            return [types.TextContent(
                type="text",
                text=json.dumps(result, indent=2)
            )]

        elif name == "list_automations":
            active = arguments.get("active") if arguments else None
            result = zendesk_client.list_automations(active=active)
            return [types.TextContent(
                type="text",
                text=json.dumps(result, indent=2)
            )]

        elif name == "get_automation":
            if not arguments:
                raise ValueError("Missing arguments")
            result = zendesk_client.get_automation(arguments["automation_id"])
            return [types.TextContent(
                type="text",
                text=json.dumps(result, indent=2)
            )]

        elif name == "create_trigger":
            if not arguments:
                raise ValueError("Missing arguments")
            title = arguments.get("title")
            conditions = arguments.get("conditions")
            actions = arguments.get("actions")
            if not title or conditions is None or actions is None:
                raise ValueError("title, conditions, and actions are required")
            active = arguments.get("active", True)
            created = zendesk_client.create_trigger(
                title=title, conditions=conditions, actions=actions, active=active
            )
            return [types.TextContent(
                type="text",
                text=json.dumps({"message": "Trigger created successfully", "trigger": created}, indent=2)
            )]

        elif name == "list_sla_policies":
            result = zendesk_client.list_sla_policies()
            return [types.TextContent(
                type="text",
                text=json.dumps(result, indent=2)
            )]

        elif name == "get_sla_policy":
            if not arguments:
                raise ValueError("Missing arguments")
            result = zendesk_client.get_sla_policy(arguments["sla_policy_id"])
            return [types.TextContent(
                type="text",
                text=json.dumps(result, indent=2)
            )]

        elif name == "get_ticket_metrics":
            if not arguments:
                raise ValueError("Missing arguments")
            result = zendesk_client.get_ticket_metrics(arguments["ticket_id"])
            return [types.TextContent(
                type="text",
                text=json.dumps(result, indent=2)
            )]

        elif name == "reorder_sla_policies":
            if not arguments:
                raise ValueError("Missing arguments")
            result = zendesk_client.reorder_sla_policies(arguments["sla_policy_ids"])
            return [types.TextContent(
                type="text",
                text=json.dumps(result, indent=2)
            )]

        elif name == "update_sla_policy":
            if not arguments:
                raise ValueError("Missing arguments")
            result = zendesk_client.update_sla_policy(
                arguments["sla_policy_id"], arguments["policy_metrics"]
            )
            return [types.TextContent(
                type="text",
                text=json.dumps(result, indent=2)
            )]

        elif name == "update_ticket":
            if not arguments:
                raise ValueError("Missing arguments")
            ticket_id = arguments.get("ticket_id")
            if ticket_id is None:
                raise ValueError("ticket_id is required")
            update_fields = {k: v for k, v in arguments.items() if k != "ticket_id"}
            updated = zendesk_client.update_ticket(ticket_id=int(ticket_id), **update_fields)
            return [types.TextContent(
                type="text",
                text=json.dumps({"message": "Ticket updated successfully", "ticket": updated}, indent=2)
            )]

        elif name == "list_user_segments":
            result = zendesk_client.list_user_segments()
            return [types.TextContent(type="text", text=json.dumps(result, indent=2))]

        elif name == "create_user_segment":
            if not arguments or not arguments.get("name"):
                raise ValueError("name is required")
            result = zendesk_client.create_user_segment(
                name=arguments["name"],
                organization_ids=arguments.get("organization_ids"),
                tags=arguments.get("tags"),
                user_type=arguments.get("user_type", "signed_in_users"),
                group_ids=arguments.get("group_ids"),
            )
            return [types.TextContent(
                type="text",
                text=json.dumps({"message": "User segment created successfully", "user_segment": result}, indent=2)
            )]

        elif name == "list_sections":
            sections = zendesk_client.list_sections()
            return [types.TextContent(type="text", text=json.dumps(sections, indent=2))]

        elif name == "get_article":
            if not arguments:
                raise ValueError("Missing arguments")
            article = zendesk_client.get_article(arguments["article_id"])
            return [types.TextContent(type="text", text=json.dumps(article, indent=2))]

        elif name == "create_article":
            if not arguments:
                raise ValueError("Missing arguments")
            article = zendesk_client.create_article(
                section_id=arguments["section_id"],
                title=arguments["title"],
                body=arguments["body"],
                locale=arguments.get("locale", "en-us"),
                draft=arguments.get("draft", False),
            )
            return [types.TextContent(
                type="text",
                text=json.dumps({"message": "Article created successfully", "article": article}, indent=2)
            )]

        elif name == "update_article":
            if not arguments:
                raise ValueError("Missing arguments")
            article = zendesk_client.update_article(
                article_id=arguments["article_id"],
                title=arguments.get("title"),
                body=arguments.get("body"),
                draft=arguments.get("draft"),
                label_names=arguments.get("label_names"),
                user_segment_id=arguments.get("user_segment_id"),
            )
            return [types.TextContent(
                type="text",
                text=json.dumps({"message": "Article updated successfully", "article": article}, indent=2)
            )]

        else:
            raise ValueError(f"Unknown tool: {name}")

    except Exception as e:
        return [types.TextContent(
            type="text",
            text=f"Error: {str(e)}"
        )]


@server.list_resources()
async def handle_list_resources() -> list[types.Resource]:
    logger.debug("Handling list_resources request")
    return [
        types.Resource(
            uri=AnyUrl("zendesk://knowledge-base"),
            name="Zendesk Knowledge Base",
            description="Access to Zendesk Help Center articles and sections",
            mimeType="application/json",
        )
    ]


@ttl_cache(ttl=3600)
def get_cached_kb():
    return zendesk_client.get_all_articles()


@server.read_resource()
async def handle_read_resource(uri: AnyUrl) -> str:
    logger.debug(f"Handling read_resource request for URI: {uri}")
    if uri.scheme != "zendesk":
        logger.error(f"Unsupported URI scheme: {uri.scheme}")
        raise ValueError(f"Unsupported URI scheme: {uri.scheme}")

    path = str(uri).replace("zendesk://", "")
    if path != "knowledge-base":
        logger.error(f"Unknown resource path: {path}")
        raise ValueError(f"Unknown resource path: {path}")

    try:
        kb_data = get_cached_kb()
        return json.dumps({
            "knowledge_base": kb_data,
            "metadata": {
                "sections": len(kb_data),
                "total_articles": sum(len(section['articles']) for section in kb_data.values()),
            }
        }, indent=2)
    except Exception as e:
        logger.error(f"Error fetching knowledge base: {e}")
        raise


async def main():
    # Run the server using stdin/stdout streams
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream=read_stream,
            write_stream=write_stream,
            initialization_options=InitializationOptions(
                server_name="Zendesk",
                server_version="0.1.0",
                capabilities=server.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={},
                ),
            ),
        )


if __name__ == "__main__":
    asyncio.run(main())
