"""How fast each language's voice actually speaks, in characters a second.

A recap line is sized to the time it has (`intelligence.recap.budget`), and the size has to come
from the voice, not from captions: `typography.cps` is how fast a viewer can *read*, which for
Burmese is about half how fast the voice *says* it, so recaps were written to half the length
the voice could carry and came out short and general.

Speaks a few narration-like sentences per language through the real engine, the pack's first
voice, and prints characters (spaces included, as a budget counts them) over seconds of audio.
Run when voices or engines change, and copy the numbers into `recap.SPOKEN_CPS`, under the
engine that spoke them (`speak.engine_for`, or `AI_ORDER_SPEECH` to measure another):

    uv run python scripts/speech_rate.py
"""

from __future__ import annotations

import asyncio

from lumina.execution import speak
from lumina.intelligence.languages import get_pack, supported

#: Recap-style sentences: who does what, said as narration. The pack's own preview sentence is
#: added to each, so every language is measured on at least one line a native speaker wrote.
SAMPLES: dict[str, tuple[str, ...]] = {
    "en": (
        "Shen Yi refuses to back down and tells him a gun is only as good as the one holding it.",
        "He orders the driver to stop the car, gets out and slams the door behind him.",
        "Inside the crumbling house, he looks around in disbelief at how she has been living.",
    ),
    "my": (
        "ရှင်ရီက သူ့ကို မကြောက်မရွံ့ ပြန်ခံပြောနေပါတယ်။",
        "သူမနေတဲ့ ပျက်စီးယိုယွင်းနေတဲ့ ရွှံ့အိမ်လေးဆီ ရောက်လာကြတယ်။",
        "ဒီလိုစုတ်ပြတ်နေတဲ့ အိမ်မှာ နေတာလားဆိုပြီး သူ အံ့အားသင့်သွားတယ်။",
    ),
    "zh": (
        "沈艺毫不退让，告诉他枪好不好用，要看用枪的人。",
        "他让司机停车，下车后狠狠地关上了车门。",
        "走进破旧的土房，他不敢相信她一直住在这种地方。",
    ),
    "ja": (
        "シェン・イーは一歩も引かず、銃は使う人次第だと彼に言い返す。",
        "彼は運転手に車を止めさせ、降りてドアを強く閉める。",
        "崩れかけた家に入ると、彼は彼女の暮らしぶりに言葉を失う。",
    ),
    "ko": (
        "선이는 물러서지 않고 총은 쓰는 사람에게 달렸다고 그에게 말한다.",
        "그는 운전기사에게 차를 세우라고 하고 내려서 문을 세게 닫는다.",
        "무너져 가는 집에 들어서자 그는 그녀가 이렇게 살아왔다는 사실에 놀란다.",
    ),
    "th": (
        "เสิ่นอี้ไม่ยอมถอย และบอกเขาว่าปืนจะดีแค่ไหนขึ้นอยู่กับคนที่ใช้มัน",
        "เขาสั่งให้คนขับจอดรถ ลงจากรถแล้วปิดประตูอย่างแรง",
        "เมื่อเข้าไปในบ้านที่ทรุดโทรม เขาไม่อยากเชื่อว่าเธออยู่แบบนี้มาตลอด",
    ),
}


def _chars(text: str) -> int:
    #: Every character, spaces too: a line's length is checked against its budget with `len`.
    return len(text)


async def rate(language: str) -> float | None:
    """Characters a second for one language, or None when it cannot be spoken here."""
    if not speak.can_speak(language):
        return None
    voices = speak.voices_for(language)
    if not voices:
        return None
    voice = voices[0].id
    pace = speak._pace_for(language)
    lines = [*SAMPLES.get(language, ()), speak.sample_text(language)]
    chars = seconds = 0.0
    for line in lines:
        pcm = await speak._with_retry(
            lambda line=line: speak.say(line, language=language, voice=voice), pace
        )
        chars += _chars(line)
        seconds += len(pcm) / speak.WIDTH / speak.RATE
    return chars / seconds if seconds else None


async def main() -> None:
    for code in supported():
        measured = await rate(code)
        reading = get_pack(code).typography.cps
        if measured is None:
            print(f"{code}: cannot be spoken here (reading cps {reading})")
        else:
            print(f"{code}: {measured:.1f} chars/s spoken, {reading} read")


if __name__ == "__main__":
    asyncio.run(main())
