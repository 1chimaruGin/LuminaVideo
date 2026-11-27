"""Burmese language pack.

Pack #2, and the reason the boundary exists. Every NOT-UNIVERSAL note in `en.py` is a real
problem here:

  - **No spaces between words.** Burmese is written continuously; the space, where it appears
    at all, is a phrase break closer to a comma. So the highlightable unit is the *syllable*,
    found by rule rather than by splitting on whitespace, and units are re-joined with nothing
    between them. Joining them with spaces would render text no Burmese reader would accept.
  - **No case.** Nothing may be put through `text-transform`, and no layout may lean on an
    uppercase eyebrow.
  - **Stacked marks.** Medials, the subscript consonant (္), tone marks and the asat (်) stack
    above and below the base. The line box has to be taller than a Latin one or the marks are
    clipped, and tracking must stay at zero or the stack visibly detaches.
  - **Two encodings in the wild.** Zawgyi is not Unicode but occupies the same code points, so
    a Zawgyi string renders as plausible-looking nonsense in a Unicode font. `normalize` is
    where that has to be caught.

Syllable segmentation follows the well-established `sylbreak` rule (Ye Kyaw Thu): a break goes
before any consonant that is not itself subscripted and is not carrying a stacking mark. It is
a syllable breaker, not a word segmenter — Burmese word segmentation needs a dictionary and a
model. For captions that is the right granularity anyway: the highlight should move a syllable
at a time, which is roughly how the language is spoken.
"""

from __future__ import annotations

import re
from itertools import pairwise

from lumina.intelligence.languages.base import (
    EDGE_MULTILINGUAL,
    ELEVEN_VOICES,
    ENGINE_VOICES,
    ASRConfig,
    PromptProfile,
    TTSConfig,
    Typography,
    Unit,
    Voice,
    WordTiming,
)

#: The Burmese block's base consonants, က (U+1000) through အ (U+1021).
_CONSONANT = "က-အ"
#: Subscript marker (္). The consonant after it is stacked beneath, not a new syllable.
_STACK = "္"
#: Asat (်). Kills the inherent vowel; the consonant it follows is not a new syllable either.
_ASAT = "်"
#: Independent vowels, digits, and the section marks — each stands alone.
_STANDALONE = "ဣ-ဧဩဪဿ၀-၉၊-၏"

#: A break goes *before* each of these: a base consonant not preceded by the stack marker and
#: not followed by one, or any standalone character, or a run of non-Burmese text.
#:
#: A consonant closed by an asat is the end of the syllable before it, not a new one — and the
#: asat may come after a dot below: "င့်" is typed both ways round, and with the dot first it
#: was read as a syllable of its own, so "စောင့်" lit up as "စော" and "င့်".
_BREAK = re.compile(
    rf"(?<!{_STACK})[{_CONSONANT}](?![{_STACK}{_ASAT}]|\u1037{_ASAT})|[{_STANDALONE}]|[A-Za-z0-9]+"
)

_WS = re.compile(r"\s+")

#: Burmese typed in the order it is *seen* rather than the order Unicode stores it.
#:
#: The vowel sign "ေ" and the medial "ြ" are drawn to the left of their consonant, and many
#: keyboards have the writer type them first. Stored that way, the text is not well-formed
#: Unicode: the browser in the editor drew it acceptably, but a caption is split into
#: syllables to light one at a time, and a leading "ေ" became a syllable of its own — drawn
#: apart from its consonant, in front of the line, in every exported video.
#:
#: Each rule fires only where the mark cannot legally stand — "ေ" or "ြ" with no consonant or
#: medial before it — so well-formed text is never touched.
_BASE = "\u1000-\u102a\u103f\u104e"
_EARLY_E = re.compile(
    f"(?<![{_BASE}\u103b-\u103e])\u1031(\u103c?)([{_BASE}](?:\u1039[\u1000-\u1021])?)([\u103b-\u103e]*)"
)
_EARLY_RA = re.compile(f"(?<![{_BASE}])\u103c([{_BASE}](?:\u1039[\u1000-\u1021])?)")
#: Anusvara "ံ" belongs after a lower vowel "ု"/"ူ", not before it.
_EARLY_ANUSVARA = re.compile("\u1036([\u102f\u1030])")


