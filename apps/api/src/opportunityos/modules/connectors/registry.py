from opportunityos.modules.connectors.base import BaseConnector, SourceConfig
from opportunityos.modules.connectors.eu_funding_tenders_api import EuFundingTendersConnector
from opportunityos.modules.connectors.grants_gov_api import GrantsGovConnector
from opportunityos.modules.connectors.json_feed import JsonFeedConnector
from opportunityos.modules.connectors.reliefweb_api import ReliefWebConnector
from opportunityos.modules.connectors.rss_atom import RssAtomConnector
from opportunityos.modules.connectors.ukri_gtr_api import UkriGtrConnector
from opportunityos.modules.connectors.unv_api import UnvAwaitingCredentialsConnector
from opportunityos.modules.connectors.usajobs_api import UsaJobsConnector


class ConnectorRegistry:
    """Registry decoupling connector keys in the DB from concrete adapter classes."""

    def __init__(self) -> None:
        self._connectors: dict[str, type[BaseConnector]] = {}

    def register(self, key: str, connector_cls: type[BaseConnector]) -> None:
        self._connectors[key] = connector_cls

    def keys(self) -> list[str]:
        return sorted(self._connectors.keys())

    def build(self, config: SourceConfig) -> BaseConnector:
        cls = self._connectors.get(config.connector_key)
        if cls is None:
            raise KeyError(f"Unknown connector_key: {config.connector_key!r}")
        connector = cls(config)
        connector.validate_permission()
        return connector


def build_default_registry() -> ConnectorRegistry:
    registry = ConnectorRegistry()
    registry.register(GrantsGovConnector.connector_key, GrantsGovConnector)
    registry.register(EuFundingTendersConnector.connector_key, EuFundingTendersConnector)
    registry.register(UsaJobsConnector.connector_key, UsaJobsConnector)
    registry.register(RssAtomConnector.connector_key, RssAtomConnector)
    registry.register(JsonFeedConnector.connector_key, JsonFeedConnector)
    registry.register(ReliefWebConnector.connector_key, ReliefWebConnector)
    registry.register(UkriGtrConnector.connector_key, UkriGtrConnector)
    registry.register(
        UnvAwaitingCredentialsConnector.connector_key, UnvAwaitingCredentialsConnector
    )
    return registry


connector_registry = build_default_registry()
