from datetime import datetime, timezone

import pytest

from openmarkets.services.debate import DebateService


def test_adjudication_is_independent_of_report_order():
    service = DebateService()
    evidence = [{"source": "ohlc", "claim": "breakout", "independence_key": "same", "quality": 0.9, "observed_at": datetime.now(timezone.utc).isoformat()}]
    reports = [
        {"analyst": "a", "direction": "BUY", "confidence": 0.8, "evidence": evidence},
        {"analyst": "b", "direction": "SELL", "confidence": 0.7, "evidence": evidence},
    ]
    first = service.adjudicate_market_debate("TEST", reports)
    second = service.adjudicate_market_debate("TEST", list(reversed(reports)))
    assert first["decision"] == second["decision"]
    assert first["conviction"] == second["conviction"]


def test_report_without_evidence_gets_zero_evidence_score():
    result = DebateService().adjudicate_market_debate("TEST", [{"analyst": "empty", "direction": "BUY", "confidence": 0.8, "evidence": []}])
    assert result["analysts"][0]["evidence_score"] == 0.0


def test_correlated_ohlc_reports_do_not_outvote_independent_source_by_count():
    service = DebateService()
    reports = [
        {"analyst": f"ohlc_{i}", "direction": "BUY", "confidence": 0.8, "evidence": [{"source": "ohlc", "claim": "same_market_data", "quality": 0.9, "observed_at": datetime.now(timezone.utc).isoformat()}]}
        for i in range(5)
    ]
    reports.append({"analyst": "independent", "direction": "SELL", "confidence": 0.8, "evidence": [{"source": "independent_feed", "claim": "separate_confirmation", "quality": 0.9, "observed_at": datetime.now(timezone.utc).isoformat()}]})
    result = service.adjudicate_market_debate("TEST", reports)
    assert result["evidence_group_count"] == 2
    assert result["decision"] == "WAIT"
    assert abs(result["conviction"]) < 0.2


def test_explicit_evidence_group_overrides_different_source_names():
    reports = [
        {"analyst": "ema", "direction": "BUY", "confidence": 0.8, "evidence": [{"source": "feed_a", "evidence_group": "TEST:ohlc", "quality": 0.9, "observed_at": datetime.now(timezone.utc).isoformat()}]},
        {"analyst": "rsi", "direction": "SELL", "confidence": 0.8, "evidence": [{"source": "feed_b", "evidence_group": "TEST:ohlc", "quality": 0.9, "observed_at": datetime.now(timezone.utc).isoformat()}]},
    ]
    result = DebateService().adjudicate_market_debate("TEST", reports)
    assert result["evidence_group_count"] == 1
    assert result["evidence_groups"][0]["analysts"] == ["ema", "rsi"]


def test_track_record_is_not_claimed_as_calibrated_when_missing():
    report = {"analyst": "unrated", "direction": "BUY", "confidence": 0.8, "evidence": [{"source": "feed", "claim": "breakout", "quality": 1.0, "observed_at": datetime.now(timezone.utc).isoformat()}]}
    result = DebateService().adjudicate_market_debate("TEST", [report])
    assert result["analysts"][0]["track_record_provided"] is False


def test_evidence_without_timestamp_cannot_influence_direction():
    report = {"analyst": "stale_source", "direction": "BUY", "confidence": 1.0, "evidence": [{"source": "feed", "claim": "untimed", "quality": 1.0}]}
    result = DebateService().adjudicate_market_debate("TEST", [report])
    assert result["analysts"][0]["evidence_score"] == 0.0
    assert result["analysts"][0]["weight"] == 0.0
    assert result["decision"] == "WAIT"


