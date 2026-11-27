"""Settings. One source of truth, validated at import."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

#: The local default. Named so the production check can recognise it by identity rather than
#: by guessing at what "looks insecure".
DEV_SECRET = "dev-only-insecure"

#: HS256 keys shorter than the hash are weaker than the hash. RFC 7518 §3.2.
MIN_SECRET_BYTES = 32


class Settings(BaseSettings):
    #: `env_ignore_empty`: a blank line in `.env` means "the default", as it does in
    #: `.env.example`, which lists every setting with most left blank. Without it the blank
    #: replaced the default: `GEMINI_MODEL=` asked Gemini for a model named "" and every
    #: translation failed the moment a key was added.
    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env"), env_prefix="", extra="ignore", env_ignore_empty=True
    )

    env: Literal["development", "staging", "production"] = Field(
        default="development", alias="LUMINA_ENV"
    )
    #: Signs session tokens. The default is fine locally and must never reach production —
    #: anyone holding it can mint a token for any account.
    secret_key: str = Field(default=DEV_SECRET, alias="LUMINA_SECRET_KEY")

    #: Defaults to the local cluster `make up` creates — port 55432, not 5432, so it can
    #: never collide with a system PostgreSQL that happens to be running. Without this the
    #: app silently migrates and queries whatever is on the default port.
    database_url: str = Field(
        default="postgresql+asyncpg://lumina@127.0.0.1:55432/lumina",
        alias="DATABASE_URL",
    )
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")

    #: "local" writes to disk so a job can run with no infrastructure at all; "s3" is R2.
    storage: str = Field(default="local", alias="STORAGE")
    local_media_root: str = Field(default=".data/media", alias="LOCAL_MEDIA_ROOT")

    #: Delete uploaded originals once every project using them has been untouched this many
    #: days — see `state/retention.py`. Exports are never deleted. 0 keeps them forever.
    originals_keep_days: int = Field(default=0, alias="ORIGINALS_KEEP_DAYS")

    #: Upload ceiling. A phone shooting 4K makes ~350 MB/minute, so a long video a creator
    #: wants clipped is realistically a couple of gigabytes. Enforced by counting bytes as
    #: they stream in, never by trusting Content-Length.
    max_upload_bytes: int = Field(default=4 * 1024**3, alias="MAX_UPLOAD_BYTES")

    s3_endpoint_url: str = Field(default="http://localhost:9000", alias="S3_ENDPOINT_URL")
    s3_bucket: str = Field(default="lumina-assets", alias="S3_BUCKET")
    s3_access_key_id: str = Field(default="lumina", alias="S3_ACCESS_KEY_ID")
    s3_secret_access_key: str = Field(default="lumina-dev-secret", alias="S3_SECRET_ACCESS_KEY")
    s3_region: str = Field(default="auto", alias="S3_REGION")
    s3_public_base_url: str = Field(
        default="http://localhost:9000/lumina-assets", alias="S3_PUBLIC_BASE_URL"
    )

    #: Comma-separated. Defaults to the fake provider so tests never spend money.
    providers_enabled: str = Field(default="fake", alias="PROVIDERS_ENABLED")
    fal_api_key: str = Field(default="", alias="FAL_API_KEY")

    #: Our own mark, burnt into a render that has not been told to use something else.
    #:
    #: A path rather than an asset row: it ships with the code, it is the same file for every
    #: account, and a row in the database would be one more thing to seed on a fresh install.
    watermark_logo: str = Field(default="", alias="WATERMARK_LOGO")

    #: How hard x264 works. See `compose.ffmpeg.video_codec` for the measurements behind the
    #: defaults: `superfast` at crf 23 renders in a little over half the time of `veryfast` at
    #: crf 20 and lands on the same file size.
    ffmpeg_preset: str = Field(default="superfast", alias="FFMPEG_PRESET")
    ffmpeg_crf: int = Field(default=23, alias="FFMPEG_CRF")
    #: Cores each ffmpeg may use; 0 lets ffmpeg take them all. With `RENDER_CONCURRENCY` at 2,
    #: set this to half the machine's cores, so two encodes share the CPU rather than fight.
    ffmpeg_threads: int = Field(default=0, ge=0, alias="FFMPEG_THREADS")

    #: How many render-pool jobs (encodes, Chromium, audio decoding) one machine runs at once.
    #: Each takes up to about a gigabyte at its peak, so 2 is the most a 4 GB server holds.
    render_concurrency: int = Field(default=1, ge=1, alias="RENDER_CONCURRENCY")
    #: How many of one creator's jobs may run at once in each pool. The queue takes creators in
    #: turns (`queue.claim`); these stop one creator's ten exports, or one long dub's lines,
    #: from filling every slot while someone else's first job waits.
    render_per_user: int = Field(default=1, ge=1, alias="RENDER_PER_USER")
    light_per_user: int = Field(default=8, ge=1, alias="LIGHT_PER_USER")
    #: How many uploads the asr pool listens to at once. One on a small server: Qwen3-ASR alone
    #: peaks at 3.5 GB. Two where there is the memory, so a short decode for a hosted engine
    #: never waits behind a long Chinese upload being heard here (Paraformer alone is ~0.6 GB).
    asr_concurrency: int = Field(default=1, ge=1, alias="ASR_CONCURRENCY")
    asr_per_user: int = Field(default=1, ge=1, alias="ASR_PER_USER")

    #: Which speech-to-text engine to run. "whisper" needs faster-whisper installed and the
    #: model weights present; the default needs neither, so the pipeline runs anywhere.
    asr_engine: str = Field(default="even-split", alias="ASR_ENGINE")
    #: Hosted Whisper. The cheapest good option for the well-served languages by a wide
    #: margin — see `execution/transcribe.py` for why that is not the whole answer.
    groq_api_key: str = Field(default="", alias="GROQ_API_KEY")
    #: ElevenLabs Scribe. Strong on low-resource languages by its own numbers.
    elevenlabs_api_key: str = Field(default="", alias="ELEVENLABS_API_KEY")
    #: Google Cloud Speech-to-Text v2. Its Chirp 2 is the only major cloud model that lists
    #: Burmese, and the USM family it comes from was built for exactly these languages.
    #: Service-account JSON path, and the project the recognizer lives in.
    google_credentials: str = Field(default="", alias="GOOGLE_APPLICATION_CREDENTIALS")
    google_project: str = Field(default="", alias="GOOGLE_CLOUD_PROJECT")
    google_stt_location: str = Field(default="global", alias="GOOGLE_STT_LOCATION")
    #: SeamlessM4T v2, run locally. Open weights, so it is the one engine whose Burmese can be
    #: measured rather than taken on a vendor's word. Path to the weights, and the interpreter
    #: that has torch — usually a conda env, because the service runs on a different Python.
    seamless_model_dir: str = Field(default="", alias="SEAMLESS_MODEL_DIR")
    seamless_python: str = Field(default="", alias="SEAMLESS_PYTHON")
    #: Paraformer-zh, run here through sherpa-onnx (`vendors.local.Paraformer`): the folder
    #: holding its `model.int8.onnx` and `tokens.txt`. Set, it is Chinese's first engine.
    paraformer_model_dir: str = Field(default="", alias="PARAFORMER_MODEL_DIR")
    #: The CT-Transformer that puts Chinese punctuation into Paraformer's text, which has none —
    #: and a transcript without them is one line per pause, never a sentence. Optional.
    punctuation_model_dir: str = Field(default="", alias="PUNCTUATION_MODEL_DIR")
    #: Silero VAD's `silero_vad.onnx`: set, Paraformer is fed the utterances it finds rather
    #: than the recording cut at its quietest (`vendors.local.UTTERANCE_PAD_MS`). Optional.
    silero_vad_model: str = Field(default="", alias="SILERO_VAD_MODEL")
    #: Qwen3-ASR 0.6B (sherpa-onnx int8): set, it writes the words and Paraformer only times
    #: them (`vendors.local._on_times`). Better words and sentence marks heard from the voice,
    #: for ten times the decoding and about 3.3 GB at the peak — not for a 4 GB server. Optional.
    qwen3_asr_model_dir: str = Field(default="", alias="QWEN3_ASR_MODEL_DIR")
    #: Spleeter's 2-stem int8 models (sherpa-onnx: `vocals.int8.onnx`, `accompaniment.int8.onnx`)
    #: — set, a dubbed upload's voices are taken out of its sound once, so the dub can keep its
    #: music and effects under the voice (`vendors.local.Spleeter`). Off when empty.
    spleeter_model_dir: str = Field(default="", alias="SPLEETER_MODEL_DIR")
    #: Threads a local transcription model decodes each stretch of speech on. More than two
    #: buy little: Qwen writes one token at a time, and on 3 minutes of a drama 2, 4 and 8
    #: threads decoded in 58, 43 and 40 s (19 November).
    asr_threads: int = Field(default=2, ge=1, alias="ASR_THREADS")
    #: Stretches of speech decoded at once, each on its own `ASR_THREADS`, sharing one copy of
    #: the models — so memory does not grow with it, only cores used (this times ASR_THREADS).
    #: Measured on the same 3 minutes: 4 at once on 2 threads each decoded in 29 s against
    #: 58 s for one at a time — twice as fast, word for word the same — and 4 by 4 only 27 s,
    #: for every core an export would want (19 November). 1 decodes one at a time.
    asr_parallel: int = Field(default=4, ge=1, le=16, alias="ASR_PARALLEL")
    #: Gemini on Vertex AI. A different engine from Cloud Speech-to-Text, not a different
    #: endpoint for it: a general audio model asked to transcribe, rather than an ASR model.
    #: Worth measuring separately, because on a low-resource language the two can differ a
    #: lot in both directions. Shares the service account with Cloud STT.
    vertex_model: str = Field(default="gemini-2.5-flash", alias="VERTEX_MODEL")
    vertex_location: str = Field(default="us-central1", alias="VERTEX_LOCATION")

    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")
    #: Generate (explainers, stories, photo to video) is paused: off unless set, so a
    #: server that has not been told otherwise refuses it. The test suite turns it on.
    generate_enabled: bool = Field(default=False, alias="GENERATE_ENABLED")

    #: Gemini, from AI Studio — a plain API key, not the service-account JSON that Cloud
    #: Speech and Vertex need. It is here for translation specifically: on BURMESE-SAN, the
    #: native-speaker-built benchmark, Gemini Flash scores 89.5 on Burmese translation against
    #: 87.5 for Claude Opus 4.1 and 87.5 for GPT-5, and bills per token rather than per
    #: character, which at subtitle volumes is roughly a fourteenth of Cloud Translation.
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    #: An alias rather than a pin, so the model improves without a deploy. Pin it here if a
    #: release ever regresses — the engine logs which version actually answered.
    gemini_model: str = Field(default="gemini-flash-latest", alias="GEMINI_MODEL")
    #: Lyria, for music made to sit under a video — the same key, billed to the same account.
    #: The clip model writes 30 seconds; the export loops it under any length.
    music_model: str = Field(default="lyria-3-clip-preview", alias="MUSIC_MODEL")
    #: Gemini's image model, for pictures drawn from other pictures (with "gemini" in
    #: PROVIDERS_ENABLED). 2.5 Flash costs what Kontext costs; 3.1 Flash keeps faces a little
    #: closer at about twice the price.
    gemini_image_model: str = Field(default="gemini-2.5-flash-image", alias="GEMINI_IMAGE_MODEL")
    #: Speech requests allowed per minute, per model.
    #:
    #: The speech API is quota'd per *request*, not per character, and the free tier allows
    #: ten a minute. A dub is one request per line, so a thirty-six line video is nearly four
    #: minutes of waiting on quota alone — and firing them all at once does not make it
    #: faster, it makes it fail. Configurable because a paid key raises this by orders of
    #: magnitude and there is no way to discover the limit except by being told.
    speech_rpm: int = Field(default=10, alias="SPEECH_RPM")
    #: The writer: plans, scripts, hooks, rewrites, and translation when Gemini is not set.
    #: Sonnet rather than Opus — near the same writing for a fraction of the price, on the call
    #: every video makes.
    planner_model: str = Field(default="claude-sonnet-5-5", alias="PLANNER_MODEL")
    #: The quick judgements: which picture suits a line, which moment to rank first when
    #: Gemini is not set, a post's caption and hashtags. Short answers to narrow questions,
    #: where the cheapest model does as well as the dearest.
    #: Claude for looking facts up on the web. Sonnet: as careful as Opus on a Series fact sheet
    #: (compared on the same topic, 2026-11-05), twice as fast and half the price; Opus digs
    #: deeper — more and more primary sources — if `RESEARCH_MODEL=claude-opus-5-5`.
    research_model: str = Field(default="claude-sonnet-5-5", alias="RESEARCH_MODEL")
    fast_model: str = Field(default="claude-haiku-5-5", alias="FAST_MODEL")

    #: OpenAI, for speech in the languages it reads well — every pack but Burmese lists it
    #: ahead of Gemini. No daily cap, about $0.015 a minute of speech, which is what lets
    #: Narrate and Dub serve more than a handful of videos a day on Gemini's free tier.
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_tts_model: str = Field(default="gpt-4o-mini-tts", alias="OPENAI_TTS_MODEL")
    #: Its speech allowance is hundreds a minute even on the first tier; this only keeps a
    #: forty-line dub from arriving as forty simultaneous requests.
    openai_speech_rpm: int = Field(default=200, alias="OPENAI_SPEECH_RPM")
    #: Microsoft Edge's read-aloud voices (`ai.vendors.edge`): free and keyless, so this is
    #: what turns them on. Off by default — unofficial, no SLA, terms that may not allow
    #: commercial use, and every line sent to Microsoft. On, they are the picker's Free tier,
    #: beside Basic's voices.
    edge_tts_enabled: bool = Field(default=False, alias="EDGE_TTS_ENABLED")
    #: Lines a minute asked of it. Low: it turns an address away with 403s when asked often.
    edge_speech_rpm: int = Field(default=20, alias="EDGE_SPEECH_RPM")
    #: Lumina's own trained voices (`ai.vendors.house`): where their server answers, and the key
    #: it asks for. Unset, they are listed as not running and nothing is sent anywhere.
    house_voice_url: str = Field(default="", alias="HOUSE_VOICE_URL")
    house_voice_key: str = Field(default="", alias="HOUSE_VOICE_KEY")
    #: Who may choose them: account emails, comma-separated, or "*" for everyone. Empty is
    #: nobody — each voice is a real person's, and who may use it is their agreement's to say.
    house_voices_for: str = Field(default="", alias="HOUSE_VOICES_FOR")
    #: OpenAI as a text engine (plans, scripts, translation…), smart and fast. No default on
    #: purpose: a server that has an OpenAI key for speech does not start spending it on text
    #: until someone names the models here.
    openai_model: str = Field(default="", alias="OPENAI_MODEL")
    openai_fast_model: str = Field(default="", alias="OPENAI_FAST_MODEL")
    #: Overrides the language packs' OpenAI transcription model (`whisper-1`, the one OpenAI model
    #: that returns segment timings; the gpt-4o transcribe models return text alone, and
    #: subtitles need to know when each line was said). Unset, the pack's model is used.
    openai_transcribe_model: str = Field(default="", alias="OPENAI_TRANSCRIBE_MODEL")

    #: Which engines, in which order. Comma-separated engine names, e.g. "claude,gemini,openai".
    #: Unset, every task keeps the order it was measured with (see `platform.ai.order`): writing
    #: tries Claude first, translation, ranking and recaps Gemini first, and speech and
    #: transcription follow each language pack. `AI_ORDER` replaces the text
    #: defaults for every task; an `AI_ORDER_<TASK>` replaces one task's order, language packs
    #: included. Unset, `AI_ORDER_RECAP` takes `AI_ORDER_WRITE`, which chose recaps' engine
    #: before they had an order of their own.
    ai_order: str = Field(default="", alias="AI_ORDER")
    ai_order_write: str = Field(default="", alias="AI_ORDER_WRITE")
    ai_order_translate: str = Field(default="", alias="AI_ORDER_TRANSLATE")
    ai_order_rank: str = Field(default="", alias="AI_ORDER_RANK")
    ai_order_recap: str = Field(default="", alias="AI_ORDER_RECAP")
    ai_order_speech: str = Field(default="", alias="AI_ORDER_SPEECH")
    ai_order_transcribe: str = Field(default="", alias="AI_ORDER_TRANSCRIBE")
    #: When a text engine's quota or spend cap is used up, move on to the next engine in the
    #: order — writing, translating, ranking — instead of failing. Off by default: the next
    #: engine may be a paid one, and that is the operator's decision, never a side effect. Each
    #: move is logged (`ai.engine_spent`). See `platform.ai.fallback`.
    ai_fallback: bool = Field(default=False, alias="AI_FALLBACK")
    #: Lines per translation request, and requests in flight at once (`translate.batch_size`,
    #: `translate.lanes`). On a free Gemini key the per-minute limit is what runs out: one
    #: lane sends an episode's requests one after another instead of in bursts of four.
    translate_batch: int = Field(default=40, ge=5, le=300, alias="TRANSLATE_BATCH")
    translate_lanes: int = Field(default=4, ge=1, le=8, alias="TRANSLATE_LANES")
    #: ElevenLabs, for the Standard and Premium voices. Its plans limit how many requests run
    #: at once rather than per minute; spacing a dub's lines this far apart keeps a few in
    #: flight at a time, and a "too many at once" answer is retried after a short wait.
    elevenlabs_rpm: int = Field(default=120, alias="ELEVENLABS_RPM")
    #: How many ElevenLabs requests may be in flight at once, across every dub on this
    #: server. The plans cap concurrency (Creator: 5); going over is refused outright, so a
    #: dub's lines queue for these slots rather than all asking at once. One slot short of
    #: the plan's limit, so a voice preview is never refused behind a dub.
    elevenlabs_concurrency: int = Field(default=4, alias="ELEVENLABS_CONCURRENCY")

    #: Comma-separated. Only consulted in production; development allows any loopback origin.
    cors_allowed_origins: str = Field(default="", alias="CORS_ALLOWED_ORIGINS")

    # ---- OAuth ----
    #
    # Empty means "not configured", and the provider is offered as disabled rather than as a
    # button that fails after a round trip to Google. Register the app with each provider and
    # set the redirect URI to {public_base_url}/auth/oauth/{provider}/callback.
    google_client_id: str = Field(default="", alias="GOOGLE_CLIENT_ID")
    google_client_secret: str = Field(default="", alias="GOOGLE_CLIENT_SECRET")
    github_client_id: str = Field(default="", alias="GITHUB_CLIENT_ID")
    github_client_secret: str = Field(default="", alias="GITHUB_CLIENT_SECRET")
    apple_client_id: str = Field(default="", alias="APPLE_CLIENT_ID")
    #: Apple's "secret" is a short-lived ES256 JWT you generate from your .p8 key, not a
    #: static string. Pre-generate it and rotate it; it expires in at most six months.
    apple_client_secret: str = Field(default="", alias="APPLE_CLIENT_SECRET")

    #: Where this API is reachable from the browser. The redirect URI is built from it, and
    #: it must match what the provider has registered exactly — a trailing slash is a mismatch.
    public_base_url: str = Field(default="http://127.0.0.1:8000", alias="PUBLIC_BASE_URL")
    #: Where to send the browser back to once signed in.
    #:
    #: Must be the port the web app is actually served on — `apps/web/vite.config.ts` pins it
    #: to 5173. This defaulted to 5175, which nothing listens on: in development the browser
    #: sends its own origin and `safe_next` accepts any loopback address, so the mismatch stayed
    #: invisible there and only bit where no `next` is sent, and in production, which accepts
    #: this value and nothing else.
    web_base_url: str = Field(default="http://127.0.0.1:5173", alias="WEB_BASE_URL")

    #: Who may give credits from the Studio's Account page: email addresses, comma-separated.
    #: Empty means nobody — payments are not connected, so this is the team's way to top up a
    #: creator by hand, and an address only counts once it signs in with its own password or
    #: provider.
    admin_emails: str = Field(default="", alias="LUMINA_ADMIN_EMAILS")

    stripe_secret_key: str = Field(default="", alias="STRIPE_SECRET_KEY")
    stripe_webhook_secret: str = Field(default="", alias="STRIPE_WEBHOOK_SECRET")

    @model_validator(mode="after")
    def _production_needs_a_real_secret(self) -> Settings:
        """Refuse to start rather than sign tokens with a key anyone can read.

        Checked at import, not at first use: a deployment that would mint forgeable sessions
        should fail on the way up, where someone is watching, not on the first sign-in.
        """
        if self.env != "production":
            return self
        if self.secret_key == DEV_SECRET:
            raise ValueError(
                "LUMINA_SECRET_KEY is still the development default; "
                "generate one with `python -c 'import secrets; print(secrets.token_urlsafe(48))'`"
            )
        if len(self.secret_key.encode()) < MIN_SECRET_BYTES:
            raise ValueError(
                f"LUMINA_SECRET_KEY must be at least {MIN_SECRET_BYTES} bytes "
                f"(RFC 7518 §3.2); got {len(self.secret_key.encode())}"
            )
        return self

    @property
    def providers(self) -> list[str]:
        return [p.strip() for p in self.providers_enabled.split(",") if p.strip()]

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    def oauth_credentials(self, provider: str) -> tuple[str, str]:
        """(client_id, client_secret) for a provider, or empty strings if unconfigured."""
        pairs = {
            "google": (self.google_client_id, self.google_client_secret),
            "github": (self.github_client_id, self.github_client_secret),
            "apple": (self.apple_client_id, self.apple_client_secret),
        }
        return pairs.get(provider, ("", ""))

    def is_admin(self, email: str) -> bool:
        wanted = {e.strip().lower() for e in self.admin_emails.split(",") if e.strip()}
        return email.strip().lower() in wanted

    @property
    def is_production(self) -> bool:
        return self.env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
