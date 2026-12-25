"""BCP 47 language-tag validation/normalization and deterministic script detection."""

import re
from dataclasses import dataclass

SUPPORTED_LANGUAGES = frozenset(
    {"en", "es", "fr", "de", "pt", "hi", "ta", "te", "kn", "ml", "bn", "zh", "ja", "ko", "ar"}
)

# Pragmatic BCP 47 regex: language[-script][-region][-variants...] up to 35 chars.
_BCP47_RE = re.compile(
    r"^[a-zA-Z]{2,3}(?:-[a-zA-Z]{4})?(?:-(?:[a-zA-Z]{2}|\d{3}))?(?:-[a-zA-Z0-9]{5,8}|-\d[a-zA-Z0-9]{3})*$"
)

_STOPWORDS: dict[str, frozenset[str]] = {
    "en": frozenset({"the", "and", "for", "with", "application", "deadline", "program", "open"}),
    "es": frozenset({"el", "la", "los", "las", "para", "con", "beca", "convocatoria", "fecha"}),
    "fr": frozenset({"le", "la", "les", "pour", "avec", "bourse", "programme", "candidature"}),
    "de": frozenset({"der", "die", "das", "und", "für", "bewerbung", "stipendium", "frist"}),
    "pt": frozenset(
        {"o", "a", "os", "as", "para", "com", "bolsa", "prazo", "programa", "inscrição"}
    ),
}
_WORD_RE = re.compile(r"[a-zA-ZÀ-ÿ]+")


@dataclass(frozen=True)
class LanguageDetectionResult:
    language_code: str | None
    uncertain: bool


def normalize_bcp47_tag(tag: str | None) -> str | None:
    """Normalize a supported BCP 47 subset tag (``lang[-script][-region][-variant...]``).

    Rejects duplicate variant subtags (RFC 5646 §2.2.5) and tags over 35 chars.
    Does not implement extension (``-u-``), private-use (``-x-``), or grandfathered tags.
    Returns None for empty input; raises ValueError for invalid tags.
    """
    if tag is None:
        return None
    cleaned = tag.strip().replace("_", "-")
    if not cleaned:
        return None
    if len(cleaned) > 35 or not _BCP47_RE.match(cleaned):
        raise ValueError(f"Invalid BCP 47 language tag: {tag!r}")

    parts = cleaned.split("-")
    normalized: list[str] = []
    variants_seen: set[str] = set()
    for idx, part in enumerate(parts):
        if idx == 0:
            normalized.append(part.lower())
        elif len(part) == 4 and part.isalpha():
            normalized.append(part.title())  # script subtag (e.g., Hans, Latn)
        elif len(part) == 2 and part.isalpha():
            normalized.append(part.upper())  # region subtag (e.g., CN, BR, US)
        else:
            low = part.lower()
            if len(low) >= 4:
                if low in variants_seen:
                    raise ValueError(f"Duplicate BCP 47 variant subtag {part!r} in {tag!r}")
                variants_seen.add(low)
            normalized.append(low)
    return "-".join(normalized)


def is_cjk_text(text: str) -> bool:
    """Return True if text contains Japanese, Korean, or Chinese script characters."""
    return any(
        ("\u3040" <= ch <= "\u30ff") or ("\u4e00" <= ch <= "\u9fff") or ("\uac00" <= ch <= "\ud7af")
        for ch in text
    )


def needs_substring_search(text: str) -> bool:
    """Return True for scripts lacking whitespace word boundaries (CJK and Thai)."""
    return is_cjk_text(text) or any("\u0e00" <= ch <= "\u0e7f" for ch in text)


def expand_bcp47_fallback(tag: str) -> list[str]:
    """Return deterministic exact-first fallback chain without unrelated regions.

    Example: ``'ta-IN'`` -> ``['ta-IN', 'ta']``; ``'zh-Hans-CN'`` -> ``['zh-Hans-CN', 'zh-Hans', 'zh']``.
    Never selects an unrelated regional sibling (e.g., ``ta-SG``).
    """
    parts = tag.split("-")
    chain: list[str] = []
    for i in range(len(parts), 0, -1):
        candidate = "-".join(parts[:i])
        if candidate not in chain:
            chain.append(candidate)
    return chain


def detect_language(text: str) -> LanguageDetectionResult:
    """Lightweight deterministic script + stopword detector (zero external ML deps).

    Note: Script checks cannot always disambiguate languages sharing a script
    (e.g., Hindi vs Marathi on Devanagari, Arabic vs Urdu/Persian), so those
    detections should be treated as hints rather than verified provenance.
    """
    if not text or not text.strip():
        return LanguageDetectionResult(language_code=None, uncertain=True)

    # Non-Latin script checks
    if any("\u0b80" <= ch <= "\u0bff" for ch in text):
        return LanguageDetectionResult(language_code="ta", uncertain=False)
    if any("\u0c00" <= ch <= "\u0c7f" for ch in text):
        return LanguageDetectionResult(language_code="te", uncertain=False)
    if any("\u0c80" <= ch <= "\u0cff" for ch in text):
        return LanguageDetectionResult(language_code="kn", uncertain=False)
    if any("\u0d00" <= ch <= "\u0d7f" for ch in text):
        return LanguageDetectionResult(language_code="ml", uncertain=False)
    if any("\u0980" <= ch <= "\u09ff" for ch in text):
        # Bengali script is shared (Bengali, Assamese, etc.) — always mark uncertain.
        return LanguageDetectionResult(language_code="bn", uncertain=True)
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        # Devanagari is shared (Hindi, Marathi, Nepali, etc.) — always mark uncertain.
        return LanguageDetectionResult(language_code="hi", uncertain=True)
    if any("\u0600" <= ch <= "\u06ff" for ch in text):
        # Arabic script is shared (Arabic, Urdu, Persian, etc.) — always mark uncertain.
        return LanguageDetectionResult(language_code="ar", uncertain=True)
    if any("\uac00" <= ch <= "\ud7af" for ch in text):
        return LanguageDetectionResult(language_code="ko", uncertain=False)
    if any("\u3040" <= ch <= "\u30ff" for ch in text):
        return LanguageDetectionResult(language_code="ja", uncertain=False)
    if any("\u4e00" <= ch <= "\u9fff" for ch in text):
        # Han-only characters are shared (Chinese, Japanese Kanji) — always mark uncertain.
        return LanguageDetectionResult(language_code="zh", uncertain=True)

    words = {w.lower() for w in _WORD_RE.findall(text)}
    if not words:
        return LanguageDetectionResult(language_code=None, uncertain=True)

    scores = {lang: len(words & sw) for lang, sw in _STOPWORDS.items()}
    best_lang, best_score = max(scores.items(), key=lambda kv: kv[1])
    if best_score == 0:
        return LanguageDetectionResult(language_code=None, uncertain=True)
    return LanguageDetectionResult(language_code=best_lang, uncertain=(best_score < 2))