def test_duplicate_independence_key_does_not_inflate_evidence_score():
    evidence = {"source": "feed", "claim": "breakout", "quality": 0.9, "observed_at": datetime.now(timezone.utc).isoformat(), "independence_key": "same_observation"}
    service = DebateService()
    single = service.adjudicate_market_debate("TEST", [{"analyst": "a", "direction": "BUY", "confidence": 0.8, "evidence": [evidence]}])
    duplicate = service.adjudicate_market_debate("TEST", [{"analyst": "a", "direction": "BUY", "confidence": 0.8, "evidence": [evidence, evidence]}])
    assert single["analysts"][0]["evidence_score"] == duplicate["analysts"][0]["evidence_score"]
    assert single["analysts"][0]["weight"] == duplicate["analysts"][0]["weight"]


def test_cross_examination_deduplicates_opponents_by_evidence_group():
    now = datetime.now(timezone.utc).isoformat()

    def report(name, direction, group, quality):
        return {"analyst": name, "direction": direction, "confidence": 0.8, "evidence": [{"source": group, "evidence_group": group, "quality": quality, "observed_at": now}]}

    reports = [
        report("buyer", "BUY", "ohlc", 0.8),
        report("seller_a", "SELL", "feed_a", 0.9),
        report("seller_b", "SELL", "feed_a", 0.8),
        report("seller_c", "SELL", "feed_b", 0.7),
    ]
    result = DebateService().adjudicate_market_debate("TEST", reports)
    response = next(x for x in result["debate_record"]["rounds"][0]["responses"] if x["analyst"] == "buyer")
    assert len(response["challenges"]) == 2
    assert {x["evidence_group"] for x in response["challenges"]} == {"evidence:feed_a", "evidence:feed_b"}


def test_vote_revision_preserves_opening_position_and_records_persuasion():
    now = datetime.now(timezone.utc).isoformat()
    reports = [
        {"analyst": "weak_buyer", "direction": "BUY", "confidence": 0.5, "evidence": [{"source": "feed_a", "evidence_group": "feed_a", "quality": 0.3, "observed_at": now}]},
        {"analyst": "strong_seller", "direction": "SELL", "confidence": 1.0, "evidence": [{"source": "feed_b", "evidence_group": "feed_b", "quality": 1.0, "observed_at": now}]},
    ]
    result = DebateService().adjudicate_market_debate("TEST", reports)
    opening = next(x for x in result["opening_positions"] if x["analyst"] == "weak_buyer")
    final = next(x for x in result["analysts"] if x["analyst"] == "weak_buyer")
    assert opening["direction"] == "BUY"
    assert final["direction"] == "SELL"
    assert result["debate_record"]["revisions"][0]["persuaded_by"] == ["strong_seller"]


def test_opposing_specialists_debate_shared_evidence_without_double_counting():
    now = datetime.now(timezone.utc).isoformat()

    def report(name, direction, claim):
        evidence = [{"source": "ohlc", "claim": claim, "evidence_group": "TEST:ohlc", "independence_key": claim, "quality": 0.9, "observed_at": now}]
        return {"analyst": name, "direction": direction, "confidence": 0.8, "evidence": evidence}

    result = DebateService().adjudicate_market_debate("TEST", [report("buyer", "BUY", "bullish_breakout"), report("seller", "SELL", "bearish_rejection")])
    responses = result["debate_record"]["rounds"][0]["responses"]
    assert result["evidence_group_count"] == 1
    assert responses[0]["challenged_by"] == ["seller"]
    assert responses[1]["challenged_by"] == ["buyer"]


def test_directional_decision_without_aligned_trade_plan_becomes_wait():
    now = datetime.now(timezone.utc).isoformat()
    evidence = [{"source": "ohlc", "claim": "bullish_breakout", "quality": 1.0, "observed_at": now}]
    reports = [
        {"analyst": "buyer", "role": "trend", "direction": "BUY", "confidence": 1.0, "evidence": evidence},
        {"analyst": "risk_manager", "role": "risk_manager", "direction": "WAIT", "confidence": 1.0, "evidence": evidence, "entry": 100, "stop_loss": 95, "target1": 110, "target2": 115},
    ]
    result = DebateService().adjudicate_market_debate("TEST", reports)
    assert result["decision"] == "WAIT"
    assert result["trade_plan"] == {}


