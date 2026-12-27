import pytest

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



def test_export_import_round_trip_preserves_signals_and_events(tmp_path):
    source = SignalJournalService(tmp_path / "source.db")
    signal = SignalSnapshot(
        symbol="AAPL", direction="BUY", entry=100,
        stop_loss=95, take_profit_1=110, analyst="Analyst A",
    )
    source.record_signal(signal)
    source.record_signal_event(SignalEvent(
        signal_id=signal.signal_id, event_type="decision", decision="executed",
    ))
    source.record_signal_event(SignalEvent(
        signal_id=signal.signal_id, event_type="fill", price=100, quantity=2,
    ))

    backup = source.export_signal_journal()
    assert backup["format"] == "openmarkets-signal-journal"
    assert backup["version"] == 1
    assert len(backup["signals"]) == 1
    assert len(backup["events"]) == 2

    target = SignalJournalService(tmp_path / "target.db")
    result = target.import_signal_journal(backup)
    assert result == {"signals_imported": 1, "events_imported": 2}
    restored = target.export_signal_journal()
    assert restored["signals"] == backup["signals"]
    assert restored["events"] == backup["events"]


def test_import_is_idempotent_for_identical_records(tmp_path):
    source = SignalJournalService(tmp_path / "source.db")
    signal = SignalSnapshot(
        symbol="AAPL", direction="BUY", entry=100,
        stop_loss=95, take_profit_1=110,
    )
    source.record_signal(signal)
    backup = source.export_signal_journal()

    target = SignalJournalService(tmp_path / "target.db")
    assert target.import_signal_journal(backup) == {
        "signals_imported": 1, "events_imported": 0,
    }
    assert target.import_signal_journal(backup) == {
        "signals_imported": 0, "events_imported": 0,
    }


def test_import_rejects_conflicting_signal_id_without_partial_write(tmp_path):
    source = SignalJournalService(tmp_path / "source.db")
    signal = SignalSnapshot(
        symbol="AAPL", direction="BUY", entry=100,
        stop_loss=95, take_profit_1=110,
    )
    source.record_signal(signal)
    backup = source.export_signal_journal()

    target = SignalJournalService(tmp_path / "target.db")
    conflicting = SignalSnapshot(
        signal_id=signal.signal_id, symbol="MSFT", direction="BUY",
        entry=100, stop_loss=95, take_profit_1=110,
    )
    target.record_signal(conflicting)

    with pytest.raises(ValueError, match="Signal ID conflict"):
        target.import_signal_journal(backup)
    assert target.export_signal_journal()["signals"] == [conflicting.model_dump(mode="json")]


def test_import_rejects_unknown_event_parent_atomically(tmp_path):
    source = SignalJournalService(tmp_path / "source.db")
    signal = SignalSnapshot(
        symbol="AAPL", direction="BUY", entry=100,
        stop_loss=95, take_profit_1=110,
    )
    source.record_signal(signal)
    backup = source.export_signal_journal()
    backup["signals"] = []
    backup["events"] = [{
        "event_id": "orphan-event",
        "signal_id": "missing-signal",
        "event_type": "decision",
        "decision": "executed",
    }]

    target = SignalJournalService(tmp_path / "target.db")
    with pytest.raises(ValueError, match="unknown signal ID"):
        target.import_signal_journal(backup)
    assert target.export_signal_journal()["signals"] == []
    assert target.export_signal_journal()["events"] == []


def test_import_rejects_unknown_export_version(tmp_path):
    service = SignalJournalService(tmp_path / "signals.db")
    with pytest.raises(ValueError, match="Unsupported"):
        service.import_signal_journal({
            "format": "openmarkets-signal-journal",
            "version": 99,
            "signals": [],
            "events": [],
        })

def test_import_merges_into_existing_journal(tmp_path):
    source = SignalJournalService(tmp_path / "source.db")
    target = SignalJournalService(tmp_path / "target.db")

    existing = SignalSnapshot(
        symbol="AAPL", direction="BUY", entry=100,
        stop_loss=95, take_profit_1=110,
    )
    incoming = SignalSnapshot(
        symbol="MSFT", direction="SELL", entry=200,
        stop_loss=210, take_profit_1=180,
    )
    target.record_signal(existing)
    source.record_signal(incoming)

    result = target.import_signal_journal(source.export_signal_journal())

    assert result == {"signals_imported": 1, "events_imported": 0}
    exported = target.export_signal_journal()
    assert {item["signal_id"] for item in exported["signals"]} == {
        existing.signal_id, incoming.signal_id,
    }


def test_import_rolls_back_new_signal_on_event_id_conflict(tmp_path):
    source = SignalJournalService(tmp_path / "source.db")
    target = SignalJournalService(tmp_path / "target.db")

    existing = SignalSnapshot(
        symbol="AAPL", direction="BUY", entry=100,
        stop_loss=95, take_profit_1=110,
    )
    incoming = SignalSnapshot(
        symbol="MSFT", direction="SELL", entry=200,
        stop_loss=210, take_profit_1=180,
    )
    target.record_signal(existing)
    target.record_signal_event(SignalEvent(
        event_id="shared-event-id",
        signal_id=existing.signal_id,
        event_type="decision",
        decision="not_executed",
    ))
    source.record_signal(incoming)
    source.record_signal_event(SignalEvent(
        event_id="shared-event-id",
        signal_id=incoming.signal_id,
        event_type="decision",
        decision="executed",
    ))

    with pytest.raises(ValueError):
        target.import_signal_journal(source.export_signal_journal())

    exported = target.export_signal_journal()
    assert [item["signal_id"] for item in exported["signals"]] == [
        existing.signal_id,
    ]
    assert len(exported["events"]) == 1
    assert exported["events"][0]["event_id"] == "shared-event-id"
    assert exported["events"][0]["decision"] == "not_executed"


def test_performance_excludes_synthetic_test_signals(tmp_path):
    service = SignalJournalService(tmp_path / "signals.db")
    test_signal = SignalSnapshot(
        symbol="TEST-USD", direction="BUY", entry=100,
        stop_loss=95, take_profit_1=110, analyst="Synthetic QA",
        provider="synthetic-test",
        metadata={"test": True, "purpose": "journal_validation"},
    )
    real_signal = SignalSnapshot(
        symbol="BTC-USD", direction="BUY", entry=100,
        stop_loss=95, take_profit_1=110, analyst="Real Analyst",
        provider="market-feed",
        metadata={"origin": "run_market_committee"},
    )
    service.record_signal(test_signal)
    service.record_signal(real_signal)

    result = service.get_signal_performance()

    assert result["count"] == 2
    assert {row["name"] for row in result["scorecards"]} == {
        "Real Analyst", "market-feed"
    }
    assert all(row["issued_count"] == 1 for row in result["scorecards"])
