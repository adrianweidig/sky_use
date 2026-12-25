"""What a push-to-talk recording asks for, before anything is planned.

  heard_speech(pcm, rate)   False for silence: nothing is transcribed (or sent
                            to a cloud speech service) for a recording without
                            a single loud enough moment
  clean_transcript(text)    drops the non-speech tags speech-to-text writes for
                            noise ("[BLANK_AUDIO]", "(coughing)", "[gunshot]", "♪")
  is_stop(text)             True when the whole utterance is a stop word
                            ("stop", "arrête", "توقف" ...): the session stops
                            the running task instead of starting a new one

Stop words are whole utterances only, so "stop the timer" stays a task.
"""

from __future__ import annotations

import re
import unicodedata

from .vad import rms_dbfs

# Quieter than this in every 30 ms window: digital or near silence. Far below
# speech from any microphone (about -40 to -15 dBFS), so a quiet speaker
# still gets through; a noisy room does too and is left to the transcript check.
SILENCE_DBFS = -55.0
_WINDOW_S = 0.03


def heard_speech(pcm: bytes, rate: int) -> bool:
    step = max(2, int(rate * _WINDOW_S) * 2)
    return any(rms_dbfs(pcm[i : i + step]) > SILENCE_DBFS for i in range(0, len(pcm), step))


# A recognizer writes what it did not hear as words in brackets: [BLANK_AUDIO],
# [ Silence ], (coughs), (upbeat music), *laughs*, ♪ ... ♪, and the fullwidth
# brackets Japanese and Chinese engines use.
_TAGS = re.compile(r"\[[^\]]*\]|\([^)]*\)|（[^）]*）|［[^］]*］|【[^】]*】|\*[^*]*\*|[♪♫]+")

# The words those annotations are made of. Everything else in brackets is
# something the user said: "search for (2024) revenue" and "translate (hello)"
# used to lose the bracketed part, which changes the request the planner gets.
# A group is dropped only when it names non-speech, and a group with a digit
# ("(2)", "(2024)") is kept whatever else it says. Anything this list does not
# know is kept: an annotation the planner reads is noise it can ignore, a word
# dropped here is a word the user said.
_TAG_WORDS = frozenset(
    {
        "blank",
        "audio",
        "silence",
        "silent",
        "pause",
        "noise",
        "noises",
        "music",
        "laughs",
        "laughing",
        "laughter",
        "cough",
        "coughs",
        "coughing",
        "sigh",
        "sighs",
        "sighing",
        "applause",
        "clapping",
        "claps",
        "beep",
        "beeps",
        "static",
        "gunshot",
        "gunshots",
        "rustling",
        "shuffling",
        "unintelligible",
        "inaudible",
        "indistinct",
        "mumbling",
        "humming",
        "singing",
        "background",
        "upbeat",
        "soft",
        "loud",
        "distant",
        "clears",
        "throat",
        "breathing",
        "typing",
        "ringing",
        "barking",
        # the fullwidth forms (the same tags in Japanese and Chinese engines)
        "音楽",
        "雑音",
        "拍手",
        "無音",
        "咳",
        "笑い",
    }
)
_WORD = re.compile(r"[^\W_]+")  # a word, and BLANK_AUDIO as two


def _drop_tag(m: re.Match) -> str:
    """What a bracketed group becomes: " " when it is an annotation, else itself."""
    text = m.group(0)
    words = _WORD.findall(text)
    if not words:
        return " " if text[0] in "♪♫" or not text[1:-1].strip() and text[0] != "*" else text
    if any(ch.isdigit() for ch in text):
        return text
    if m.string[m.end():m.end() + 1] == "." and m.string[m.end() + 1:m.end() + 2].isalnum():
        return text  # e.g. [music].wav
    if text.startswith("*") and m.start() and m.string[m.start() - 1].isalnum():
        return text  # a*b*c
    return " " if all(w.lower() in _TAG_WORDS for w in words) else text


def clean_transcript(text: str) -> str:
    """The spoken words only; "" when the transcript holds nothing but noise tags.

    Whether there is speech at all is decided with every bracketed group
    removed, as before: "(chuckles)", "[SOUND]" or "(2)" alone is not a
    request, whatever the group says. Only when there are spoken words outside
    the groups are the dictated groups kept beside them ("translate (hello)").
    """
    text = text or ""
    if not any(unicodedata.category(ch)[0] in "LN" for ch in _TAGS.sub(" ", text)):
        return ""
    return " ".join(_TAGS.sub(_drop_tag, text).split())


def _norm(text: str) -> str:
    """Lower case, no punctuation except ' and -, no combining marks (Arabic
    short vowels, decomposed accents), single spaces."""
    # Apply compatibility folding only here. Dictation keeps the original text.
    s = unicodedata.normalize("NFKD", text.replace("’", "'")).casefold()
    s = "".join(
        " " if unicodedata.category(ch)[0] == "P" and ch not in "'-" else ch
        for ch in s
        if unicodedata.category(ch) not in {"Mn", "Cf"}
    )
    return " ".join(s.split()).strip(" '-")


