import pytest
from pydantic import ValidationError

from openmarkets.core.config import Settings


def test_iran_options_provider_defaults_to_tsetmc(monkeypatch):
    monkeypatch.delenv("OPENMARKETS_IRAN_OPTIONS_PROVIDER", raising=False)

    settings = Settings()

    assert settings.iran_options_provider == "tsetmc"


def test_iran_options_provider_can_be_selected_from_environment(monkeypatch):
    monkeypatch.setenv("OPENMARKETS_IRAN_OPTIONS_PROVIDER", "agah")

    settings = Settings()

    assert settings.iran_options_provider == "agah"


def test_unsupported_iran_options_provider_is_rejected(monkeypatch):
    monkeypatch.setenv("OPENMARKETS_IRAN_OPTIONS_PROVIDER", "unknown")

    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("provider", ["tsetmc", "agah"])
def test_iran_options_provider_can_be_set_explicitly(provider):
    settings = Settings(iran_options_provider=provider)

    assert settings.iran_options_provider == provider
