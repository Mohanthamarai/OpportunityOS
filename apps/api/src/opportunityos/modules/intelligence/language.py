import re
from dataclasses import dataclass

SUPPORTED_LANGUAGES = frozenset({"en", "es", "fr", "de", "pt", "hi", "zh", "ja", "ar"})

_STOPWORDS: dict[str, frozenset[str]] = {
    "en": frozenset({"the", "and", "for", "with", "application", "deadline", "program", "open"}),
    "es": frozenset({"el", "la", "los", "las", "para", "con", "beca", "convocatoria", "fecha"}),
    "fr": frozenset({"le", "la", "les", "pour", "avec", "bourse", "programme", "candidature"}),
    "de": frozenset({"der", "die", "das", "und", "für", "bewerbung", "stipendium", "frist"}),
}
_WORD_RE = re.compile(r"[a-zA-ZÀ-ÿ]+")


@dataclass(frozen=True)
class LanguageDetectionResult:
    language_code: str | None
    uncertain: bool


def detect_language(text: str) -> LanguageDetectionResult:
    """Lightweight deterministic script + stopword detector (zero external ML deps)."""
    if not text or not text.strip():
        return LanguageDetectionResult(language_code=None, uncertain=True)

    # Script checks for non-Latin languages
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return LanguageDetectionResult(language_code="hi", uncertain=False)
    if any("\u0600" <= ch <= "\u06ff" for ch in text):
        return LanguageDetectionResult(language_code="ar", uncertain=False)
    if any("\u3040" <= ch <= "\u30ff" for ch in text):
        return LanguageDetectionResult(language_code="ja", uncertain=False)
    if any("\u4e00" <= ch <= "\u9fff" for ch in text):
        return LanguageDetectionResult(language_code="zh", uncertain=False)

    words = {w.lower() for w in _WORD_RE.findall(text)}
    if not words:
        return LanguageDetectionResult(language_code=None, uncertain=True)

    scores = {lang: len(words & sw) for lang, sw in _STOPWORDS.items()}
    best_lang, best_score = max(scores.items(), key=lambda kv: kv[1])
    if best_score == 0:
        return LanguageDetectionResult(language_code=None, uncertain=True)
    return LanguageDetectionResult(language_code=best_lang, uncertain=(best_score < 2))
