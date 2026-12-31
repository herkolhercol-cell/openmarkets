"""MCP tools for the Iranian options market."""
from typing import Literal

from openmarkets.core.provider import validate_provider_resources
from openmarkets.core.runtime import ProviderRuntime
from openmarkets.repositories.agah_options import AgahOptionsRepository
from openmarkets.repositories.iran_options import IranOptionsRepository
from openmarkets.schemas.iran_options import IranOptionsSnapshot
from openmarkets.services.adapter import ServiceAdapter, service_cached
from openmarkets.services.utils import tool

IranOptionsProvider = Literal["tsetmc", "agah"]


class IranOptionsService(ServiceAdapter):
    def __init__(
        self,
        repository: IranOptionsRepository | AgahOptionsRepository | None = None,
        *,
        runtime: ProviderRuntime | None = None,
        provider: IranOptionsProvider = "tsetmc",
    ):
        super().__init__(runtime=runtime)

        if provider not in ("tsetmc", "agah"):
            raise ValueError(f"Unsupported Iranian options provider: {provider}")

        if repository is None:
            repository_class = (
                AgahOptionsRepository if provider == "agah"
                else IranOptionsRepository
            )
            repository = repository_class(runtime=runtime)

        self._repository = validate_provider_resources(
            repository,
            runtime=runtime,
        )

    @property
    def repository(self) -> IranOptionsRepository | AgahOptionsRepository:
        return self._repository

    @tool
    @service_cached(ttl=30.0)
    def get_iran_option_market(
        self,
        underlying: str | None = None,
        expiration: str | None = None,
    ) -> IranOptionsSnapshot:
        """Discover Iranian option contracts from the configured provider.

        The provider is selected with OPENMARKETS_IRAN_OPTIONS_PROVIDER.
        Expiration is YYYYMMDD for TSETMC and YYYY-MM-DD for Agah.
        """
        return self.repository.get_option_market(underlying, expiration)
