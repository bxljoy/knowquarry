"""Display and group language tags without changing archived metadata."""

import re

LANGUAGE_NAMES = {
    "ar": "Arabic",
    "de": "German",
    "en": "English",
    "es": "Spanish",
    "fr": "French",
    "hi": "Hindi",
    "it": "Italian",
    "ja": "Japanese",
    "ko": "Korean",
    "nl": "Dutch",
    "pt": "Portuguese",
    "ru": "Russian",
    "sv": "Swedish",
    "uk": "Ukrainian",
    "vi": "Vietnamese",
    "zh": "Chinese",
}


def language_key(value):
    tag = value.strip().lower() if isinstance(value, str) else ""
    base = tag.split("-", 1)[0]
    return (
        tag
        if base not in ("und", "mul", "zxx")
        and re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})*", tag)
        else "und"
    )


def language_name(value, *, unknown="Unknown"):
    tag = language_key(value)
    if tag == "und":
        return unknown
    base = tag.split("-", 1)[0]
    name = LANGUAGE_NAMES.get(base)
    if name and tag == base:
        return name
    original = value.strip()
    return f"{name} ({original})" if name else original
