"""MCP tools for the Iranian options market."""
from openmarkets.core.provider import validate_provider_resources
from openmarkets.core.runtime import ProviderRuntime
from openmarkets.repositories.iran_options import IranOptionsRepository
from openmarkets.schemas.iran_options import IranOptionsSnapshot
from openmarkets.services.adapter import ServiceAdapter, service_cached
from openmarkets.services.utils import tool


class IranOptionsService(ServiceAdapter):
    def __init__(self, repository: IranOptionsRepository | None = None,
                 *, runtime: ProviderRuntime | None = None):
        super().__init__(runtime=runtime)
        self._repository = validate_provider_resources(
            repository or IranOptionsRepository(runtime=runtime), runtime=runtime
        )

    @property
    def repository(self) -> IranOptionsRepository:
        return self._repository

    @tool
    @service_cached(ttl=30.0)
    def get_iran_option_market(self, underlying: str | None = None,
                               expiration: str | None = None) -> IranOptionsSnapshot:
        """Discover Iranian TSETMC option contracts across both market-watch flows.

        Optionally filter by underlying symbol/name and YYYYMMDD expiration.
        Each listed contract is returned as a separate CALL or PUT record.
        """
        return self.repository.get_option_market(underlying, expiration)
