"""Iranian stock market MCP tools."""
from openmarkets.core.provider import validate_provider_resources
from openmarkets.core.runtime import ProviderRuntime
from openmarkets.repositories.iran_market import IranMarketRepository
from openmarkets.schemas.iran_market import IranMarketSnapshot
from openmarkets.services.adapter import ServiceAdapter, service_cached
from openmarkets.services.utils import tool


class IranMarketService(ServiceAdapter):
    def __init__(self, repository: IranMarketRepository | None = None, *, runtime: ProviderRuntime | None = None):
        super().__init__(runtime=runtime)
        self._repository = validate_provider_resources(
            repository or IranMarketRepository(runtime=runtime), runtime=runtime
        )

    @property
    def repository(self) -> IranMarketRepository:
        return self._repository

    @tool
    @service_cached(ttl=60.0)
    def get_iran_market_snapshot(self) -> IranMarketSnapshot:
        """Retrieve the latest official Tehran Stock Exchange total index snapshot from TSETMC."""
        return self._repository.get_snapshot()
