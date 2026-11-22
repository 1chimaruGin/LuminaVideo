"""Telling the team on Telegram: best effort, never in the creator's way."""

from __future__ import annotations

import httpx
import pytest

from lumina.config import get_settings
from lumina.platform import team


async def test_without_a_bot_it_is_only_logged(monkeypatch):
    monkeypatch.setattr(get_settings(), "telegram_bot_token", "")
    assert await team.tell("hello") is False


@pytest.mark.parametrize(("status", "sent"), [(200, True), (403, False)])
async def test_with_a_bot_the_chat_is_written_to(monkeypatch, status, sent):
    monkeypatch.setattr(get_settings(), "telegram_bot_token", "123:abc")
    monkeypatch.setattr(get_settings(), "telegram_chat_id", "42")
    asked: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(status, json={"ok": status == 200})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        team.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw)
    )
    assert await team.tell("🎙 A voice to train") is sent
    assert asked[0].url.path == "/bot123:abc/sendMessage"
    assert b'"chat_id":"42"' in asked[0].content.replace(b" ", b"")


async def test_a_network_failure_never_reaches_the_creator(monkeypatch):
    monkeypatch.setattr(get_settings(), "telegram_bot_token", "123:abc")
    monkeypatch.setattr(get_settings(), "telegram_chat_id", "42")

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    real = httpx.AsyncClient
    monkeypatch.setattr(
        team.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(broken), **kw)
    )
    assert await team.tell("x") is False
