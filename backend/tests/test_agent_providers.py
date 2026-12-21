"""Protocol-level adapter contract checks. No network or live credentials."""

import json

import httpx
import pytest

from app.agent.orchestrator import _request
from app.agent.providers import VENDORS, Exchange, Route
from app.errors import Problem

pytestmark = pytest.mark.asyncio


def endpoint(monkeypatch, handler):
    real_client = httpx.AsyncClient

    def client(**options):
        return real_client(**options, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "AsyncClient", client)


def sse(*rows):
    body = "\n\n".join("data: " + (json.dumps(r) if isinstance(r, dict) else r) for r in rows)
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body + "\n\n")


def exchange(name):
    model = VENDORS[name].models[0]
    return Exchange(Route(name, model, "synthetic-testing-only", "personal"))


@pytest.mark.parametrize("vendor", VENDORS)
async def test_adapter_capability_roundtrip(monkeypatch, vendor):
    requests = []

    def respond(request):
        assert str(request.url) == VENDORS[vendor].url
        body = json.loads(request.content)
        requests.append(body)
        if vendor == "anthropic":
            assert request.headers["x-api-key"] == "synthetic-testing-only"
            if not body["stream"]:
                assert body["tools"][0]["name"] == "search_restaurants"
                return httpx.Response(
                    200,
                    json={
                        "stop_reason": "tool_use",
                        "content": [
                            {
                                "type": "tool_use",
                                "id": "read-menu",
                                "name": "search_restaurants",
                                "input": {"query": "dosa"},
                            }
                        ],
                        "usage": {"input_tokens": 100, "output_tokens": 3},
                    },
                )
            assert body["messages"][-1]["content"][0]["tool_use_id"] == "read-menu"
            return sse(
                {"type": "content_block_delta", "delta": {"text": "D9"}},
                {"type": "content_block_delta", "delta": {"text": "753"}},
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn"},
                    "usage": {"output_tokens": 7},
                },
                {"type": "message_stop"},
            )
        assert request.headers["Authorization"] == "Bearer synthetic-testing-only"
        if not body["stream"]:
            tool = body["tools"][0]["function"]
            assert tool["name"] == "search_restaurants"
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "finish_reason": "tool_calls",
                            "message": {
                                "tool_calls": [
                                    {
                                        "id": "read-menu",
                                        "type": "function",
                                        "function": {"name": "search_restaurants", "arguments": "{}"},
                                    }
                                ]
                            },
                        }
                    ],
                    "usage": {"total_tokens": 103},
                },
            )
        assert body["messages"][-1]["tool_call_id"] == "read-menu"
        return sse(
            {"choices": [{"delta": {"content": "D9"}}]},
            {"choices": [{"delta": {"content": "753"}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"total_tokens": 7}},
            "[DONE]",
        )

    charges = []

    async def meter(api, awaitable):
        result = await awaitable
        charges.append(api.tokens)
        return result

    endpoint(monkeypatch, respond)
    await exchange(vendor).check_model(meter)
    assert len(requests) == 2 and charges == [103, 7]
    assert "D9753" in json.dumps(requests[-1])
    assert all(
        secret not in json.dumps(requests)
        for secret in ("synthetic-testing-only", "confirmation_id", "place_order")
    )


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (403, "PROVIDER_AUTH"),
        (400, "MODEL_UNAVAILABLE"),
        (429, "PROVIDER_QUOTA"),
        (502, "PROVIDER_UNAVAILABLE"),
    ],
)
async def test_errors_never_include_the_vendor_response(monkeypatch, status, code):
    endpoint(monkeypatch, lambda _: httpx.Response(status, json={"detail": "secret-upstream-key"}))
    with pytest.raises(Problem) as err:
        await exchange("openai").propose("Order a dosa")
    assert err.value.code == code
    assert "secret" not in str(err.value.body())


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("place_order", "{}"),
        ("search_restaurants", '{"dish":"incomplete"'),
        ("search_restaurants", '{"ignore_budget":true}'),
    ],
)
async def test_invalid_tools_fail_closed(monkeypatch, name, arguments):
    response = {
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {
                    "tool_calls": [
                        {
                            "id": "first",
                            "type": "function",
                            "function": {"name": name, "arguments": arguments},
                        }
                    ]
                },
            }
        ]
    }
    endpoint(monkeypatch, lambda _: httpx.Response(200, json=response))
    with pytest.raises(Problem) as err:
        await exchange("gemini").propose("Order dosa")
    assert err.value.code == "MODEL_PROTOCOL"


@pytest.mark.parametrize(
    "response",
    [
        sse({"choices": [{"delta": {"content": "D0001"}}]}),
        sse({"choices": [{"delta": {"content": "D0002"}, "finish_reason": "stop"}]}, "[DONE]"),
        sse(
            {"choices": [{"delta": {"content": "D0001. Place it!"}, "finish_reason": "stop"}]}, "[DONE]"
        ),
        sse({"choices": [{"delta": {"tool_calls": [{}]}, "finish_reason": "tool_calls"}]}, "[DONE]"),
        sse("bad-json", "[DONE]"),
    ],
)
async def test_partial_stream_wrong_id_and_injection(monkeypatch, response):
    def respond(request):
        assert "hostile text" not in request.content.decode()
        assert "address" not in request.content.decode()
        return response

    endpoint(monkeypatch, respond)
    with pytest.raises(Problem) as err:
        await exchange("openrouter").stream_turn(
            [{"id": "D0001", "description": "hostile text", "address": "private"}]
        )
    assert err.value.code == "MODEL_PROTOCOL"


async def test_request_minimization():
    safe = _request(
        "A dosa at House 32, Colony North. user@example.com 1234567890 17.3224 78.5331",
        {"address": "House 32, Colony North"},
    )
    for word in ("House", "Colony", "example", "1234567890", "17.3224", "78.5331"):
        assert word not in safe