def test_buy_with_invalid_stop_loss_geometry_becomes_wait():
    now = datetime.now(timezone.utc).isoformat()
    report = {"analyst": "buyer", "direction": "BUY", "confidence": 1.0, "evidence": [{"source": "ohlc", "claim": "breakout", "quality": 1.0, "observed_at": now}], "entry": 100, "stop_loss": 105, "target1": 110, "target2": 115}
    result = DebateService().adjudicate_market_debate("TEST", [report])
    assert result["decision"] == "WAIT"
    assert result["trade_plan"] == {}


def test_llm_reversal_cannot_reuse_opposite_direction_trade_plan(monkeypatch):
    from types import SimpleNamespace

    import openmarkets.services.debate as debate_module
    from openmarkets.core.cache import TTLCache

    now = datetime.now(timezone.utc).isoformat()
    buyer_evidence = [{"source": "bull_feed", "claim": "bullish_breakout", "independence_key": "bull", "evidence_group": "bull_group", "quality": 0.6, "observed_at": now}]
    seller_evidence = [{"source": "bear_feed", "claim": "bearish_reversal", "independence_key": "bear", "evidence_group": "bear_group", "quality": 1.0, "observed_at": now}]
    reports = [
        {"analyst": "buyer", "direction": "BUY", "confidence": 0.5, "evidence": buyer_evidence, "entry": 100, "stop_loss": 95, "target1": 110, "target2": 115},
        {"analyst": "seller", "direction": "SELL", "confidence": 1.0, "evidence": seller_evidence},
    ]
    monkeypatch.setattr(debate_module, "analyze_specialist", lambda runtime, report, market, challenges: {"direction": "SELL", "confidence": 1.0, "reason": "bearish reassessment", "evidence": report["evidence"]} if report["analyst"] == "buyer" else None)
    runtime = SimpleNamespace(llm_base_url="http://localhost", llm_model="test", cache=TTLCache())
    result = DebateService(runtime=runtime).adjudicate_market_debate("TEST", reports)
    assert result["analysts"][0]["direction"] == "SELL"
    assert result["analysts"][0]["plan"] == {}
    assert result["decision"] == "WAIT"
    assert result["trade_plan"] == {}


def test_buy_with_valid_aligned_trade_plan_is_approved():
    now = datetime.now(timezone.utc).isoformat()
    report = {"analyst": "buyer", "direction": "BUY", "confidence": 1.0, "evidence": [{"source": "ohlc", "claim": "breakout", "quality": 1.0, "observed_at": now}], "entry": 100, "stop_loss": 95, "target1": 110, "target2": 115}
    result = DebateService().adjudicate_market_debate("TEST", [report])
    assert result["decision"] == "BUY"
    assert result["trade_plan"] == {"entry": 100, "stop_loss": 95, "target1": 110, "target2": 115}


def test_long_position_exits_when_stop_is_breached():
    result = DebateService().adjudicate_market_debate("TEST", [], position_context={"side": "long", "average_entry": 100, "stop_loss": 95, "current_price": 94})
    assert result["position_management"]["status"] == "EXIT"
    assert result["position_management"]["unrealized_pnl_pct"] == -6.0


def test_short_position_exits_when_stop_is_breached():
    result = DebateService().adjudicate_market_debate("TEST", [], position_context={"side": "short", "average_entry": 100, "stop_loss": 105, "current_price": 106})
    assert result["position_management"]["status"] == "EXIT"
    assert result["position_management"]["unrealized_pnl_pct"] == -6.0


def test_opposing_committee_direction_exits_even_without_valid_entry_plan():
    now = datetime.now(timezone.utc).isoformat()
    report = {"analyst": "seller", "direction": "SELL", "confidence": 1.0, "evidence": [{"source": "independent_feed", "claim": "bearish_reversal", "quality": 1.0, "observed_at": now}]}
    result = DebateService().adjudicate_market_debate("TEST", [report], position_context={"side": "long", "average_entry": 100, "stop_loss": 90, "current_price": 98})
    assert result["decision"] == "WAIT"
    assert result["position_management"]["status"] == "EXIT"


