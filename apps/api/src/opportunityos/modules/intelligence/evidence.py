import re
from dataclasses import dataclass
from typing import Any

from opportunityos.modules.ingestion.normalize import (
    normalize_currency_code,
    normalize_datetime_utc,
    normalize_decimal,
)
from opportunityos.modules.intelligence.schemas import (
    AMOUNT_FIELDS,
    CURRENCY_FIELDS,
    DATE_FIELDS,
    FORMAT_VALUES,
    URL_FIELDS,
    EvidenceStatus,
)

_WS_RE = re.compile(r"\s+")


def _collapse_ws(text: str) -> str:
    return _WS_RE.sub(" ", text).strip()


@dataclass(frozen=True)
class FieldValidationResult:
    field_name: str
    accepted_value: Any  # None whenever rejected/invalid/missing
    evidence_excerpt: str | None
    status: EvidenceStatus
    start_offset: int | None
    end_offset: int | None
    warning: str | None = None


def verify_excerpt_in_source(
    source_text: str,
    excerpt: str | None,
) -> tuple[EvidenceStatus, int | None, int | None]:
    """Verify an AI-quoted excerpt actually exists in the raw snapshot text."""
    if not excerpt or not excerpt.strip():
        return "missing_evidence", None, None

    # Exact substring check first (preserves true offsets)
    idx = source_text.find(excerpt)
    if idx != -1:
        return "matched", idx, idx + len(excerpt)

    # Whitespace-normalized fallback
    norm_source = _collapse_ws(source_text).lower()
    norm_excerpt = _collapse_ws(excerpt).lower()
    if norm_excerpt and norm_excerpt in norm_source:
        pos = norm_source.find(norm_excerpt)
        return "matched", pos, pos + len(norm_excerpt)

    return "fabricated_rejected", None, None


def validate_field_value(field_name: str, value: Any) -> tuple[bool, Any, str | None]:
    """Deterministic value validation (no guessing or silent coercion of ambiguous values)."""
    if value is None:
        return True, None, None

    if field_name in DATE_FIELDS:
        if not isinstance(value, str):
            return False, None, f"{field_name} must be an ISO date/datetime string."
        dt, _tz = normalize_datetime_utc(value)
        if dt is None:
            return False, None, f"{field_name} could not be parsed unambiguously as ISO date."
        return True, value.strip(), None

    if field_name in CURRENCY_FIELDS:
        if not isinstance(value, str):
            return False, None, f"{field_name} must be ISO 4217 alpha-3."
        code = normalize_currency_code(value)
        if code is None:
            return False, None, f"{field_name} invalid ISO 4217 code: {value!r}."
        return True, code, None

    if field_name in AMOUNT_FIELDS:
        dec = normalize_decimal(value)
        if dec is None:
            return False, None, f"{field_name} invalid non-negative numeric amount: {value!r}."
        return True, str(dec), None

    if field_name in URL_FIELDS:
        if not isinstance(value, str) or not value.strip().startswith(("http://", "https://")):
            return False, None, f"{field_name} must be an HTTP(S) URL."
        return True, value.strip(), None

    if field_name == "format":
        if not isinstance(value, str) or value.strip().lower() not in FORMAT_VALUES:
            return False, None, f"Invalid format value: {value!r}."
        val = value.strip().lower()
        return True, ("in_person" if val == "offline" else val), None

    return True, value, None


def validate_and_ground_field(
    *,
    field_name: str,
    raw_value: Any,
    evidence_excerpt: str | None,
    source_text: str,
) -> FieldValidationResult:
    """Validate field value AND verify its evidence quote exists in source_text."""
    if raw_value is None:
        return FieldValidationResult(
            field_name=field_name,
            accepted_value=None,
            evidence_excerpt=None,
            status="missing_evidence",
            start_offset=None,
            end_offset=None,
        )

    valid_ok, normalized_val, err_msg = validate_field_value(field_name, raw_value)
    if not valid_ok:
        return FieldValidationResult(
            field_name=field_name,
            accepted_value=None,
            evidence_excerpt=evidence_excerpt,
            status="invalid_value",
            start_offset=None,
            end_offset=None,
            warning=err_msg,
        )

    ev_status, start_off, end_off = verify_excerpt_in_source(source_text, evidence_excerpt)
    if ev_status == "fabricated_rejected":
        return FieldValidationResult(
            field_name=field_name,
            accepted_value=None,  # Discard ungrounded claim!
            evidence_excerpt=evidence_excerpt,
            status="fabricated_rejected",
            start_offset=None,
            end_offset=None,
            warning=f"Fabricated or missing quote rejected for {field_name}.",
        )
    if ev_status == "missing_evidence":
        return FieldValidationResult(
            field_name=field_name,
            accepted_value=None,
            evidence_excerpt=None,
            status="missing_evidence",
            start_offset=None,
            end_offset=None,
            warning=f"Missing evidence excerpt for non-null field {field_name}.",
        )

    return FieldValidationResult(
        field_name=field_name,
        accepted_value=normalized_val,
        evidence_excerpt=evidence_excerpt,
        status="matched",
        start_offset=start_off,
        end_offset=end_off,
    )
