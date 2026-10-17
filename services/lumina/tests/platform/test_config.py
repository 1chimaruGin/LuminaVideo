"""Settings read from the environment and `.env`."""

from __future__ import annotations

import pytest

from lumina.config import Settings


def test_a_blank_setting_is_the_default_not_an_empty_value(monkeypatch: pytest.MonkeyPatch) -> None:
    """`.env.example` leaves `GEMINI_MODEL=` blank. Read as "", it named no model and every
    Gemini translation failed as soon as a key was added."""
    monkeypatch.setenv("GEMINI_MODEL", "")
    assert Settings(_env_file=None).gemini_model == "gemini-flash-latest"  # type: ignore[call-arg]
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-pro")
    assert Settings(_env_file=None).gemini_model == "gemini-2.5-pro"  # type: ignore[call-arg]