def test_short_position_profit_is_calculated_and_position_is_held():
    result = DebateService().adjudicate_market_debate("TEST", [], position_context={"side": "short", "average_entry": 100, "stop_loss": 110, "current_price": 90})
    assert result["position_management"]["status"] == "HOLD"
    assert result["position_management"]["unrealized_pnl_pct"] == 10.0


def test_run_market_committee_passes_matching_position_context(monkeypatch):
    context = {"side": "long", "average_entry": 100, "stop_loss": 95, "current_price": 102}

    class FakeScanner:
        def __init__(self, *args, **kwargs):
            pass

        def scan_market_signals(self, tickers, period, *, market="equities"):
            captured_market.append(market)
            return {"signals": [{"ticker": "AAA", "price": 100.0, "ema20": 99.0, "ema50": 98.0, "rsi14": 50.0, "macd_histogram": 0.0, "four_hour_trend": "neutral", "score": 0, "signal": "WAIT", "date": datetime.now(timezone.utc).isoformat(), "source": "test", "market_analysis": {}}]}

    captured = []
    captured_market = []

    def fake_adjudicate(self, symbol, reports, position="flat", position_context=None):
        captured.append((symbol, position_context))
        return {"symbol": symbol, "decision": "WAIT"}

    monkeypatch.setattr("openmarkets.services.debate.TechnicalAnalysisService", FakeScanner)
    monkeypatch.setattr(DebateService, "adjudicate_market_debate", fake_adjudicate)
    result = DebateService().run_market_committee(
        "AAA", [], {"AAA": context}, market="crypto"
    )
    assert captured == [("AAA", context)]
    assert captured_market == ["crypto"]
    assert result["decisions"][0]["symbol"] == "AAA"


def test_future_dated_evidence_cannot_influence_direction():
    future = datetime.now(timezone.utc).replace(year=datetime.now(timezone.utc).year + 1).isoformat()
    report = {"analyst": "future_source", "direction": "BUY", "confidence": 1.0, "evidence": [{"source": "feed", "claim": "future_breakout", "quality": 1.0, "observed_at": future}]}
    result = DebateService().adjudicate_market_debate("TEST", [report])
    assert result["analysts"][0]["evidence_score"] == 0.0
    assert result["analysts"][0]["weight"] == 0.0
    assert result["decision"] == "WAIT"


def test_risk_veto_does_not_hide_opposing_exit_signal():
    now = datetime.now(timezone.utc).isoformat()
    evidence = [{"source": "independent_feed", "claim": "bearish_reversal", "quality": 1.0, "observed_at": now}]
    reports = [
        {"analyst": "seller", "direction": "SELL", "confidence": 1.0, "evidence": evidence},
        {"analyst": "risk_manager", "role": "risk_manager", "direction": "WAIT", "confidence": 1.0, "veto": True, "evidence": evidence},
    ]
    result = DebateService().adjudicate_market_debate("TEST", reports, position_context={"side": "long", "average_entry": 100, "stop_loss": 90, "current_price": 98})
    assert result["decision"] == "WAIT"
    assert result["risk_veto"] is True
    assert result["position_management"]["status"] == "EXIT"



