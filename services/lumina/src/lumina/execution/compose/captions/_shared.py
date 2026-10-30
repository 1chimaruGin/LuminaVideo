"""What the caption page and the text layers both use: escaping text into HTML, a font
stack, and taking the screenshot.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import structlog

log = structlog.get_logger(__name__)


def _css_stack(families: list[str]) -> str:
    """A family list as a CSS value, quoting the names that need it."""
    return ",".join(f"'{f}'" if " " in f else f for f in families)


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _attr(text: str) -> str:
    """Text for a double-quoted attribute: escaped as text, and its quotes too."""
    return _escape(text).replace('"', "&quot;")


async def _shot(page: Any, png: Path) -> None:
    """Screenshot the page, once more if Chromium refuses the first time.

    `Page.captureScreenshot` fails now and then with "Unable to capture screenshot" on a page
    that shoots fine a moment later. Nothing retried it, so one refusal out of hundreds of
    states failed the whole export.
    """
    from playwright.async_api import Error

    try:
        await page.screenshot(path=str(png), omit_background=True)
    except Error:
        log.warning("captions.screenshot_retry", png=png.name)
        await asyncio.sleep(0.5)
        await page.screenshot(path=str(png), omit_background=True)
