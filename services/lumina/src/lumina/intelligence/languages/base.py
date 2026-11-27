"""The language pack boundary.

INVARIANT 1: no language branching outside this package. If you find `if lang == "..."` in a
worker, planner, or renderer, the abstraction has leaked and review should fail.

Notes that will bite later if ignored:
  - `tokenize` returns UNITS, not words. Granularity differs enormously by script.
  - `typography.cps` is per-language. Reading speed varies by ~3x. Never hardcode a caption
    duration anywhere else in the codebase.
  - Line breaking needs an override hook; ICU alone will not give good caption aesthetics
    for every script.
  - Some fonts are 5-20MB. Load lazily, per pack, never bundled.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal, Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class Unit:
    """One highlightable caption unit. A word in English, a syllable cluster in Burmese,
    a character in Chinese. The caption animator highlights units, never characters."""

    text: str
    start: int  # index into the normalized source string
    end: int


@dataclass(frozen=True, slots=True)
class WordTiming:
    unit: Unit
    start_ms: int
    end_ms: int


@dataclass(frozen=True, slots=True)
class Typography:
    #: CSS font stack, most specific first. Must include a script-appropriate Noto fallback.
    font_stack: tuple[str, ...]
    #: Web font files to lazy-load when this pack activates. Never bundled into the app.
    webfonts: tuple[str, ...]
    #: Characters per second a reader of this language comfortably sustains. Drives caption
    #: duration. Varies by ~3x across languages — this is why it lives here.
    cps: float
    #: What ends a sentence in this script.
    #:
    #: Here because it is not universal and getting it wrong is invisible in a language you do
    #: not read: Burmese ends sentences with ။ and uses ၊ as a comma, and a splitter that only
    #: knows "." treats a whole Burmese paragraph as one sentence. Used to break a pasted
    #: script into lines someone can say — see `split_sentences`.
    sentence_enders: tuple[str, ...] = (".", "!", "?", "…")
    #: Complex scripts with stacked marks need more room and no tight tracking.
    line_height: float = 1.4
    letter_spacing_em: float = 0.0
    #: Scripts with no uppercase must never be rendered through text-transform.
    has_case: bool = True
    #: The Unicode ranges this language is written in.
    #:
    #: Here so that a translation can be *checked* rather than trusted. A model translating
    #: into a low-resource language sometimes stops part way and emits the source verbatim —
    #: SeamlessM4T returns Japanese-into-Burmese output that is 22% raw kana — and the result
    #: is fluent-looking, correctly timed, and completely wrong to anyone who reads the target.
    #: Nobody on the team who does not read Burmese would catch it. A codepoint range does.
    #:
    #: Latin is excluded deliberately: a kept technical term, a product name or a number is
    #: not leakage, and every script here admits them.
    script: tuple[tuple[int, int], ...] = ((0x0041, 0x024F),)
    #: Whether the first family must actually be shipped. True for scripts with no acceptable
    #: fallback: a box with no Myanmar face does not fail, it draws identical empty rectangles.
    #: `execution.compose.fonts` reads this to decide what `make fonts` fetches and what it
    #: refuses to render without — so a new pack declares its own dependency here rather than
    #: needing a matching entry added somewhere else.
    bundled: bool = False
    #: The serif version of this script, most specific first — the face a text layer set in
    #: "Serif" is drawn with. Always fetched by `make fonts` (there is no system serif worth
    #: falling back to on a render box), so its head must be a `fonts.CATALOGUE` family.
    serif_stack: tuple[str, ...] = ("Noto Serif", "serif")
    #: Whether rendered units are separated by a space. False for the scripts that write
    #: continuously — Burmese, Thai, Lao, Khmer, Japanese, Chinese. The caption renderer
    #: highlights one unit at a time, and joining those units with spaces in a script that has
    #: none inserts word breaks the language does not have. This is the difference between a
    #: caption and a misspelling, so it lives here rather than in the renderer.
    space_between_units: bool = True
    #: How many characters fit on one subtitle line before a reader has to work for it — the
    #: per-language figure subtitling guidelines give (42 for Latin scripts, 16 for Chinese,
    #: 13 for Japanese). A heard line is cut so it fits on two. Counted without combining
    #: marks, so a Burmese or Thai syllable built from stacked marks counts as what is seen.
    line_chars: int = 42
    #: How far to move the words down (em) so their ink sits in the middle of the line box —
    #: and so in the middle of a caption's plate. A face's box is centred on its declared
    #: ascent and descent, not on where its letters are: Noto Serif Myanmar reserves as much
    #: room under the baseline as over it, so a Burmese line in a "Clean line" plate sat
    #: 0.28em high with an empty band beneath it. Measured in Chromium with `measureText` on
    #: a typical line of the script (ink centre minus box centre); negative moves up.
    ink_shift: float = 0.0
    #: The same for the serif face, which is a different font with different metrics.
    serif_ink_shift: float = 0.0
    #: How wide a character of the script is drawn, on average, in em — what decides how many
    #: fit on one row of a caption at a given size (`captions.row_chars`). `line_chars` is a
    #: reading norm, not a width: a row of 30 Burmese characters is twice as wide as the
    #: caption box at the default size, so "one row" wrapped onto two. Measured in Chromium on
    #: typical lines (spaces counted, marks not), the widest of every caption style in either
    #: typeface: 0.53 for mixed-case Latin, 1.01 Burmese, 1.0 Chinese and Japanese, 0.8
    #: Korean, 0.58 Thai.
    row_em: float = 0.54


@dataclass(frozen=True, slots=True)
class ASRConfig:
    #: Which model each engine should use for this language, keyed by engine name.
    #:
    #: Per engine rather than one `model_id`, because a language that ranks several engines
    #: has several answers and they are not interchangeable: Burmese wants `scribe_v1` from
    #: Scribe and `chirp_2` from Google — Chirp *3* is newer and does not cover Burmese — and
    #: handing either string to the other engine is nonsense. A single field made that a
    #: latent bug: `LocalWhisper` loaded whatever the preferred engine's model happened to be
    #: and failed with "invalid model size 'scribe_v1'".
    models: dict[str, str]
    #: Passed through to the decoder. Vendor-neutral keys only, except the locale each
    #: vendor wants for this language, which is a fact about the language rather than a knob.
    decode: dict[str, str] = field(default_factory=dict)
    #: Which engine reads this language acceptably, best first.
    #:
    #: A property of the language, not of the deployment, and therefore here rather than in a
    #: lookup table beside the adapters — a `dict[language, engine]` in the execution layer is
    #: precisely the branching invariant 1 exists to stop.
    #:
    #: It matters because the spread is enormous. Whisper is at or near the state of the art
    #: for English, Chinese, Japanese and Korean, and on Burmese the published numbers put it
    #: past 80% word error — worse than useless, because it returns fluent-looking sentences
    #: rather than failing. Burmese therefore names an engine that has actually been measured
    #: on it, and falls back to nothing rather than to a plausible lie.
    engines: tuple[str, ...] = ("whisper",)


@dataclass(frozen=True, slots=True)
class Voice:
    """One voice a creator can pick, described the way a person would describe it.

    `id` is the vendor's name for it. Everything else exists because "Sulafat" tells a
    creator nothing: they are choosing how their video will sound, and the only honest way to
    present that is a word for the character of it plus a button that plays it.
    """

    id: str
    #: A word for how it sounds — "Warm", "Firm". Not a name.
    character: str
    #: Whether it is a female or a male voice — the engine's own description of it. The first
    #: thing a creator asks of a dub is whether it matches the person on screen, and the
    #: character word alone cannot answer that.
    gender: Literal["female", "male"] | None = None
    #: The voice's own name, where it has one a person would use — ElevenLabs's voices are
    #: people ("Moe Moe", "Zayar"); Gemini's and OpenAI's are only vendor ids.
    name: str = ""


#: The voices offered when a pack does not name its own.
#:
#: Shared rather than per-language because the engine's voices are not per-language: the same
#: voice reads Burmese, Japanese and English, taking its accent from the text it is given. A
#: pack overrides this only if some voice is genuinely wrong for its language.
#:
#: Gemini's prebuilt voices, with the gender and the word for each that Google's own voice
#: catalogue gives (`GET /v1beta/voices`, 2 November). The first six are the ones offered
#: before then, in their old order: a voice is carried to another engine as the n-th of its
#: gender (`speak.speaker`), so the order of those six is what keeps every project made since
#: on the voice it had. Twenty-nine of the thirty: Pulcherrima is neither female nor male in
#: Google's catalogue, and every voice offered is one or the other, so a dub can match the
#: person on screen.
DEFAULT_VOICES: tuple[Voice, ...] = (
    Voice("Kore", "Firm", "female"),
    Voice("Puck", "Upbeat", "male"),
    Voice("Charon", "Informative", "male"),
    Voice("Aoede", "Breezy", "female"),
    Voice("Sulafat", "Warm", "female"),
    Voice("Achird", "Friendly", "male"),
    Voice("Zephyr", "Bright", "female"),
    Voice("Leda", "Youthful", "female"),
    Voice("Callirrhoe", "Easy-going", "female"),
    Voice("Autonoe", "Enthusiastic", "female"),
    Voice("Despina", "Smooth", "female"),
    Voice("Erinome", "Clear", "female"),
    Voice("Laomedeia", "Upbeat", "female"),
    Voice("Achernar", "Soft", "female"),
    Voice("Gacrux", "Mature", "female"),
    Voice("Vindemiatrix", "Gentle", "female"),
    Voice("Fenrir", "Excitable", "male"),
    Voice("Orus", "Firm", "male"),
    Voice("Enceladus", "Breathy", "male"),
    Voice("Iapetus", "Clear", "male"),
    Voice("Umbriel", "Easy-going", "male"),
    Voice("Algieba", "Smooth", "male"),
    Voice("Algenib", "Gravelly", "male"),
    Voice("Rasalgethi", "Measured", "male"),
    Voice("Alnilam", "Commanding", "male"),
    Voice("Schedar", "Even", "male"),
    Voice("Zubenelgenubi", "Casual", "male"),
    Voice("Sadachbia", "Lively", "male"),
    Voice("Sadaltager", "Knowledgeable", "male"),
)


#: OpenAI's voices, each matched to a Gemini voice of the same gender by its place among them
#: — the first three female and three male in their old order — so a project made with a
#: Gemini voice keeps a voice of the same kind when its language moves to OpenAI
#: (`speak.speaker`). All thirteen `gpt-4o-mini-tts` speaks. OpenAI gives no genders; the
#: seven added on 2 November were placed by measuring each voice's pitch (sage 192 Hz and marin
#: 175 Hz female; cedar, verse, ballad, fable and alloy 101-147 Hz male — alloy, once called
#: neutral, measured male). OpenAI recommends marin and cedar for quality.
OPENAI_VOICES: tuple[Voice, ...] = (
    Voice("coral", "Warm", "female"),
    Voice("nova", "Bright", "female"),
    Voice("shimmer", "Soft", "female"),
    Voice("marin", "Natural", "female"),
    Voice("sage", "Gentle", "female"),
    Voice("ash", "Firm", "male"),
    Voice("echo", "Calm", "male"),
    Voice("onyx", "Deep", "male"),
    Voice("cedar", "Natural", "male"),
    Voice("verse", "Expressive", "male"),
    Voice("ballad", "Soft-spoken", "male"),
    Voice("fable", "Storyteller", "male"),
    Voice("alloy", "Balanced", "male"),
)


#: ElevenLabs voices for the Standard and Premium qualities (`domain.voice`), by voice id.
#:
#: Its own voices, from its default set, which are not per-language: Eleven v4 reads seventy
#: languages in any of them, taking the accent from the text. Four female and four male, so
#: a dub can match whoever is on screen. A pack overrides this when native speakers exist —
#: Burmese does, from the ElevenLabs voice library.
ELEVEN_VOICES: tuple[Voice, ...] = (
    Voice("EXAVITQu4vr4xnSDxMaL", "Confident", "female", "Sarah"),
    Voice("cgSgspJ2msm6clMCkdW9", "Bright, warm", "female", "Jessica"),
    Voice("Xb7hH8MSUJpSbSDYk0k2", "Clear educator", "female", "Alice"),
    Voice("FGY2WhTYpPnrIDTdsKH5", "Enthusiastic", "female", "Laura"),
    Voice("TX3LPaxmHKxFdv7VOQHJ", "Energetic creator", "male", "Liam"),
    Voice("nPczCjzI2devNBz1zQrb", "Deep, comforting", "male", "Brian"),
    Voice("JBFqnCBsd6RMkjVDRZzb", "Warm storyteller", "male", "George"),
    Voice("iP95p4xoKVk53GoZ742B", "Down-to-earth", "male", "Chris"),
)


#: Microsoft Edge's multilingual voices (`ai.vendors.edge`): they read most languages, taking
#: the accent from the text, as Gemini's do. The four the service describes for conversation,
#: two female and then two male. A pack with Edge voices native to it puts those first.
EDGE_MULTILINGUAL: tuple[Voice, ...] = (
    Voice("en-US-AvaMultilingualNeural", "Expressive", "female", "Ava"),
    Voice("en-US-EmmaMultilingualNeural", "Cheerful", "female", "Emma"),
    Voice("en-US-AndrewMultilingualNeural", "Warm", "male", "Andrew"),
    Voice("en-US-BrianMultilingualNeural", "Casual", "male", "Brian"),
)


#: The voices each engine offers when a pack does not name its own, by engine name.
ENGINE_VOICES: Mapping[str, tuple[Voice, ...]] = MappingProxyType(
    {
        "gemini": DEFAULT_VOICES,
        "openai": OPENAI_VOICES,
        "eleven": ELEVEN_VOICES,
        "edge": EDGE_MULTILINGUAL,
    }
)


@dataclass(frozen=True, slots=True)
class TTSConfig:
    """How this language is spoken aloud.

    The sample sentence is the part that has to be here. A voice picker that previews every
    voice reading the same English line is not a preview of anything a Burmese creator is
    about to hear — the accent, the pacing and the stacking of the script are exactly what
    they are trying to judge. So each pack supplies a sentence in its own language, and
    picking a voice plays that.
    """

    #: Which model each engine uses for this language, keyed by engine name.
    models: dict[str, str] = field(default_factory=dict)
    #: Models to fall back to, in order, when the one above will not serve.
    #:
    #: Quota is counted per *model*, so a second model is a second allowance and not merely a
    #: retry — an exhausted primary does not mean an exhausted key. Which alternates are
    #: usable is a fact about the language, which is why the list lives here: measured on
    #: Burmese, `gemini-2.5-pro-preview-tts` speaks it correctly and
    #: `gemini-2.5-flash-preview-tts` returns a refusal with no audio at all.
    alternates: tuple[str, ...] = ()
    #: What the preview says. One short, ordinary sentence in this language.
    sample: str = ""
    #: Each speech engine's voices for this language, by the engine's name (`ai.registry`).
    #: The Basic engine speaking offers its own; a Standard or Premium engine with none here
    #: offers none for this language.
    voices: Mapping[str, tuple[Voice, ...]] = field(default_factory=lambda: dict(ENGINE_VOICES))
    #: Which engines may speak this language's Basic voices, best first. The first one this
    #: server has a key for is the one used, and its voices are the ones offered. Burmese
    #: lists Gemini alone: it is the only engine measured to read it correctly.
    engines: tuple[str, ...] = ("gemini",)
    #: Whether any engine here has been confirmed to speak this language. False means the
    #: picker offers nothing rather than offering voices that will read it as gibberish.
    speakable: bool = False
    #: Characters a second a voice says this language at its natural pace, spaces left out —
    #: measured, never guessed: what a line spoken in a dub is written to fit
    #: (`translate.speakable`). None where nobody has measured it, and then lines are given
    #: their time but no length.
    cps: float | None = None


@dataclass(frozen=True, slots=True)
class PromptProfile:
    """Planner prompting for this language. Part of the CACHED prefix of the planner call —
    keep it byte-stable, or every plan pays full input price."""

    system_suffix: str
    hook_patterns: tuple[str, ...]
    examples: tuple[str, ...] = ()
    #: The same register for translation, without the brevity `system_suffix` asks for. A
    #: translation is not written to fit: it says what the line says, and the lines that run
    #: long are shortened afterwards against their own timing (`translate.condense`). Told to
    #: keep every sentence short with no timing to go on, the model trimmed every line — and
    #: a dub, said 1.6x faster than read, came out too short for its voice (2 November).
    #: Empty means `system_suffix`.
    translation_suffix: str = ""

    @property
    def for_translation(self) -> str:
        return self.translation_suffix or self.system_suffix


@runtime_checkable
class LanguagePack(Protocol):
    code: str  # BCP-47
    #: What speakers call it, in their own script. A Burmese creator scanning a picker is
    #: looking for "မြန်မာ". Lives on the pack so adding a language is one file.
    endonym: str
    #: The English name, for a creator choosing a language they cannot read.
    english_name: str
    typography: Typography
    asr: ASRConfig
    tts: TTSConfig
    llm_profile: PromptProfile

    def normalize(self, text: str) -> str:
        """Encoding and variant folding. For Burmese this is Zawgyi->Unicode detection and
        conversion; for Arabic, presentation-form folding. Everything downstream assumes
        normalized text."""
        ...

    def tokenize(self, text: str) -> list[Unit]:
        """Split into highlightable units. NOT words."""
        ...

    def linebreak(self, text: str, width: int) -> list[str]:
        """Break into caption lines of at most `width` display columns."""
        ...

    def align(self, audio_path: str, text: str) -> list[WordTiming]:
        """Forced alignment against known text. NOT transcription — the voiceover is TTS,
        so the exact script is already known and re-transcribing it only adds error."""
        ...

    def caption_duration_ms(self, text: str) -> int:
        """Fallback duration when alignment is unavailable. Derived from `typography.cps`."""
        ...


def split_sentences(text: str, pack: LanguagePack) -> list[str]:
    """A written script, broken into lines someone can say.

    Deterministic on purpose. A model asked to split a script will also improve it — reorder a
    clause, tighten a phrase, fix what it thinks is a mistake — and on this lane the words are
    the creator's, not ours. Splitting is arithmetic; rewriting is a decision nobody asked for.

    The creator's own line breaks win. Someone who wrote a script in short lines has already
    said where the beats are, and a splitter that reflows their paragraph is overruling them;
    only runs that are still long get broken again at sentence ends.
    """
    out: list[str] = []
    for block in (b.strip() for b in text.splitlines()):
        if not block:
            continue
        out.extend(_by_sentence(block, pack))
    return out


def _by_sentence(block: str, pack: LanguagePack) -> list[str]:
    """One paragraph, cut after each sentence ender, keeping the ender on its sentence."""
    lines: list[str] = []
    current = ""
    for char in block:
        current += char
        if char in pack.typography.sentence_enders:
            if current.strip():
                lines.append(current.strip())
            current = ""
    if current.strip():
        lines.append(current.strip())
    return lines