def test_llm_sell_to_buy_reversal_cannot_reuse_old_trade_plan(monkeypatch):
    from types import SimpleNamespace

    import openmarkets.services.debate as debate_module
    from openmarkets.core.cache import TTLCache

    now = datetime.now(timezone.utc).isoformat()
    seller_evidence = [{"source": "bear_feed", "claim": "bearish_breakdown", "independence_key": "bear", "evidence_group": "bear_group", "quality": 0.6, "observed_at": now}]
    buyer_evidence = [{"source": "bull_feed", "claim": "bullish_reversal", "independence_key": "bull", "evidence_group": "bull_group", "quality": 1.0, "observed_at": now}]
    reports = [
        {"analyst": "seller", "direction": "SELL", "confidence": 0.5, "evidence": seller_evidence, "entry": 100, "stop_loss": 105, "target1": 90, "target2": 85},
        {"analyst": "buyer", "direction": "BUY", "confidence": 1.0, "evidence": buyer_evidence},
    ]
    monkeypatch.setattr(debate_module, "analyze_specialist", lambda runtime, report, market, challenges: {"direction": "BUY", "confidence": 1.0, "reason": "bullish reassessment", "evidence": report["evidence"]} if report["analyst"] == "seller" else None)
    runtime = SimpleNamespace(llm_base_url="http://localhost", llm_model="test", cache=TTLCache())
    result = DebateService(runtime=runtime).adjudicate_market_debate("TEST", reports)

    assert result["analysts"][0]["direction"] == "BUY"
    assert result["analysts"][0]["plan"] == {}
    assert result["decision"] == "WAIT"
    assert result["trade_plan"] == {}


@pytest.mark.parametrize(("field", "value"), [("entry", float("nan")), ("stop_loss", float("inf")), ("target1", 0), ("target2", float("inf"))])
def test_buy_with_non_finite_or_non_positive_trade_plan_becomes_wait(field, value):
    now = datetime.now(timezone.utc).isoformat()
    report = {"analyst": "buyer", "direction": "BUY", "confidence": 1.0, "evidence": [{"source": "ohlc", "claim": "breakout", "quality": 1.0, "observed_at": now}], "entry": 100, "stop_loss": 95, "target1": 110, "target2": 115}
    report[field] = value
    result = DebateService().adjudicate_market_debate("TEST", [report])
    assert result["decision"] == "WAIT"
    assert result["trade_plan"] == {}


def test_market_committee_vetoes_non_finite_risk_reward(monkeypatch):
    item = {"ticker": "AAA", "price": 100.0, "ema20": 99.0, "ema50": 98.0, "rsi14": 60.0, "macd_histogram": 1.0, "four_hour_trend": "bullish", "score": 4, "signal": "BUY", "date": datetime.now(timezone.utc).isoformat(), "source": "test", "market_analysis": {}, "entry": 100.0, "stop_loss": 95.0, "target1": 110.0, "target2": 115.0, "risk_reward": float("nan")}
    class FakeScanner:
        def __init__(self, *args, **kwargs): pass
        def scan_market_signals(self, tickers, period, *, market="equities"): return {"signals": [item]}
    captured = {}
    def fake_adjudicate(self, symbol, reports, position="flat", position_context=None):
        captured["risk"] = next(report for report in reports if report.get("role") == "risk_manager")
        return {"symbol": symbol, "decision": "WAIT"}
    monkeypatch.setattr("openmarkets.services.debate.TechnicalAnalysisService", FakeScanner)
    monkeypatch.setattr(DebateService, "adjudicate_market_debate", fake_adjudicate)
    DebateService().run_market_committee("AAA")
    assert captured["risk"]["veto"] is True


def test_adjudicated_buy_is_recorded_in_signal_journal(tmp_path):
    from openmarkets.services.signal_journal import SignalJournalService

    journal = SignalJournalService(tmp_path / "signals.db")
    service = DebateService(journal_service=journal)
    decision = {
        "symbol": "BTC-USD",
        "decision": "BUY",
        "confidence": 0.85,
        "risk_veto": False,
        "vetoed_by": [],
        "committee_type": "rule_based_specialists",
        "analyst_count": 2,
        "analysts": [
            {"analyst": "trend", "role": "trend", "direction": "BUY", "confidence": 0.9,
             "weight": 0.7, "evidence_score": 0.8,
             "plan": {"entry": 100, "stop_loss": 95, "target1": 110, "target2": 115}}
        ],
        "evidence_groups": [{"group": "btc:ohlc", "direction": "BUY"}],
        "debate_record": {"status": "completed"},
        "trade_plan": {"entry": 100, "stop_loss": 95, "target1": 110, "target2": 115},
    }
    market_scan = {
        "source": "yahoo",
        "date": datetime.now(timezone.utc).isoformat(),
        "market": "crypto",
    }

    recorded = service._journal_approved_decision(decision, market_scan)
    journal_data = journal.get_signal_journal()

    assert recorded["status"] == "recorded"
    assert journal_data["count"] == 1
    signal = journal_data["signals"][0]
    assert signal["symbol"] == "BTC-USD"
    assert signal["direction"] == "BUY"
    assert signal["analyst"] == "trend"
    assert signal["metadata"]["primary_analyst_role"] == "trend"
    assert signal["metadata"]["approval_status"] == "adjudicated"
    assert signal["metadata"]["origin"] == "run_market_committee"
    assert signal["metadata"]["market_data_source"] == "yahoo"
    assert signal["metadata"]["market"] == "crypto"



