"""A request that fails unexpectedly still answers in a way the Studio can read.

No database: each case is a route that raises, on the real app's middleware stack.
"""

from __future__ import annotations

import httpx
import pytest
from botocore.exceptions import EndpointConnectionError
from fastapi.responses import StreamingResponse
from google.genai.errors import ClientError
from httpx import ASGITransport, AsyncClient

from lumina.api.main import create_app

STUDIO = "https://app.lumina-video.app"


def _claude_refused(status: int) -> Exception:
    from anthropic import APIStatusError

    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return APIStatusError(
        "nope", response=httpx.Response(status, request=request), body={"secret": "req_123"}
    )


FAILURES = {
    "crash": RuntimeError("/srv/lumina/secret.py line 9"),
    "claude-key": _claude_refused(401),
    "gemini-busy": ClientError(429, {"error": {"message": "quota for project 1234"}}),
    "gemini-spent": ClientError(
        429, {"error": {"message": "Project 1234 has exceeded its monthly spending cap."}}
    ),
    "storage": EndpointConnectionError(endpoint_url="https://r2.example/bucket"),
    "timeout": TimeoutError(),
}


def _refusals() -> dict[str, Exception]:
    from sqlalchemy.exc import IntegrityError

    from lumina.domain.ledger import InsufficientCreditError
    from lumina.domain.money import Cents
    from lumina.intelligence.languages import UnsupportedLanguageError

    return {
        "credits": InsufficientCreditError(Cents(12), Cents(5)),
        "language": UnsupportedLanguageError("xx"),
        "missing": IntegrityError("INSERT", {}, Exception("fk_scene_asset violates")),
    }


@pytest.fixture
async def api():
    app = create_app()

    def failing(exc: Exception):
        async def fail() -> None:
            raise exc

        return fail

    for name, exc in {**FAILURES, **_refusals()}.items():
        app.add_api_route(f"/fail/{name}", failing(exc))

    async def broken_stream() -> StreamingResponse:
        async def body():
            yield b"first part"
            raise RuntimeError("the file went away")

        return StreamingResponse(body())

    app.add_api_route("/fail/stream", broken_stream)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        c.headers["Origin"] = STUDIO
        yield c


@pytest.mark.parametrize(
    ("name", "status", "says"),
    [
        ("crash", 500, "Something went wrong on our side"),
        ("claude-key", 503, "not available right now"),
        ("gemini-busy", 503, "busy right now"),
        ("gemini-spent", 503, "reached its usage limit"),
        ("storage", 503, "Storage is not answering"),
        ("timeout", 504, "took too long"),
    ],
)
async def test_an_unexpected_failure_is_a_sentence_the_browser_may_read(api, name, status, says):
    r = await api.get(f"/fail/{name}")
    assert r.status_code == status
    #: The header whose absence made the browser block the old bare 500.
    assert r.headers.get("access-control-allow-origin") == STUDIO
    assert says in r.json()["detail"]


async def test_nothing_from_inside_the_exception_reaches_the_creator(api):
    for name in FAILURES:
        text = (await api.get(f"/fail/{name}")).text
        for leak in ("secret", "req_123", "1234", "r2.example", "Traceback"):
            assert leak not in text, (name, leak)


async def test_a_real_fault_carries_a_reference_that_is_in_the_log(api):
    r = await api.get("/fail/crash")
    ref = r.json()["ref"]
    assert r.headers["x-lumina-ref"] == ref
    assert f"(ref {ref})" in r.json()["detail"]


async def test_a_stream_that_breaks_half_way_is_not_answered_twice(api):
    r = await api.get("/fail/stream")
    #: The 200 that had started stands, cut short; no second, contradictory answer follows.
    assert r.status_code == 200
    assert r.content == b"first part"


async def test_deliberate_refusals_are_untouched(api):
    r = await api.get("/projects")
    assert r.status_code == 401
    assert r.headers.get("access-control-allow-origin") == STUDIO


async def test_a_shortfall_found_below_the_route_is_the_same_402(api):
    r = await api.get("/fail/credits")
    assert r.status_code == 402
    assert r.json()["detail"] == {
        "message": "not enough credits for that",
        "needed": 12,
        "available": 5,
        "short_by": 7,
    }


async def test_an_unknown_language_or_a_dangling_reference_is_a_refusal(api):
    r = await api.get("/fail/language")
    assert r.status_code == 422 and "'xx'" in r.json()["detail"]
    r = await api.get("/fail/missing")
    assert r.status_code == 409 and "fk_scene" not in r.text
