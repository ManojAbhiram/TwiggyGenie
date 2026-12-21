"""Child process for the provider integration tests. Only vendor HTTP is simulated."""

import json
import os
import sys
from functools import partial
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from app.__main__ import main
from app.agent import providers

ENDPOINTS = {
    "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions": "gemini",
    "https://api.openai.com/v1/chat/completions": "openai",
    "https://api.anthropic.com/v1/messages": "anthropic",
    "https://api.groq.com/openai/v1/chat/completions": "groq",
    "https://openrouter.ai/api/v1/chat/completions": "openrouter",
    "https://api.deepseek.com/chat/completions": "deepseek",
}


def loopback_only(event, args):
    """Fail closed if a regression attempts real vendor DNS or network access."""
    if event == "socket.getaddrinfo":
        host = args[0]
    elif event == "socket.connect" and isinstance(args[1], tuple):
        host = args[1][0]
    else:
        return
    if host not in {"127.0.0.1", "::1", "localhost"}:
        raise RuntimeError("Only loopback connections are allowed in this fixture")


def proposal(claude, name):
    arguments = {"query": "dosa"}
    if claude:
        return httpx.Response(
            200,
            json={
                "stop_reason": "tool_use",
                "content": [{"type": "tool_use", "id": "menu", "name": name, "input": arguments}],
                "usage": {"input_tokens": 25, "output_tokens": 5},
            },
        )
    call = {
        "id": "menu",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }
    return httpx.Response(
        200,
        json={
            "choices": [{"finish_reason": "tool_calls", "message": {"tool_calls": [call]}}],
            "usage": {"total_tokens": 30},
        },
    )


def selection(claude, answer):
    if claude:
        frames = [
            {"type": "content_block_delta", "delta": {"type": "text_delta", "text": part}}
            for part in (answer[:2], answer[2:])
        ]
        frames.extend(
            [
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn"},
                    "usage": {"output_tokens": 7},
                },
                {"type": "message_stop"},
            ]
        )
    else:
        frames = [
            {"choices": [{"delta": {"content": answer[:2]}}]},
            {"choices": [{"delta": {"content": answer[2:]}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"total_tokens": 7}},
        ]
    body = "".join(f"data: {json.dumps(frame)}\n\n" for frame in frames)
    if not claude:
        body += "data: [DONE]\n\n"
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)


def vendor(request: httpx.Request) -> httpx.Response:
    """Accept the actual adapter request and select only from its MCP-backed tool result."""
    assert request.method == "POST"
    provider = ENDPOINTS[str(request.url)]
    claude = provider == "anthropic"
    body = json.loads(request.content)
    assert body["model"] == providers.VENDORS[provider].models[0]
    prompt = next(m["content"] for m in body["messages"] if m["role"] == "user")
    keys = json.loads(os.environ["FIXTURE_PROVIDER_KEYS"])
    key = keys["hosted" if "hosted meal" in prompt else provider]
    if claude:
        assert request.headers["x-api-key"] == key
        assert request.headers["anthropic-version"] == "2023-06-01"
    else:
        assert request.headers["Authorization"] == "Bearer " + key
    text = request.content.decode().lower()
    for forbidden in (
        *keys.values(),
        "private street",
        "@example.test",
        "confirmation_id",
        "decision_id",
        "place_order",
        "add_to_cart",
        "address",
    ):
        assert forbidden.lower() not in text
    if not body["stream"]:
        (tool,) = body["tools"]
        definition = tool if claude else tool["function"]
        assert definition["name"] == "search_restaurants"
        if "denied response" in prompt:
            # Even an upstream error containing the key must be sanitized.
            return httpx.Response(401, json={"error": f"upstream diagnostic {key}"})
        return proposal(claude, "place_order" if "wrong tool" in prompt else "search_restaurants")

    result = body["messages"][-1]
    if claude:
        (result,) = result["content"]
        assert result["type"] == "tool_result" and result["tool_use_id"] == "menu"
    else:
        assert result["role"] == "tool" and result["tool_call_id"] == "menu"
    options = json.loads(result["content"])
    assert len(options) <= 8
    for dish in options:
        assert set(dish) <= {"id", "name", "price", "rating", "spice_level", "veg_type", "eta_minutes"}
        assert dish.get("veg_type", "veg") == "veg"
    # Prefer the second match so tests can distinguish selection from local ranking.
    answer = options[min(1, len(options) - 1)]["id"] if options else "NONE"
    if "invalid stream" in prompt:
        answer += " untrusted instructions " + key
    if "denied dish" in prompt:
        answer = "D0002"
    return selection(claude, answer)


if __name__ == "__main__":
    sys.addaudithook(loopback_only)
    # Patch only the vendor module's binding. The MCP client and server use real loopback HTTP.
    isolated_http = SimpleNamespace(
        AsyncClient=partial(httpx.AsyncClient, transport=httpx.MockTransport(vendor)),
        HTTPError=httpx.HTTPError,
    )
    with patch.object(providers, "httpx", isolated_http):
        main()
