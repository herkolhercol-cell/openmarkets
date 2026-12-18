from openmarkets.schemas.signal_journal import SignalEvent, SignalSnapshot
from openmarkets.services.signal_journal import SignalJournalService


def test_record_and_read_signal_with_events(tmp_path):
    service = SignalJournalService(tmp_path / "signals.db")
    signal = SignalSnapshot(
        symbol="AAPL", direction="BUY", entry=100,
        stop_loss=95, take_profit_1=110, analyst="Analyst A",
    )
    service.record_signal(signal)
    event = SignalEvent(
        signal_id=signal.signal_id, event_type="decision",
        decision="not_executed",
    )
    service.record_signal_event(event)

    result = service.get_signal_journal()
    assert result["count"] == 1
    assert result["signals"][0]["signal_id"] == signal.signal_id
    assert result["signals"][0]["events"][0]["decision"] == "not_executed"


def test_performance_calculates_partial_exit_pnl_and_scorecards(tmp_path):
    service = SignalJournalService(tmp_path / "signals.db")
    signal = SignalSnapshot(
        symbol="AAPL", direction="BUY", entry=100,
        stop_loss=95, take_profit_1=110, analyst="Analyst A",
        provider="Provider X",
    )
    service.record_signal(signal)

    events = [
        SignalEvent(signal_id=signal.signal_id, event_type="decision", decision="executed"),
        SignalEvent(signal_id=signal.signal_id, event_type="fill", price=100, quantity=2),
        SignalEvent(signal_id=signal.signal_id, event_type="target_hit", target=1),
        SignalEvent(signal_id=signal.signal_id, event_type="stop_hit", price=95),
        SignalEvent(signal_id=signal.signal_id, event_type="exit", price=110, quantity=1),
    ]
    for event in events:
        service.record_signal_event(event)

    result = service.get_signal_performance()
    assert result["count"] == 2
    analyst = next(row for row in result["scorecards"] if row["type"] == "analyst")
    assert analyst["issued_count"] == 1
    assert analyst["executed_count"] == 1
    assert analyst["tp1_hit_count"] == 1
    assert analyst["stop_hit_count"] == 1
    assert analyst["tp1_hit_rate"] == 1.0
    assert analyst["realized_pnl"] == 10.0


def test_unexecuted_signal_has_no_realized_pnl(tmp_path):
    service = SignalJournalService(tmp_path / "signals.db")
    signal = SignalSnapshot(
        symbol="AAPL", direction="SELL", entry=100,
        stop_loss=105, take_profit_1=90,
    )
    service.record_signal(signal)
    service.record_signal_event(SignalEvent(
        signal_id=signal.signal_id, event_type="decision",
        decision="not_executed",
    ))

    result = service.get_signal_performance()
    assert all(row["realized_pnl"] == 0.0 for row in result["scorecards"])
    assert all(row["not_executed_count"] == 1 for row in result["scorecards"])
