from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from opportunityos.db.models import Source, SourceCategory

ALLOWED_ACTIVATE_STATUSES = frozenset({"official_api", "rss_public", "permitted"})


class SourceRegistryError(ValueError):
    """Raised when source configuration violates policy or uniqueness rules."""


def validate_source_activation(source: Source) -> None:
    """Prevent enabling any source without explicit policy approval and permission."""
    if source.is_enabled:
        if not source.access_policy_approved:
            raise SourceRegistryError(
                f"Source {source.name!r} cannot be enabled until access_policy_approved=True."
            )
        if source.permission_status not in ALLOWED_ACTIVATE_STATUSES:
            raise SourceRegistryError(
                f"Source {source.name!r} cannot be enabled with permission_status={source.permission_status!r}."
            )
    if source.rate_limit_per_minute is not None and source.rate_limit_per_minute < 1:
        raise SourceRegistryError("rate_limit_per_minute must be >= 1.")
    if source.poll_interval_minutes is not None and source.poll_interval_minutes < 1:
        raise SourceRegistryError("poll_interval_minutes must be >= 1.")
    auth_method = source.auth_method or "none"
    if auth_method != "none" and not source.auth_env_key:
        raise SourceRegistryError(
            "auth_env_key must reference an environment variable name when auth_method != 'none'."
        )


async def register_source(
    session: AsyncSession,
    source: Source,
    category_ids: list[str] | None = None,
) -> Source:
    validate_source_activation(source)
    session.add(source)
    await session.flush()

    if category_ids:
        for cat_id in dict.fromkeys(category_ids):
            session.add(SourceCategory(source_id=source.id, category_id=cat_id))

    await session.commit()
    await session.refresh(source)
    return source


async def set_source_enabled(
    session: AsyncSession,
    source_id: str,
    enabled: bool,
) -> Source:
    source = await session.scalar(select(Source).where(Source.id == source_id))
    if source is None:
        raise SourceRegistryError(f"Source {source_id!r} not found.")
    previous = source.is_enabled
    source.is_enabled = enabled
    try:
        validate_source_activation(source)
    except SourceRegistryError:
        source.is_enabled = previous
        raise
    await session.commit()
    await session.refresh(source)
    return source