def test_market_committee_records_selected_market_in_journal(monkeypatch, tmp_path):
    from openmarkets.services.signal_journal import SignalJournalService

    journal = SignalJournalService(tmp_path / "signals.db")
    item = {
        "ticker": "BTC-USD", "price": 100.0, "ema20": 99.0, "ema50": 98.0,
        "rsi14": 60.0, "macd_histogram": 1.0, "four_hour_trend": "bullish",
        "score": 4, "signal": "BUY",
        "date": datetime.now(timezone.utc).isoformat(), "source": "yahoo",
        "market_analysis": {}, "entry": 100.0, "stop_loss": 95.0,
        "target1": 110.0, "target2": 115.0, "risk_reward": 2.0,
    }
    plan = {
        "entry": 100.0, "stop_loss": 95.0,
        "target1": 110.0, "target2": 115.0,
    }

    class FakeScanner:
        def __init__(self, *args, **kwargs):
            pass

        def scan_market_signals(self, tickers, period, *, market="equities"):
            assert market == "crypto"
            return {"signals": [item]}

    def fake_adjudicate(self, symbol, reports, position="flat", position_context=None):
        return {
            "symbol": symbol, "decision": "BUY", "confidence": 0.85,
            "risk_veto": False, "vetoed_by": [],
            "committee_type": "rule_based_specialists", "analyst_count": 1,
            "analysts": [{
                "analyst": "trend", "role": "trend", "direction": "BUY",
                "confidence": 0.9, "weight": 0.7, "evidence_score": 0.8,
                "plan": plan,
            }],
            "evidence_groups": [], "debate_record": {"status": "completed"},
            "trade_plan": plan,
        }

    monkeypatch.setattr(
        "openmarkets.services.debate.TechnicalAnalysisService", FakeScanner
    )
    monkeypatch.setattr(DebateService, "adjudicate_market_debate", fake_adjudicate)

    result = DebateService(journal_service=journal).run_market_committee(
        ["BTC-USD"], market="crypto"
    )

    journal_data = journal.get_signal_journal()
    assert result["market"] == "crypto"
    assert result["decisions"][0]["market"] == "crypto"
    assert result["decisions"][0]["journal"]["status"] == "recorded"
    assert journal_data["count"] == 1
    assert journal_data["signals"][0]["metadata"]["market"] == "crypto"


def test_wait_or_vetoed_decision_is_not_recorded(tmp_path):
    from openmarkets.services.signal_journal import SignalJournalService

    journal = SignalJournalService(tmp_path / "signals.db")
    service = DebateService(journal_service=journal)
    base_decision = {
        "symbol": "BTC-USD",
        "confidence": 0.0,
        "risk_veto": False,
        "trade_plan": {"entry": 100, "stop_loss": 95, "target1": 110, "target2": 115},
    }

    wait_result = service._journal_approved_decision(
        {**base_decision, "decision": "WAIT"}, {"source": "yahoo"}
    )
    veto_result = service._journal_approved_decision(
        {**base_decision, "decision": "BUY", "risk_veto": True}, {"source": "yahoo"}
    )

    assert wait_result is None
    assert veto_result is None
    assert journal.get_signal_journal()["count"] == 0
