from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from opportunityos.core.config import get_settings
from opportunityos.core.logging import configure_logging
from opportunityos.db.session import get_session_factory
from opportunityos.modules.admin_ops.router import admin_ops_router
from opportunityos.modules.opportunities.router import (
    categories_router,
    opportunities_router,
    search_router,
)
from opportunityos.modules.organizers.router import admin_organizers_router, organizers_router
from opportunityos.modules.platform.router import platform_router
from opportunityos.modules.sources.router import admin_sources_router
from opportunityos.modules.users.router import users_router
from opportunityos.modules.verification.router import reviews_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    configure_logging(settings.app_log_level)
    try:
        yield
    finally:
        from opportunityos.modules.organizers.router import close_shared_redis_client

        await close_shared_redis_client()


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title=f"{settings.app_name} API",
        version="0.1.0",
        description=(
            "Global opportunity intelligence platform API. "
            "Public endpoints expose only verified, published opportunities; unknown fields remain null."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )

    @app.middleware("http")
    async def add_security_headers(request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        if settings.app_env == "production":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
            )
        return response

    @app.get("/health", tags=["health"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": settings.app_name}

    @app.get("/ready", tags=["health"])
    async def ready() -> dict[str, str]:
        checks: dict[str, str] = {}
        try:
            session_factory = get_session_factory()
            async with session_factory() as session:
                await session.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database readiness check failed.",
            ) from exc

        if settings.app_env in {"production", "staging"}:
            try:
                from opportunityos.modules.organizers.router import _get_shared_redis_client

                redis_client = _get_shared_redis_client(settings)
                await redis_client.ping()
                checks["redis"] = "ok"
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Redis readiness check failed.",
                ) from exc
        else:
            checks["redis"] = "skipped"

        return {"status": "ready", **checks}

    api_prefix = settings.api_v1_prefix
    app.include_router(categories_router, prefix=api_prefix)
    app.include_router(opportunities_router, prefix=api_prefix)
    app.include_router(search_router, prefix=api_prefix)
    app.include_router(users_router, prefix=api_prefix)
    app.include_router(platform_router, prefix=api_prefix)
    app.include_router(admin_sources_router, prefix=api_prefix)
    app.include_router(reviews_router, prefix=api_prefix)
    app.include_router(admin_ops_router, prefix=api_prefix)
    app.include_router(organizers_router, prefix=api_prefix)
    app.include_router(admin_organizers_router, prefix=api_prefix)

    return app


app = create_app()
