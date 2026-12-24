from datetime import datetime

from opportunityos.modules.connectors.base import (
    AuthConfigurationError,
    BaseConnector,
    ConnectorHealth,
    NormalizedCandidate,
    ParsedRecord,
    RawFetchPayload,
)

UNV_API_PORTAL_URL = "https://apidata.unv.org/"


class UnvAwaitingCredentialsConnector(BaseConnector):
    """UN Volunteers Open API adapter placeholder (awaiting portal credentials & schema).

    `apidata.unv.org` places its endpoint paths, auth scheme, and response schemas
    behind an account login wall. Per OpportunityOS policy, we NEVER guess
    undocumented endpoints or authentication mechanisms. Once credentials and
    official OpenAPI docs are approved, implement the verified paths here.
    """

    connector_key = "unv_api"
    connector_version = "0.1.0-awaiting-docs"
    parser_version = "0.1.0-awaiting-docs"

    async def discover(self) -> list[str]:
        return [UNV_API_PORTAL_URL]

    async def fetch(
        self,
        *,
        cursor: str | None = None,
        since: datetime | None = None,
    ) -> list[RawFetchPayload]:
        self.validate_permission()
        raise AuthConfigurationError(
            "UNV Open API requires account credentials and verified endpoint documentation "
            "from https://apidata.unv.org/ (status: awaiting_credentials)."
        )

    def parse(self, payload: RawFetchPayload) -> list[ParsedRecord]:
        raise AuthConfigurationError("UNV Open API parser awaiting verified official schema.")

    def normalize(self, record: ParsedRecord, payload: RawFetchPayload) -> NormalizedCandidate:
        raise AuthConfigurationError("UNV Open API normalizer awaiting verified official schema.")

    async def health_check(self) -> ConnectorHealth:
        return ConnectorHealth(
            healthy=False,
            status_code=None,
            message="awaiting_credentials: verify schema at https://apidata.unv.org/",
        )