def _storage_order(text: str) -> str:
    """Burmese put into Unicode's storage order, where it was typed in visual order."""
    #: "ြ" then the consonant: the consonant first. Before "ေ", which may carry one.
    text = _EARLY_RA.sub(lambda m: m.group(1) + "\u103c", text)
    #: "ေ" (and a "ြ" typed with it) then the consonant: consonant, medials in order, then "ေ".
    text = _EARLY_E.sub(
        lambda m: m.group(2) + "".join(sorted(m.group(1) + m.group(3))) + "\u1031", text
    )
    return _EARLY_ANUSVARA.sub(lambda m: m.group(1) + "\u1036", text)


#: Code points Zawgyi uses that Unicode Burmese never does. Zawgyi stores the medials and the
#: stacked forms as separate glyphs in the range reserved for extensions, so their presence is
#: near-conclusive. Detection only: converting requires a full transliteration table, and
#: guessing wrong corrupts text that was fine.
_ZAWGYI_ONLY = frozenset("ၠၡၢၣၤၥၦၧၨၩၪ")


class ZawgyiTextError(ValueError):
    """The text is Zawgyi, not Unicode.

    Refused rather than rendered: Zawgyi and Unicode share code points, so this text will draw
    as fluent-looking nonsense in any Unicode font — the kind of failure that survives review
    by anyone who does not read Burmese, which is the worst kind to ship.
    """


