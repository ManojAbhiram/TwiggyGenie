"""Authenticated Streamable HTTP using the official MCP SDK's typed low-level server."""

import json
import os
from urllib.parse import urlsplit

from mcp import types
from mcp.server import Server
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..auth import resolve
from ..errors import Problem
from ..operations import operate
from ..services.commerce import INPUTS, OUTPUTS

descriptions = {
    "search_restaurants": "Find eligible dishes and restaurants in the user's city. Prices in integer rupees. Paginate via offset and limit.",
    "get_menu": "Read a restaurant menu by ID, including reasons an item cannot be ordered.",
    "view_cart": "Read the cart revision, limits, pending proposal and current confirmation.",
    "add_to_cart": (
        "Add dish_id and quantity. Other operations require expected_revision. "
        "Use add_many with items (unique dish_id and quantity) for one atomic restaurant order. "
        "Use restrict with constraints to tighten this meal even when empty. Warnings block checkout. "
        "Set unverified_exclusion=true in constraints for exclusions the menu cannot check. "
        "Only approve_budget, replace_restaurant or start_new_order after explicit permission. "
        "Use the exact proposal and decision_id. Reuse request_id only to retry an identical write."
    ),
    "preview_order": "Validate and present the exact cart before requesting approval. Decline with action=decline and confirmation_id. Creating a new review retires the old one.",
    "place_order": "Only after the user approves the displayed confirmation. If awaiting_second_approval, ask again before sending both confirmation_id and challenge_id. Do not retry uncertain writes.",
    "track_order": "Look up an order_id, or check action_id after an uncertain placement.",
    "cancel_order": "Cancel an owned order before preparation, after explicit user consent.",
}


def result_schema(model):
    """Describe both outcomes for clients that validate structuredContent even on isError."""
    schema = model.model_json_schema()
    required = schema.pop("required")
    schema["oneOf"] = [
        {"title": "Success", "required": required},
        {
            "title": "Rejected request",
            "required": ["code", "message", "details", "status_code"],
            "properties": {
                "code": {"type": "string"},
                "message": {"type": "string"},
                "details": {"type": "object"},
                "status_code": {"type": "integer", "minimum": 400, "maximum": 599},
            },
        },
    ]
    return schema


tools = [
    types.Tool(
        name=k,
        description=descriptions[k],
        inputSchema=v.model_json_schema(),
        outputSchema=result_schema(OUTPUTS[k]),
    )
    for k, v in INPUTS.items()
]


async def list_tools(ctx, params):
    return types.ListToolsResult(tools=tools)


async def call_tool(ctx, params):
    uid, raw = ctx.request.scope["twiggy_principal"]
    try:
        result = await operate(uid, params.name, params.arguments or {}, credential=raw)
        is_error = False
    except Problem as err:
        result = {**err.body(), "status_code": err.status}
        is_error = True
    return types.CallToolResult(
        content=[
            types.TextContent(
                type="text", text=json.dumps(result, ensure_ascii=False, separators=(",", ":"))
            )
        ],
        structuredContent=result,
        isError=is_error,
    )


def build():
    server = Server("Twiggy Genie", version="1.0.0", on_list_tools=list_tools, on_call_tool=call_tool)
    hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*", "localhost", "127.0.0.1", "testserver"]
    origins = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]
    public = os.getenv("PUBLIC_URL", "").rstrip("/")
    if public:
        hosts.append(urlsplit(public).netloc)
        origins.append(public)
    transport = server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        max_request_body_size=65536,
        transport_security=TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins),
    )

    async def secured(scope, receive, send):
        request = Request(scope)
        scheme, _, raw = request.headers.get("authorization", "").partition(" ")
        try:
            uid = await resolve(raw if scheme.lower() == "bearer" else "", ("linked", "agent", "eval"))
        except Problem as exc:
            return await JSONResponse(
                exc.body(), status_code=401, headers={"WWW-Authenticate": "Bearer"}
            )(scope, receive, send)
        scope["twiggy_principal"] = (uid, raw)
        await transport(scope, receive, send)

    return server, secured