_STOP_WORDS = {
    # English
    "stop",
    "stop it",
    "stop now",
    "stop right now",
    "no stop",
    "wait stop",
    "hold on stop",
    "nein stopp",
    "warte stopp",
    "stop that",
    "stop stop",
    "cancel",
    "cancel that",
    "cancel it",
    "abort",
    "halt",
    "never mind",
    "nevermind",
    "freeze",
    # French
    "arrête",
    "arrete",
    "arrêtez",
    "arretez",
    "arrête-toi",
    "arrête toi",
    "arrête ça",
    "stoppe",
    "annule",
    "annuler",
    # Spanish, Portuguese
    "para",
    "pare",
    "detente",
    "alto",
    "cancela",
    "basta",
    "parar",
    # German
    "stopp",
    "abbrechen",
    "aufhören",
    "hör auf",
    "aufhoeren",
    "brich ab",
    # Vietnamese. Only complete stop utterances count, never the closing
    # instruction in a request such as "gõ …, rồi dừng".
    "dừng", "dừng lại",
    # Czech, Turkish, Persian
    "zastav", "zastav se", "přestaň",
    "dur", "durdur", "dur artık", "dur artik", "iptal", "iptal et", "vazgeç", "bırak", "birak", "kes", "yeter",
    "ایست", "بایست", "توقف کن", "متوقف کن", "لغو", "لغو کن", "بس کن", "نگه دار", "نگه‌دار",
    # Arabic (with and without the article and hamza forms)
    "توقف",
    "وقف",
    "قف",
    "أوقف",
    "اوقف",
    "كفى",
    "إلغاء",
    "الغاء",
    "ألغ",
    "الغ",
    # Hindi, Chinese, Japanese, Korean, Russian
    "रुको",
    "बंद करो",
    "रुक जाओ",
    "रुकिए", "रोको", "बस करो", "रद्द करो",
    "थांब", "थांबा", "थांबव", "থামো", "থামুন", "থামাও", "থামান", "বন্ধ করো", "বন্ধ করুন", "বাতিল", "বাতিল করো",
    "રોકો", "બંધ કરો", "ਰੁਕੋ", "ਬੰਦ ਕਰੋ", "நிறுத்து", "நிறுத்துங்கள்", "ఆపు", "ఆపండి", "ನಿಲ್ಲಿಸು", "ನಿಲ್ಲಿಸಿ",
    "നിർത്തൂ", "നിർത്തുക", "رکو", "بند کرو",
    "停",
    "停止",
    "停下",
    "别动",
    "取消",
    "停一下", "停一停", "先停一下", "停下来", "停下來", "请停止", "請停止", "请停一下", "請停一下", "別動",
    "止めて",
    "やめて",
    "ストップ",
    "止まれ",
    "止まって", "やめてください", "止めてください", "停止してください", "キャンセル", "中止",
    "멈춰",
    "그만",
    "정지",
    "그만해", "그만하세요", "멈춰줘", "멈추세요", "취소", "중지",
    "стоп",
    "остановись",
    "хватит",
    "отмена",
    "остановитесь", "стой", "прекрати", "перестань", "отмени",
    "עצור", "עצרי", "תעצור", "תעצרי", "ביטול", "סטופ",
}
_STOP_WORDS = {_norm(w) for w in _STOP_WORDS}
_CJK_STOP = tuple(w for w in _STOP_WORDS if re.search(r"[\u3040-\u30ff\u3400-\u9fff]", w))
_POLITE = r"hey|ok|okay|please|freefall|skyuse|s'il te plait|por favor|bitte|من فضلك|בבקשה|пожалуйста|per favore"
_LEAD = re.compile(rf"^(?:(?:{_POLITE})\s+)+")
_TRAIL = re.compile(rf"(?:\s+(?:{_POLITE}))+$")

# The ASCII-only brackets the stop check removed before the fullwidth ones were
# added to _TAGS. A fullwidth group such as "（停止）" or "【停止】" is a stop under
# this clean, and a stop must never be lost by a wider tag list.
_ASCII_TAGS = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|[♪♫]+")


def _ascii_clean(text: str) -> str:
    words = _ASCII_TAGS.sub(" ", text or "")
    if not any(unicodedata.category(ch)[0] in "LN" for ch in words):
        return ""
    return " ".join(words.split())


def _is_stop_words(cleaned: str) -> bool:
    s = _norm(cleaned)
    s = _TRAIL.sub("", _LEAD.sub("", s)).strip()
    if s in _STOP_WORDS:
        return True
    # A repeated standalone stop still counts. Do not remove additional
    # words from tasks such as "stop the timer" or "不要停止".
    parts = s.split()
    if len(parts) >= 2 and len(set(parts)) == 1 and parts[0] in _STOP_WORDS:
        return True
    return bool(s) and any(s.startswith(w) and s == w * (len(s) // len(w)) for w in _CJK_STOP)


def is_stop(text: str) -> bool:
    # Every bracketed group is removed before matching, dictated or not:
    # "(clears throat) Stop." and "stop (2)" are a stop, and a running task
    # must not go on acting after the person said it. The text is also checked
    # with only ASCII brackets removed, so a fullwidth "（停止）" still stops.
    return _is_stop_words(_TAGS.sub(" ", clean_transcript(text))) or _is_stop_words(_ascii_clean(text))
