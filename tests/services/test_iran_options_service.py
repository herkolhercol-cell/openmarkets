import pytest

from openmarkets.repositories.agah_options import AgahOptionsRepository
from openmarkets.repositories.iran_options import IranOptionsRepository
from openmarkets.services.iran_options import IranOptionsService


def test_default_provider_is_tsetmc():
    service = IranOptionsService()

    assert isinstance(service.repository, IranOptionsRepository)


def test_agah_provider_selects_agah_repository():
    service = IranOptionsService(provider="agah")

    assert isinstance(service.repository, AgahOptionsRepository)


def test_explicit_tsetmc_provider_selects_tsetmc_repository():
    service = IranOptionsService(provider="tsetmc")

    assert isinstance(service.repository, IranOptionsRepository)


def test_unsupported_provider_is_rejected():
    with pytest.raises(
        ValueError,
        match="Unsupported Iranian options provider",
    ):
        IranOptionsService(provider="unknown")


def test_injected_repository_is_preserved():
    repository = AgahOptionsRepository()

    service = IranOptionsService(
        repository=repository,
        provider="tsetmc",
    )

    assert service.repository is repository