class BurmesePack:
    code = "my"
    endonym = "မြန်မာ"
    english_name = "Burmese"

    typography = Typography(
        # Padauk and Myanmar Text are the two faces most likely to be already installed;
        # Noto is what the render pool actually ships.
        font_stack=("Noto Sans Myanmar", "Padauk", "Myanmar Text", "sans-serif"),
        serif_stack=("Noto Serif Myanmar", "serif"),
        webfonts=("noto-sans-myanmar-400.woff2", "noto-sans-myanmar-600.woff2"),
        # Slower than English per *character*: a Burmese character carries more of a syllable,
        # and the stacked forms take longer to resolve visually. A caption timed at English
        # speed is gone before it has been read.
        #
        # 10, from a Burmese reader: ten syllables in a second read comfortably. Reading time
        # counts about one unit per syllable (`timing.reading_units` drops the letter an asat
        # closes); at 9 per counted letter, which ran half as long again as the syllables,
        # 290 of a drama's 526 lines were flagged too fast and 82 are now.
        #
        # 12, not 10: comfortable is not the limit. A drama translated in full, each line
        # already timed from the silence before it to the silence after, read at 7.5 a second
        # in the middle and 11 in its fastest tenth; at 10, 42 of its 296 lines were flagged
        # with no time left to give them (27 November). At 12 — 13 with `timing.TOLERANCE` —
        # 8 are, the ones a reader would truly struggle with.
        sentence_enders=("။", "!", "?"),
        cps=12.0,
        # Marks stack both above and below the base. At English line-height they collide with
        # the line above.
        line_height=1.75,
        # Any tracking at all visibly detaches the stacked marks from their base.
        letter_spacing_em=0.0,
        has_case=False,
        space_between_units=False,
        #: No published subtitling guideline gives a Burmese figure. A starting point, set
        #: from what fits a vertical caption, to be replaced by a measured one.
        line_chars=30,
        ink_shift=0.005,
        serif_ink_shift=0.285,
        row_em=1.02,
        bundled=True,
        script=((0x1000, 0x109F), (0xA9E0, 0xA9FF), (0xAA60, 0xAA7F)),
    )

    #: Two candidates, and no Whisper.
    #:
    #: Whisper is excluded outright: its Burmese error rate is bad enough that it does not
    #: fail, it returns confident, fluent, wrong Burmese — the worst outcome for a subtitle
    #: nobody in the room can check.
    #:
    #: Which of the other two is better is an open question and deliberately not settled here
    #: by reading vendor pages. Published figures are not comparable: Burmese has no word
    #: boundaries, so Whisper and FLEURS both report *character* error rate for it while the
    #: academic Burmese literature reports word error rate after a segmentation step of its
    #: own — numbers that look like they belong on the same axis and do not. Google's Chirp 2
    #: is the only major cloud model that lists Burmese and descends from USM, which was built
    #: for the long tail; Scribe claims the better number on FLEURS. `scripts/asr_bench.py`
    #: settles it on real audio, which is the only thing that can.
    asr = ASRConfig(
        models={
            "gemini": "gemini-3.5-transcribe",
            "scribe": "scribe_v1",
            "seamless": "seamless-m4t-v2-large",
            "google": "chirp_2",
            "vertex": "gemini-2.5-flash",
        },
        decode={"language": "my", "google": "my-MM"},
        engines=("scribe", "gemini", "google", "vertex", "seamless"),
    )

    tts = TTSConfig(
        #: 3.8 Flash for Basic: half the price of 3.1 a minute of speech, and judged by ear
        #: on Burmese against it. 3.8 Flash-Lite is cheaper again and was not good enough.
        models={"gemini": "gemini-3.8-flash-tts"},
        alternates=("gemini-3.1-flash-tts-preview", "gemini-2.5-pro-preview-tts"),
        sample="ဒီအသံက သင့်ဗီဒီယိုထဲက စာကြောင်းတစ်ကြောင်းကို ဒီလိုဖတ်ပါတယ်။",
        speakable=True,
        #: The median over a 76-line drama dub in an ElevenLabs voice: 12.0, the middle 80%
        #: between 8.7 and 14.3 (23 November). Its Burmese, translated with no length to
        #: keep to, came out needing up to 1.8x to fit — 20 of its 76 lines past 1.2x.
        cps=12.0,
        voices={
            **ENGINE_VOICES,
            #: Native Burmese speakers from the ElevenLabs voice library first — the only
            #: Burmese voices there, nine of them male — then its multilingual voices, which v4
            #: reads Burmese in with the accent the text gives them. Without those a female
            #: dub had one voice, Moe Moe (2 November). Native first in each gender, so the
            #: picker's first choice is still a Burmese speaker.
            "eleven": (
                Voice("ClAtsC1ukzT6U0XgCO4c", "Warm, proud", "female", "Moe Moe"),
                *(v for v in ELEVEN_VOICES if v.gender == "female"),
                Voice("M9ZxXsceMdJnjsiiIWd0", "Calm storyteller", "male", "Zayar"),
                Voice("tGgbDq1Z0OkBbTkRRJju", "Friendly, casual", "male", "Kyaw"),
                Voice("mnph4rMdwrTVnPxDFk4A", "Calm explainer", "male", "Ye Min"),
                Voice("Q7VG1YUIZNRR2EWjlodt", "Bright narrator", "male", "Kaung"),
                Voice("XO3R2KQbkzy4QzhHYvH2", "Cheerful creator", "male", "Nanda"),
                Voice("D623VvC8Lc4OWsMsyG2A", "Playful creator", "male", "Thura"),
                Voice("SJln1elQbixPrcJtbY6L", "Confident", "male", "Aung"),
                Voice("PEyJFwiwCKyMokfpa6LJ", "Upbeat", "male", "Zin Ko"),
                Voice("FzT1SPFNDDIoBDwgjXxI", "Patient, calm", "male", "Htet"),
                *(v for v in ELEVEN_VOICES if v.gender == "male"),
            ),
            #: Edge's two Burmese voices, then its multilingual ones — female before male, the
            #: native voice first in each, so the Free tier's first choice is a Burmese speaker.
            #: Said at 13.7 and 15.4 characters a second on the repo's samples (2 November).
            "edge": (
                Voice("my-MM-NilarNeural", "Friendly", "female", "Nilar"),
                *(v for v in EDGE_MULTILINGUAL if v.gender == "female"),
                Voice("my-MM-ThihaNeural", "Friendly", "male", "Thiha"),
                *(v for v in EDGE_MULTILINGUAL if v.gender == "male"),
            ),
        },
    )

    llm_profile = PromptProfile(
        system_suffix=(
            "Write in natural spoken Burmese (မြန်မာ). Use Unicode, never Zawgyi. Keep "
            "sentences short — a caption line is on screen for about two seconds. Do not "
            "transliterate English words that have ordinary Burmese equivalents."
        ),
        #: The register a Burmese reader hears as a person talking. Burmese marks who speaks to
        #: whom in every sentence — the pronoun, the address term, the ending — and a
        #: translation that ignores it reads as a textbook. Written down from a hand
        #: translation of two drama episodes that read far better than the engine's
        #: (19 November): the difference was these choices, not the vocabulary.
        translation_suffix=(
            "Write in natural spoken Burmese (မြန်မာ). Use Unicode, never Zawgyi. Do not "
            "transliterate English words that have ordinary Burmese equivalents.\n"
            "Choose pronouns and endings by who is speaking to whom, as Burmese speakers do. "
            "A woman says ကျွန်မ and calls her husband or a man her age ရှင်. A man speaking "
            "roughly, or to someone below him or close to him, says ငါ and မင်း; speaking "
            "politely, ကျွန်တော် and ခင်ဗျား. Keep each person's choice the same throughout.\n"
            "Address people by the kinship terms Burmese uses — ဦးလေး, အဒေါ်, အစ်ကို, မမ, "
            "ညီမလေး, သမီး, အမေ — not a transliterated title or form of address.\n"
            "Use the sentence endings that carry tone in speech (နော်, ပေါ့, လေ, ကိုး, ဗျ, "
            "ရှင့်) where the source's tone calls for them.\n"
            "A question ends as a Burmese question does — လား when it asks yes or no, လဲ "
            "when it has a question word (ဘာ, ဘယ်, ဘယ်လို, ဘာလို့) — even when the source "
            "line ends in 。: 还没抹完。 asked of someone still at it is "
            "လိမ်းလို့ မပြီးသေးဘူးလား။, not a statement.\n"
            "Coarse or swaggering speech stays coarse: 老子 is a man talking himself up, "
            "said with ငါ, never 'father'.\n"
            "Translate he and she by who is meant, not by the transcript's character: "
            "transcripts of Chinese often write 他 for a woman. Use သူမ for a woman and သူ "
            "for a man.\n"
            "Write people's names in Myanmar script, as they sound — 顾淮安 ဂူဟွိုင်းအန်း, "
            "小沈 ရှောင်ရှန် — never in Latin letters or Chinese characters.\n"
            "Write as people talk, not as books are written: spoken endings (တယ်, မယ်, ပြီ, "
            "ဘူး), never the literary ones (သည်, မည်, ၏, ၍).\n"
            "Someone older or senior speaking warmly to a young woman calls her ညီမ or ညီမလေး "
            "and says ကျွန်မ or အမ; a junior soldier to an officer says ကျွန်တော် and ပါ, and "
            "calls him by rank."
        ),
        hook_patterns=(
            "Open with the consequence, then explain how it happened.",
            "Ask the question the viewer already has.",
            "Name the number that makes it matter.",
        ),
    )

    def normalize(self, text: str) -> str:
        """Fold whitespace, and refuse Zawgyi rather than mangling it."""
        if _ZAWGYI_ONLY & set(text):
            raise ZawgyiTextError(
                "that text is encoded in Zawgyi rather than Unicode. Converting it "
                "automatically risks corrupting it — please re-save it as Unicode Burmese."
            )
        return _storage_order(_WS.sub(" ", text).strip())

    def tokenize(self, text: str) -> list[Unit]:
        """Split into syllables — the unit the caption highlight moves by."""
        units: list[Unit] = []
        starts = [m.start() for m in _BREAK.finditer(text)]
        if not starts:
            stripped = text.strip()
            return [Unit(text=stripped, start=0, end=len(text))] if stripped else []

        # Anything before the first break — a leading mark, or stray punctuation — belongs to
        # the first syllable rather than being dropped.
        bounds = [0, *(s for s in starts if s > 0), len(text)]
        for a, b in pairwise(bounds):
            piece = text[a:b]
            if piece.strip():
                units.append(Unit(text=piece, start=a, end=b))
        return units

    def linebreak(self, text: str, width: int) -> list[str]:
        """Break at syllable boundaries.

        Proper Burmese line breaking is at word boundaries and needs a dictionary. Breaking at
        syllables is what every Burmese-capable browser does without one, and for a two-line
        caption it is not visibly wrong.
        """
        units = self.tokenize(text)
        if not units:
            return []
        lines: list[str] = []
        current = ""
        for u in units:
            if current and len(current) + len(u.text) > width:
                lines.append(current.strip())
                current = u.text
            else:
                current += u.text
        if current.strip():
            lines.append(current.strip())
        return lines

    def align(self, audio_path: str, text: str) -> list[WordTiming]:
        raise NotImplementedError("forced alignment lands with the cpu-render pool")

    def caption_duration_ms(self, text: str) -> int:
        chars = len(self.normalize(text))
        return max(900, round(chars / self.typography.cps * 1000))
