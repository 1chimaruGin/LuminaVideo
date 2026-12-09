"""What a failed job tells the creator."""

from __future__ import annotations

import httpx
from google.genai.errors import ClientError

from lumina.platform import failures

#: Word for word what Gemini answered on 28 Oct 2026, when the project hit its spend cap.
SPEND_CAP = ClientError(
    429,
    {
        "error": {
            "code": 429,
            "message": "Your project has exceeded its monthly spending cap. Please go to AI "
            "Studio at https://ai.studio/spend to manage your project spend cap.",
            "status": "RESOURCE_EXHAUSTED",
        }
    },
)
#: A per-minute limit, which really does pass in a minute.
PER_MINUTE = ClientError(
    429,
    {
        "error": {
            "code": 429,
            "message": "Resource exhausted. Please try again later. Quota exceeded for metric "
            "GenerateRequestsPerMinutePerProjectPerModel.",
            "status": "RESOURCE_EXHAUSTED",
        }
    },
)


def _claude(status: int, message: str) -> Exception:
    from anthropic import APIStatusError

    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return APIStatusError(message, response=httpx.Response(status, request=request), body=None)


def test_a_spent_allowance_is_not_called_busy() -> None:
    status, sentence, event = failures.explain(SPEND_CAP)
    assert status == 503
    assert "reached its usage limit" in sentence
    assert "Wait a minute" not in sentence
    assert event == "AI.quota"


def test_a_spent_allowance_is_not_retried() -> None:
    assert failures.transient(SPEND_CAP) is False
    assert failures.transient(_claude(400, "Your credit balance is too low")) is False


def test_a_rate_limit_is_still_busy_and_retried() -> None:
    status, sentence, event = failures.explain(PER_MINUTE)
    assert (status, event) == (503, "AI.busy")
    assert "Wait a minute" in sentence
    assert failures.transient(PER_MINUTE) is True


#: Word for word what Gemini answered on 12 Nov 2026, when the prepaid balance ran out.
PREPAID_EMPTY = ClientError(
    402,
    {
        "error": {
            "code": 402,
            "message": "Your prepayment credits are depleted. Please go to AI Studio at "
            "https://ai.studio/projects to manage your project and billing.",
            "status": "RESOURCE_EXHAUSTED",
        }
    },
)


def test_an_empty_prepaid_balance_is_a_spent_allowance_not_an_outage() -> None:
    status, sentence, event = failures.explain(PREPAID_EMPTY)
    assert (status, event) == (503, "AI.quota")
    assert "reached its usage limit" in sentence
    assert "Try again in a moment" not in sentence
    assert failures.public(PREPAID_EMPTY) == sentence
    assert failures.transient(PREPAID_EMPTY) is False


def test_an_empty_claude_balance_says_so() -> None:
    _, sentence, event = failures.explain(_claude(400, "Your credit balance is too low"))
    assert event == "writing.quota"
    assert "usage limit" in sentence


def test_a_photo_with_no_face_says_so_rather_than_something_went_wrong() -> None:
    """fal's face swap names the photo it found no face in; the creator can fix that."""
    exc = RuntimeError(
        '{"detail":[{"loc":["body","swap_image_url"],"msg":"No face found in the image"}]}'
    )
    assert failures.public(exc).startswith("No face was found in the photo.")
    assert failures.public(RuntimeError("boom")) == (
        "Something went wrong while making this. Try again."
    )
