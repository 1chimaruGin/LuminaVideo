"""The creator's account: signing in, the channel and its voice, credits and their history."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class BalanceOut(BaseModel):
    available: int
    reserved: int
    committed: int


class TariffOut(BaseModel):
    """The price list, so the Studio and the pricing page show the numbers that are charged."""

    included_minutes: int
    listen_per_minute: int
    translate_per_minute: int
    #: A Basic voice, per minute of speech — the cheapest, and what a dub costs by default.
    voice_per_minute: int
    #: The Standard and Premium voices (`domain.voice`).
    voice_standard_per_minute: int
    voice_premium_per_minute: int
    export_minimum: int
    export_per_minute: int
    find_moments: int
    write_script: int
    recap_per_minute: int
    #: On top of `recap_per_minute`, when a model watches the video rather than its stills.
    recap_watch_per_minute: int
    #: Whether this server can watch a video at all: it takes a Gemini key.
    can_watch: bool
    draft: int
    scene_finish: int
    #: Five seconds at the premium finish; ten cost twice that.
    scene_finish_premium: int = 60
    #: One scene drawn again from a picture — a restyle, or a scene drawn from the library.
    restyle: int = 6


class QuoteOut(BaseModel):
    """What a plan would cost, before anything runs."""

    credits: int
    per_scene: list[int]


class ChannelOut(BaseModel):
    """The identity kit. Inherited by every new project, which is what makes episode two
    look like episode one without the user configuring anything."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    language: str
    voice_profile_asset_id: uuid.UUID | None
    logo_asset_id: uuid.UUID | None
    identity: dict[str, object]


class ChannelEdit(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    language: str | None = Field(default=None, max_length=16)
    voice_profile_asset_id: uuid.UUID | None = None
    logo_asset_id: uuid.UUID | None = None
    #: Merged into the existing document rather than replacing it, so setting a palette does
    #: not silently drop the caption style.
    identity: dict[str, object] | None = None
    #: The video the change was made from, when it was made in its editor. The caption style
    #: is the channel's, but restyling a video's captions is working on that video, and Home
    #: orders by what was worked on last (`ProjectOut.edited_at`).
    from_project: uuid.UUID | None = None


class VoiceCloneIn(BaseModel):
    """Make the channel's voice from a recording it uploaded, with both promises ticked."""

    asset_id: uuid.UUID
    #: "This is my own voice, and I am the one recording it."
    own: bool
    #: "I won't use it to pass as someone else, or to say things I wouldn't say."
    honest: bool
    name: str | None = Field(default=None, max_length=60)


class VoiceCloneEdit(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class VoiceCloneOut(BaseModel):
    """The channel's own voice: what to choose it by, and what it costs to speak with."""

    #: Its name wherever a voice is chosen — `eleven:<id>`, a Premium voice.
    voice: str
    name: str
    created_at: str
    #: How long the recording it was made from was.
    seconds: float
    per_minute: int


class ProviderOut(BaseModel):
    """A sign-in provider, and whether this server can actually use it.

    `enabled` is false when no client id and secret are configured. The screen shows it
    anyway, greyed with a reason — a button that vanishes leaves someone wondering whether
    they misremembered which providers were on offer.
    """

    id: str
    name: str
    enabled: bool


class SignUp(BaseModel):
    """Create an account."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    display_name: str | None = Field(default=None, max_length=120)
    language: str = "en"


class SignIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class SessionOut(BaseModel):
    """Who you are, what you can spend, and the token to carry.

    Returned by sign-up and sign-in alike, so the client has one shape to handle and the two
    screens differ only in which endpoint they call.
    """

    #: Send as `Authorization: Bearer <token>`. Not the user id — that is a database key, and
    #: handing it out as the credential makes every log line a credential leak.
    token: str
    user_id: uuid.UUID
    #: None for an account made with Telegram.
    email: str | None
    display_name: str | None
    #: The account's picture, served at `/assets/{id}`; None shows initials.
    avatar_asset_id: uuid.UUID | None = None
    channel_id: uuid.UUID
    language: str
    credits: int


class LinkedOut(BaseModel):
    """A sign-in provider joined to this account."""

    provider: str
    email: str | None


class AccountOut(BaseModel):
    """What the Account page shows about how you sign in, and what you may do."""

    #: None for an account made with Telegram, until Google or GitHub is joined.
    email: str | None
    display_name: str | None
    avatar_asset_id: uuid.UUID | None = None
    #: False for an account made with Google or GitHub that never chose a password: it can set
    #: one without giving a current one.
    has_password: bool
    linked: list[LinkedOut]
    #: Providers this server can use that are not yet joined to the account.
    linkable: list[ProviderOut]
    is_admin: bool


class AccountIn(BaseModel):
    """A new name or picture. Only what is sent changes; `avatar_asset_id: null` takes the
    picture off."""

    display_name: str | None = Field(default=None, min_length=1, max_length=60)
    avatar_asset_id: uuid.UUID | None = None


class PasswordIn(BaseModel):
    #: Required when the account has a password; ignored when it has none yet.
    current: str | None = Field(default=None, max_length=200)
    new: str = Field(min_length=8, max_length=200)


class LinkOut(BaseModel):
    """Where to send the browser to join a provider to the signed-in account."""

    url: str


class DeleteAccountIn(BaseModel):
    """Typed, not clicked: the account's email (or the word "delete" when it has none), and
    its password when it has one."""

    email: str = Field(min_length=3, max_length=320)
    password: str | None = Field(default=None, max_length=200)


class GrantIn(BaseModel):
    """Credits given by an admin, by the account's email."""

    email: str = Field(min_length=3, max_length=320)
    amount: int = Field(gt=0, le=1_000_000)
    reason: str = Field(default="grant", min_length=1, max_length=80)


class GrantOut(BaseModel):
    email: str
    balance: int


class LedgerEntryOut(BaseModel):
    """One credit movement.

    The balance is folded from these and never stored, so this listing is not a report *about*
    the balance — it is the thing the balance is computed from. That is why a refund appears
    as its own row rather than as an adjustment to the reserve it discharges.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    amount: int
    reason: str | None
    created_at: datetime
    #: What the work was, from the job the credits were held for: its stage, and a Series
    #: step after a dot (`series.board`, `episode`, `generate`, `voice`, ...). A refund or a
    #: commit names its hold's. None for a grant, or a hold taken without a job.
    step: str | None = None
    #: Which video it was for: the episode's or the project's title, the show's or the
    #: sample's name.
    about: str | None = None


class MonthOut(BaseModel):
    """Credits used and received since a moment — the start of the creator's own month."""

    #: Held for work, less what came back.
    used: int
    #: Given: welcome credits, grants, and (once they open) purchases.
    received: int
