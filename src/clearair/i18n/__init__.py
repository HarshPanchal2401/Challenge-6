"""Minimal i18n: JSON message catalogs with dotted keys and English fallback.

Catalogs live in `clearair/messages/<code>.json`. English is the source of truth;
any key missing from another locale falls back to English, then to the key itself,
so a partially translated locale never breaks a page.
"""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from starlette.requests import Request

MESSAGES_DIR = Path(__file__).resolve().parent.parent / "messages"
LOCALE_COOKIE = "clearair_locale"
DEFAULT_LOCALE = "en"


@dataclass(frozen=True, slots=True)
class Locale:
    code: str
    native_name: str
    direction: Literal["ltr", "rtl"] = "ltr"
    html_lang: str = ""

    @property
    def lang(self) -> str:
        return self.html_lang or self.code


LOCALES: dict[str, Locale] = {
    "en": Locale("en", "English"),
    "hi": Locale("hi", "हिन्दी"),
    "gu": Locale("gu", "ગુજરાતી"),
    "ur": Locale("ur", "اردو", direction="rtl"),
    "zh": Locale("zh", "简体中文", html_lang="zh-Hans"),
    "pl": Locale("pl", "Polski"),
}

Translator = Callable[..., str]


def _flatten(tree: Mapping[str, Any], prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    for key, value in tree.items():
        dotted = f"{prefix}{key}"
        if isinstance(value, Mapping):
            flat.update(_flatten(value, f"{dotted}."))
        else:
            flat[dotted] = str(value)
    return flat


@lru_cache(maxsize=len(LOCALES))
def load_messages(code: str) -> dict[str, str]:
    """Load and flatten a catalog. Missing catalogs are treated as empty."""
    path = MESSAGES_DIR / f"{code}.json"
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8") as fh:
        return _flatten(json.load(fh))


def translate(code: str, key: str, /, **params: object) -> str:
    """Look up `key` in `code`, falling back to English, then to the key itself."""
    template = load_messages(code).get(key) or load_messages(DEFAULT_LOCALE).get(key) or key
    if not params:
        return template
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def translator(code: str) -> Translator:
    def t(key: str, /, **params: object) -> str:
        return translate(code, key, **params)

    return t


def is_available(code: str) -> bool:
    """A locale is selectable only once its catalog exists (avoids e.g. RTL English)."""
    return code in LOCALES and bool(load_messages(code))


def resolve_locale(request: Request) -> Locale:
    """Cookie first, then the Accept-Language header, then English."""
    cookie = request.cookies.get(LOCALE_COOKIE, "")
    if is_available(cookie):
        return LOCALES[cookie]
    for part in request.headers.get("accept-language", "").split(","):
        primary = part.split(";")[0].strip().lower().split("-")[0]
        if is_available(primary):
            return LOCALES[primary]
    return LOCALES[DEFAULT_LOCALE]
