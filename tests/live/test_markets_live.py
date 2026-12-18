"""Real Yahoo Finance API tests for MarketsService.

This service had zero coverage at the service layer before this file.
"""

import pytest

from openmarkets.schemas.markets import MarketStatus, MarketSummary
from openmarkets.services.markets import MarketsService
from tests.live.conftest import STABLE_MARKET


def test_get_market_summary_against_real_api():
    result = MarketsService().get_market_summary(STABLE_MARKET)

    assert isinstance(result, MarketSummary)


def test_get_market_status_against_real_api():
    result = MarketsService().get_market_status(STABLE_MARKET)

    assert isinstance(result, MarketStatus)


def test_get_global_indices_live():
    from openmarkets.schemas.markets import GlobalMarketSnapshot
    from tests.live.conftest import tolerate_network_errors

    with tolerate_network_errors("WSJ Global Indices"):
        svc = MarketsService()
        snapshot = svc.get_global_indices()

        assert isinstance(snapshot, GlobalMarketSnapshot)
        assert len(snapshot.indices) > 5
        assert all(idx.value > 0 for idx in snapshot.indices)
        spx = next((idx for idx in snapshot.indices if idx.symbol == "SP500"), None)
        assert spx is not None


@pytest.mark.parametrize("source", ["yahoo", "wsj"])
def test_get_volatility_vix_live(source):
    from openmarkets.schemas.markets import GlobalIndexQuote
    from tests.live.conftest import tolerate_network_errors

    with tolerate_network_errors(f"{source} VIX"):
        svc = MarketsService()
        vix = svc.get_volatility_vix(source=source)

        assert isinstance(vix, GlobalIndexQuote)
        assert vix.source == source
        assert vix.symbol == "VIX"
        assert vix.value > 0


def test_iran_market_snapshot_against_real_tsetmc_api():
    from openmarkets.schemas.iran_market import IranMarketSnapshot
    from openmarkets.services.iran_market import IranMarketService
    from tests.live.conftest import tolerate_network_errors

    with tolerate_network_errors("TSETMC Tehran Stock Exchange index"):
        snapshot = IranMarketService().get_iran_market_snapshot()

        assert isinstance(snapshot, IranMarketSnapshot)
        assert snapshot.provider == "TSETMC"
        assert snapshot.index_code == "32097828799138957"
        assert snapshot.value > 0
        assert -100 <= snapshot.change_percent <= 100
        assert len(snapshot.date) == 10
        assert len(snapshot.time) == 8
