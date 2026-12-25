from typing import Dict, Any, List
import json
import urllib.request
import urllib.parse
import base64
import requests as _requests

from zenpy import Zenpy
from zenpy.lib.api_objects import Comment
from zenpy.lib.api_objects import Ticket as ZenpyTicket


class ZendeskClient:
    def __init__(self, subdomain: str, email: str, token: str):
        """
        Initialize the Zendesk client using zenpy lib and direct API.
        """
        self.client = Zenpy(
            subdomain=subdomain,
            email=email,
            token=token
        )

        # For direct API calls
        self.subdomain = subdomain
        self.email = email
        self.token = token
        self.base_url = f"https://{subdomain}.zendesk.com/api/v2"
        # Create basic auth header
        credentials = f"{email}/token:{token}"
        encoded_credentials = base64.b64encode(credentials.encode()).decode('ascii')
        self.auth_header = f"Basic {encoded_credentials}"

    def get_ticket(self, ticket_id: int) -> Dict[str, Any]:
        """
        Query a ticket by its ID
        """
        try:
            ticket = self.client.tickets(id=ticket_id)
            return {
                'id': ticket.id,
                'subject': ticket.subject,
                'description': ticket.description,
                'status': ticket.status,
                'priority': ticket.priority,
                'created_at': str(ticket.created_at),
                'updated_at': str(ticket.updated_at),
                'requester_id': ticket.requester_id,
                'assignee_id': ticket.assignee_id,
                'organization_id': ticket.organization_id
            }
        except Exception as e:
            raise Exception(f"Failed to get ticket {ticket_id}: {str(e)}")

    def get_ticket_comments(self, ticket_id: int) -> List[Dict[str, Any]]:
        """
        Get all comments for a specific ticket, including attachment metadata.
        """
        try:
            comments = self.client.tickets.comments(ticket=ticket_id)
            result = []
            for comment in comments:
                attachments = []
                for a in getattr(comment, 'attachments', []) or []:
                    attachments.append({
                        'id': a.id,
                        'file_name': a.file_name,
                        'content_url': a.content_url,
                        'content_type': a.content_type,
                        'size': a.size,
                    })
                result.append({
                    'id': comment.id,
                    'author_id': comment.author_id,
                    'body': comment.body,
                    'html_body': comment.html_body,
                    'public': comment.public,
                    'created_at': str(comment.created_at),
                    'attachments': attachments,
                })
            return result
        except Exception as e:
            raise Exception(f"Failed to get comments for ticket {ticket_id}: {str(e)}")

    # Allowed image MIME types. SVG is excluded — it can contain active XML/JS content.
    _ALLOWED_IMAGE_TYPES = {'image/jpeg', 'image/png', 'image/gif', 'image/webp'}

    # Magic bytes (file signatures) for each allowed type.
    _MAGIC_BYTES: Dict[str, List[bytes]] = {
        'image/jpeg': [b'\xff\xd8\xff'],
        'image/png':  [b'\x89PNG\r\n\x1a\n'],
        'image/gif':  [b'GIF87a', b'GIF89a'],
        'image/webp': [b'RIFF'],  # RIFF....WEBP — checked further below
    }

    # 10 MB hard cap to guard against image bombs and token budget blowout.
    _MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024

    def get_ticket_attachment(self, content_url: str) -> Dict[str, Any]:
        """
        Fetch an image attachment and return base64-encoded data.

        Security measures applied:
        - Allowlist of safe image MIME types (no SVG or arbitrary binary).
        - Magic byte validation so the file header must match the declared type.
        - 10 MB size cap to prevent image bombs and excessive token usage.

        Zendesk attachment URLs redirect to zdusercontent.com (Zendesk's CDN).
        requests strips the Authorization header on cross-origin redirects,
        which is required — the CDN returns 403 if it receives an auth header.
        """
        try:
            response = _requests.get(
                content_url,
                headers={'Authorization': self.auth_header},
                timeout=30,
                stream=True,
            )
            response.raise_for_status()

            content_type = response.headers.get('Content-Type', '').split(';')[0].strip().lower()

            if content_type not in self._ALLOWED_IMAGE_TYPES:
                raise ValueError(
                    f"Attachment type '{content_type}' is not allowed. "
                    f"Supported types: {sorted(self._ALLOWED_IMAGE_TYPES)}"
                )

            # Read with size cap — stops download as soon as limit is exceeded.
            chunks = []
            total = 0
            for chunk in response.iter_content(chunk_size=65536):
                total += len(chunk)
                if total > self._MAX_ATTACHMENT_BYTES:
                    raise ValueError(
                        f"Attachment exceeds the {self._MAX_ATTACHMENT_BYTES // (1024*1024)} MB size limit."
                    )
                chunks.append(chunk)
            content = b''.join(chunks)

            # Validate magic bytes to catch MIME type spoofing.
            magic_signatures = self._MAGIC_BYTES.get(content_type, [])
            if magic_signatures and not any(content.startswith(sig) for sig in magic_signatures):
                raise ValueError(
                    f"File header does not match declared content type '{content_type}'. "
                    "The attachment may be spoofed."
                )
            # Extra check for WebP: bytes 8–12 must be b'WEBP'.
            if content_type == 'image/webp' and content[8:12] != b'WEBP':
                raise ValueError("File header does not match declared content type 'image/webp'.")

            return {
                'data': base64.b64encode(content).decode('ascii'),
                'content_type': content_type,
            }
        except (ValueError, _requests.HTTPError):
            raise
        except Exception as e:
            raise Exception(f"Failed to fetch attachment from {content_url}: {str(e)}")

    def post_comment(self, ticket_id: int, comment: str, public: bool = True) -> str:
        """
        Post a comment to an existing ticket.
        """
        try:
            ticket = self.client.tickets(id=ticket_id)
            ticket.comment = Comment(
                html_body=comment,
                public=public
            )
            self.client.tickets.update(ticket)
            return comment
        except Exception as e:
            raise Exception(f"Failed to post comment on ticket {ticket_id}: {str(e)}")

    def get_tickets(self, page: int = 1, per_page: int = 25, sort_by: str = 'created_at', sort_order: str = 'desc') -> Dict[str, Any]:
        """
        Get the latest tickets with proper pagination support using direct API calls.

        Args:
            page: Page number (1-based)
            per_page: Number of tickets per page (max 100)
            sort_by: Field to sort by (created_at, updated_at, priority, status)
            sort_order: Sort order (asc or desc)

        Returns:
            Dict containing tickets and pagination info
        """
        try:
            # Cap at reasonable limit
            per_page = min(per_page, 100)

            # Build URL with parameters for offset pagination
            params = {
                'page': str(page),
                'per_page': str(per_page),
                'sort_by': sort_by,
                'sort_order': sort_order
            }
            query_string = urllib.parse.urlencode(params)
            url = f"{self.base_url}/tickets.json?{query_string}"

            # Create request with auth header
            req = urllib.request.Request(url)
            req.add_header('Authorization', self.auth_header)
            req.add_header('Content-Type', 'application/json')

            # Make the API request
            with urllib.request.urlopen(req) as response:
                data = json.loads(response.read().decode())

            tickets_data = data.get('tickets', [])

            # Process tickets to return only essential fields
            ticket_list = []
            for ticket in tickets_data:
                ticket_list.append({
                    'id': ticket.get('id'),
                    'subject': ticket.get('subject'),
                    'status': ticket.get('status'),
                    'priority': ticket.get('priority'),
                    'description': ticket.get('description'),
                    'created_at': ticket.get('created_at'),
                    'updated_at': ticket.get('updated_at'),
                    'requester_id': ticket.get('requester_id'),
                    'assignee_id': ticket.get('assignee_id')
                })

            return {
                'tickets': ticket_list,
                'page': page,
                'per_page': per_page,
                'count': len(ticket_list),
                'sort_by': sort_by,
                'sort_order': sort_order,
                'has_more': data.get('next_page') is not None,
                'next_page': page + 1 if data.get('next_page') else None,
                'previous_page': page - 1 if data.get('previous_page') and page > 1 else None
            }
        except urllib.error.HTTPError as e:
            error_body = e.read().decode() if e.fp else "No response body"
            raise Exception(f"Failed to get latest tickets: HTTP {e.code} - {e.reason}. {error_body}")
        except Exception as e:
            raise Exception(f"Failed to get latest tickets: {str(e)}")

    def _api_get(self, path: str) -> Any:
        url = f"{self.base_url}{path}"
        req = urllib.request.Request(url)
        req.add_header('Authorization', self.auth_header)
        req.add_header('Content-Type', 'application/json')
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read().decode())

    def _api_post(self, path: str, payload: Dict[str, Any]) -> Any:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode()
        req = urllib.request.Request(url, data=data, method='POST')
        req.add_header('Authorization', self.auth_header)
        req.add_header('Content-Type', 'application/json')
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read().decode())

    def _api_put(self, path: str, payload: Dict[str, Any]) -> Any:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode()
        req = urllib.request.Request(url, data=data, method='PUT')
        req.add_header('Authorization', self.auth_header)
        req.add_header('Content-Type', 'application/json')
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read().decode())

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

    def _get_json(self, path: str) -> Dict[str, Any]:
        """
        Perform a direct authenticated GET against the Zendesk REST API and
        return the parsed JSON body.
        """
        url = f"{self.base_url}/{path}"
        req = urllib.request.Request(url)
        req.add_header('Authorization', self.auth_header)
        req.add_header('Content-Type', 'application/json')
        try:
            with urllib.request.urlopen(req) as response:
                return json.loads(response.read().decode())
        except urllib.error.HTTPError as e:
            error_body = e.read().decode() if e.fp else "No response body"
            raise Exception(f"Failed to GET {path}: HTTP {e.code} - {e.reason}. {error_body}")

    def _post_json(self, path: str, body: Dict[str, Any]) -> Dict[str, Any]:
        """
        Perform a direct authenticated POST against the Zendesk REST API and
        return the parsed JSON body.
        """
        url = f"{self.base_url}/{path}"
        data = json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method='POST')
        req.add_header('Authorization', self.auth_header)
        req.add_header('Content-Type', 'application/json')
        try:
            with urllib.request.urlopen(req) as response:
                return json.loads(response.read().decode())
        except urllib.error.HTTPError as e:
            error_body = e.read().decode() if e.fp else "No response body"
            raise Exception(f"Failed to POST {path}: HTTP {e.code} - {e.reason}. {error_body}")

    def _put_json(self, path: str, body: Dict[str, Any]) -> Dict[str, Any]:
        """
        Perform a direct authenticated PUT against the Zendesk REST API and
        return the parsed JSON body.
        """
        url = f"{self.base_url}/{path}"
        data = json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method='PUT')
        req.add_header('Authorization', self.auth_header)
        req.add_header('Content-Type', 'application/json')
        try:
            with urllib.request.urlopen(req) as response:
                body_text = response.read().decode()
                return json.loads(body_text) if body_text else {}
        except urllib.error.HTTPError as e:
            error_body = e.read().decode() if e.fp else "No response body"
            raise Exception(f"Failed to PUT {path}: HTTP {e.code} - {e.reason}. {error_body}")

    def list_triggers(self, active: bool | None = None) -> Dict[str, Any]:
        """
        List Zendesk triggers (business rules that run on ticket create/update).
        """
        try:
            path = "triggers/active.json" if active else "triggers.json"
            data = self._get_json(path)
            triggers = data.get('triggers', [])
            return {
                'triggers': [{
                    'id': t.get('id'),
                    'title': t.get('title'),
                    'active': t.get('active'),
                    'position': t.get('position'),
                    'conditions': t.get('conditions'),
                    'actions': t.get('actions'),
                    'category_id': t.get('category_id'),
                    'created_at': t.get('created_at'),
                    'updated_at': t.get('updated_at'),
                } for t in triggers],
                'count': data.get('count', len(triggers)),
            }
        except Exception as e:
            raise Exception(f"Failed to list triggers: {str(e)}")

    def get_trigger(self, trigger_id: int) -> Dict[str, Any]:
        """
        Retrieve a single Zendesk trigger by its ID.
        """
        try:
            data = self._get_json(f"triggers/{trigger_id}.json")
            return data.get('trigger', {})
        except Exception as e:
            raise Exception(f"Failed to get trigger {trigger_id}: {str(e)}")

    def list_automations(self, active: bool | None = None) -> Dict[str, Any]:
        """
        List Zendesk automations (business rules that run on a time-based schedule).
        """
        try:
            path = "automations/active.json" if active else "automations.json"
            data = self._get_json(path)
            automations = data.get('automations', [])
            return {
                'automations': [{
                    'id': a.get('id'),
                    'title': a.get('title'),
                    'active': a.get('active'),
                    'position': a.get('position'),
                    'conditions': a.get('conditions'),
                    'actions': a.get('actions'),
                    'created_at': a.get('created_at'),
                    'updated_at': a.get('updated_at'),
                } for a in automations],
                'count': data.get('count', len(automations)),
            }
        except Exception as e:
            raise Exception(f"Failed to list automations: {str(e)}")

    def get_automation(self, automation_id: int) -> Dict[str, Any]:
        """
        Retrieve a single Zendesk automation by its ID.
        """
        try:
            data = self._get_json(f"automations/{automation_id}.json")
            return data.get('automation', {})
        except Exception as e:
            raise Exception(f"Failed to get automation {automation_id}: {str(e)}")

    def create_trigger(
        self,
        title: str,
        conditions: Dict[str, Any],
        actions: List[Dict[str, Any]],
        active: bool = True,
    ) -> Dict[str, Any]:
        """
        Create a new Zendesk trigger (business rule that fires on ticket create/update).

        Args:
            title: Trigger title
            conditions: Dict with 'all' and/or 'any' lists of condition objects,
                e.g. {"all": [{"field": "update_type", "operator": "is", "value": "Create"}]}
            actions: List of action objects, e.g. [{"field": "priority", "value": "normal"}]
            active: Whether the trigger should be active on creation
        """
        try:
            body = {
                'trigger': {
                    'title': title,
                    'conditions': conditions,
                    'actions': actions,
                    'active': active,
                }
            }
            data = self._post_json("triggers.json", body)
            created = data.get('trigger', {})
            return {
                'id': created.get('id'),
                'title': created.get('title'),
                'active': created.get('active'),
                'position': created.get('position'),
                'conditions': created.get('conditions'),
                'actions': created.get('actions'),
            }
        except Exception as e:
            raise Exception(f"Failed to create trigger: {str(e)}")

    def list_sla_policies(self) -> Dict[str, Any]:
        """
        List Zendesk SLA policies (first-reply/next-reply/resolution time targets per condition).
        """
        try:
            data = self._get_json("slas/policies.json")
            policies = data.get('sla_policies', [])
            return {
                'sla_policies': [{
                    'id': p.get('id'),
                    'title': p.get('title'),
                    'description': p.get('description'),
                    'position': p.get('position'),
                    'filter': p.get('filter'),
                    'policy_metrics': p.get('policy_metrics'),
                    'created_at': p.get('created_at'),
                    'updated_at': p.get('updated_at'),
                } for p in policies],
                'count': len(policies),
            }
        except Exception as e:
            raise Exception(f"Failed to list SLA policies: {str(e)}")

    def get_sla_policy(self, sla_policy_id: int) -> Dict[str, Any]:
        """
        Retrieve a single Zendesk SLA policy by its ID.
        """
        try:
            data = self._get_json(f"slas/policies/{sla_policy_id}.json")
            return data.get('sla_policy', {})
        except Exception as e:
            raise Exception(f"Failed to get SLA policy {sla_policy_id}: {str(e)}")

    def reorder_sla_policies(self, sla_policy_ids: List[int]) -> Dict[str, Any]:
        """
        Reorder Zendesk SLA policies. Policies are evaluated top to bottom and the
        first one whose filter matches a ticket governs it, so ids should be given
        most-specific-first.
        """
        try:
            self._put_json("slas/policies/reorder.json", {"sla_policy_ids": sla_policy_ids})
            return self.list_sla_policies()
        except Exception as e:
            raise Exception(f"Failed to reorder SLA policies: {str(e)}")

    def update_sla_policy(self, sla_policy_id: int, policy_metrics: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Replace the policy_metrics targets on an existing Zendesk SLA policy.
        """
        try:
            body = {"sla_policy": {"policy_metrics": policy_metrics}}
            data = self._put_json(f"slas/policies/{sla_policy_id}.json", body)
            return data.get('sla_policy', data)
        except Exception as e:
            raise Exception(f"Failed to update SLA policy {sla_policy_id}: {str(e)}")

    def get_ticket_metrics(self, ticket_id: int) -> Dict[str, Any]:
        """
        Retrieve the SLA/metrics record for a single ticket (reply times, SLA policy applied, breach status).
        """
        try:
            data = self._get_json(f"tickets/{ticket_id}/metrics.json")
            return data.get('ticket_metric', {})
        except Exception as e:
            raise Exception(f"Failed to get ticket metrics for {ticket_id}: {str(e)}")

    def list_user_segments(self) -> Dict[str, Any]:
        """
        List Zendesk Help Center user segments (used to restrict section/article visibility).
        """
        try:
            data = self._get_json("help_center/user_segments.json?per_page=100")
            segments = data.get('user_segments', [])
            return {
                'user_segments': [{
                    'id': s.get('id'),
                    'name': s.get('name'),
                    'user_type': s.get('user_type'),
                    'organization_ids': s.get('organization_ids'),
                    'tags': s.get('tags'),
                    'group_ids': s.get('group_ids'),
                } for s in segments],
                'count': data.get('count', len(segments)),
            }
        except Exception as e:
            raise Exception(f"Failed to list user segments: {str(e)}")

    def create_user_segment(
        self,
        name: str,
        organization_ids: List[int] | None = None,
        tags: List[str] | None = None,
        user_type: str = 'signed_in_users',
        group_ids: List[int] | None = None,
    ) -> Dict[str, Any]:
        """
        Create a Zendesk Help Center user segment to restrict section/article visibility
        (e.g. to a specific customer organization). user_type must be 'signed_in_users'
        for org/tag/group-restricted segments ('everybody' ignores those filters).
        """
        try:
            body = {
                'user_segment': {
                    'name': name,
                    'user_type': user_type,
                    'organization_ids': organization_ids or [],
                    'tags': tags or [],
                    'group_ids': group_ids or [],
                }
            }
            data = self._post_json("help_center/user_segments.json", body)
            return data.get('user_segment', {})
        except Exception as e:
            raise Exception(f"Failed to create user segment: {str(e)}")

    def list_sections(self) -> List[Dict[str, Any]]:
        """
        List all Zendesk Help Center sections (use to get section IDs before creating articles).
        """
        try:
            data = self._get_json("help_center/sections.json")
            return [
                {
                    'id': s['id'],
                    'name': s['name'],
                    'description': s.get('description'),
                    'category_id': s.get('category_id'),
                    'locale': s.get('locale'),
                    'html_url': s.get('html_url'),
                }
                for s in data.get('sections', [])
            ]
        except Exception as e:
            raise Exception(f"Failed to list sections: {str(e)}")

    def get_article(self, article_id: int) -> Dict[str, Any]:
        """
        Retrieve a single Zendesk Help Center article by its ID.
        """
        try:
            data = self._get_json(f"help_center/articles/{article_id}.json")
            a = data['article']
            return {
                'id': a['id'],
                'title': a['title'],
                'body': a.get('body'),
                'section_id': a.get('section_id'),
                'locale': a.get('locale'),
                'draft': a.get('draft'),
                'label_names': a.get('label_names'),
                'user_segment_id': a.get('user_segment_id'),
                'permission_group_id': a.get('permission_group_id'),
                'html_url': a.get('html_url'),
                'created_at': a.get('created_at'),
                'updated_at': a.get('updated_at'),
            }
        except Exception as e:
            raise Exception(f"Failed to get article {article_id}: {str(e)}")

    def create_article(
        self,
        section_id: int,
        title: str,
        body: str,
        locale: str = 'en-us',
        draft: bool = False,
    ) -> Dict[str, Any]:
        """
        Create a new Zendesk Help Center article in a section.
        """
        try:
            payload = {
                'article': {
                    'title': title,
                    'body': body,
                    'locale': locale,
                    'draft': draft,
                }
            }
            data = self._post_json(f"help_center/sections/{section_id}/articles.json", payload)
            a = data['article']
            return {
                'id': a['id'],
                'title': a['title'],
                'body': a.get('body'),
                'section_id': a.get('section_id'),
                'locale': a.get('locale'),
                'draft': a.get('draft'),
                'html_url': a.get('html_url'),
                'created_at': a.get('created_at'),
                'updated_at': a.get('updated_at'),
            }
        except Exception as e:
            raise Exception(f"Failed to create article in section {section_id}: {str(e)}")

    def update_article(
        self,
        article_id: int,
        title: str | None = None,
        body: str | None = None,
        draft: bool | None = None,
        label_names: List[str] | None = None,
        user_segment_id: int | None = None,
        locale: str = 'en-us',
    ) -> Dict[str, Any]:
        """
        Update the title, body, draft status, labels, or visibility restriction of an
        existing Zendesk Help Center article.

        title/body are locale-specific translation fields in the Zendesk API — the
        article endpoint silently ignores them, so they're sent to the
        translations/{locale} endpoint instead. draft/label_names/user_segment_id are
        article-level fields and go to the article endpoint. label_names replaces the
        article's entire label set (Zendesk API semantics), it does not append to
        existing labels. user_segment_id restricts who can view the article (use
        list_user_segments/create_user_segment to find or create one); pass None
        explicitly only via a fresh article — the API has no "clear restriction" sentinel
        distinct from "not provided" here, so to remove a restriction pass the id of an
        "everybody" segment instead.
        """
        try:
            translation_fields: Dict[str, Any] = {}
            if title is not None:
                translation_fields['title'] = title
            if body is not None:
                translation_fields['body'] = body
            if translation_fields:
                self._put_json(
                    f"help_center/articles/{article_id}/translations/{locale}.json",
                    {'translation': translation_fields},
                )

            article_fields: Dict[str, Any] = {}
            if draft is not None:
                article_fields['draft'] = draft
            if label_names is not None:
                article_fields['label_names'] = label_names
            if user_segment_id is not None:
                article_fields['user_segment_id'] = user_segment_id
            if article_fields:
                self._put_json(f"help_center/articles/{article_id}.json", {'article': article_fields})

            if not translation_fields and not article_fields:
                raise ValueError("At least one of title, body, draft, label_names, or user_segment_id must be provided.")

            return self.get_article(article_id)
        except Exception as e:
            raise Exception(f"Failed to update article {article_id}: {str(e)}")

    def get_all_articles(self) -> Dict[str, Any]:
        """
        Fetch help center articles as knowledge base.
        Returns a Dict of section -> [article].
        """
        try:
            # Get all sections
            sections = self.client.help_center.sections()

            # Get articles for each section
            kb = {}
            for section in sections:
                articles = self.client.help_center.sections.articles(section.id)
                kb[section.name] = {
                    'section_id': section.id,
                    'description': section.description,
                    'articles': [{
                        'id': article.id,
                        'title': article.title,
                        'body': article.body,
                        'updated_at': str(article.updated_at),
                        'url': article.html_url
                    } for article in articles]
                }

            return kb
        except Exception as e:
            raise Exception(f"Failed to fetch knowledge base: {str(e)}")

    def create_ticket(
        self,
        subject: str,
        description: str,
        requester_id: int | None = None,
        assignee_id: int | None = None,
        priority: str | None = None,
        type: str | None = None,
        tags: List[str] | None = None,
        custom_fields: List[Dict[str, Any]] | None = None,
    ) -> Dict[str, Any]:
        """
        Create a new Zendesk ticket using Zenpy and return essential fields.

        Args:
            subject: Ticket subject
            description: Ticket description (plain text). Will also be used as initial comment.
            requester_id: Optional requester user ID
            assignee_id: Optional assignee user ID
            priority: Optional priority (low, normal, high, urgent)
            type: Optional ticket type (problem, incident, question, task)
            tags: Optional list of tags
            custom_fields: Optional list of dicts: {id: int, value: Any}
        """
        try:
            ticket = ZenpyTicket(
                subject=subject,
                description=description,
                requester_id=requester_id,
                assignee_id=assignee_id,
                priority=priority,
                type=type,
                tags=tags,
                custom_fields=custom_fields,
            )
            created_audit = self.client.tickets.create(ticket)
            # Fetch created ticket id from audit
            created_ticket_id = getattr(getattr(created_audit, 'ticket', None), 'id', None)
            if created_ticket_id is None:
                # Fallback: try to read id from audit events
                created_ticket_id = getattr(created_audit, 'id', None)

            # Fetch full ticket to return consistent data
            created = self.client.tickets(id=created_ticket_id) if created_ticket_id else None

            return {
                'id': getattr(created, 'id', created_ticket_id),
                'subject': getattr(created, 'subject', subject),
                'description': getattr(created, 'description', description),
                'status': getattr(created, 'status', 'new'),
                'priority': getattr(created, 'priority', priority),
                'type': getattr(created, 'type', type),
                'created_at': str(getattr(created, 'created_at', '')),
                'updated_at': str(getattr(created, 'updated_at', '')),
                'requester_id': getattr(created, 'requester_id', requester_id),
                'assignee_id': getattr(created, 'assignee_id', assignee_id),
                'organization_id': getattr(created, 'organization_id', None),
                'tags': list(getattr(created, 'tags', tags or []) or []),
            }
        except Exception as e:
            raise Exception(f"Failed to create ticket: {str(e)}")

    def update_ticket(self, ticket_id: int, **fields: Any) -> Dict[str, Any]:
        """
        Update a Zendesk ticket with provided fields using Zenpy.

        Supported fields include common ticket attributes like:
        subject, status, priority, type, assignee_id, requester_id,
        tags (list[str]), custom_fields (list[dict]), due_at, etc.
        """
        try:
            # Load the ticket, mutate fields directly, and update
            ticket = self.client.tickets(id=ticket_id)
            for key, value in fields.items():
                if value is None:
                    continue
                setattr(ticket, key, value)

            # This call returns a TicketAudit (not a Ticket). Don't read attrs from it.
            self.client.tickets.update(ticket)

            # Fetch the fresh ticket to return consistent data
            refreshed = self.client.tickets(id=ticket_id)

            return {
                'id': refreshed.id,
                'subject': refreshed.subject,
                'description': refreshed.description,
                'status': refreshed.status,
                'priority': refreshed.priority,
                'type': getattr(refreshed, 'type', None),
                'created_at': str(refreshed.created_at),
                'updated_at': str(refreshed.updated_at),
                'requester_id': refreshed.requester_id,
                'assignee_id': refreshed.assignee_id,
                'organization_id': refreshed.organization_id,
                'tags': list(getattr(refreshed, 'tags', []) or []),
            }
        except Exception as e:
            raise Exception(f"Failed to update ticket {ticket_id}: {str(e)}")