"""MCP tools for recording signals and tracking their outcomes."""

from pathlib import Path

from openmarkets.repositories.signal_journal import SignalJournalRepository
from openmarkets.schemas.signal_journal import SignalEvent, SignalSnapshot
from openmarkets.services.utils import ToolRegistrationMixin, tool


class SignalJournalService(ToolRegistrationMixin):
    def __init__(self, database_path: str | Path = "~/.openmarkets/signals.db"):
        self.repository = SignalJournalRepository(database_path)

    @tool(read_only=False, idempotent=True)
    def record_signal(self, signal: SignalSnapshot) -> dict[str, str]:
        """Store an immutable analyst signal in the journal."""
        signal_id = self.repository.add_signal(signal)
        return {"signal_id": signal_id, "status": "recorded"}

    @tool(read_only=False, idempotent=True)
    def record_signal_event(self, event: SignalEvent) -> dict[str, str]:
        """Append a decision, fill, target, stop, or exit event to a signal."""
        event_id = self.repository.append_event(event)
        return {"event_id": event_id, "status": "recorded"}

    @tool
    def get_signal_performance(self) -> dict[str, object]:
        """Summarize analyst accuracy and realized P/L for executed signals."""
        groups: dict[str, dict[str, object]] = {}

        for signal in self.repository.list_signals(500):
            metadata = signal.get("metadata")
            if isinstance(metadata, dict) and metadata.get("test") is True:
                continue
            events = self.repository.list_events(signal["signal_id"])
            decision = next(
                (e.get("decision") for e in reversed(events)
                 if e.get("event_type") == "decision"),
                None,
            )
            target_hits = {
                e.get("target") for e in events
                if e.get("event_type") == "target_hit"
            }
            stop_hit = any(e.get("event_type") == "stop_hit" for e in events)
            executed = decision == "executed"

            lots: list[list[float]] = []
            realized_pnl = 0.0
            for event in events:
                if event.get("event_type") == "fill" and executed:
                    lots.append([float(event["quantity"]), float(event["price"])])
                elif event.get("event_type") == "exit" and executed:
                    remaining = float(event["quantity"])
                    exit_price = float(event["price"])
                    while remaining > 0 and lots:
                        quantity, entry_price = lots[0]
                        closed = min(remaining, quantity)
                        sign = 1.0 if signal["direction"] == "BUY" else -1.0
                        realized_pnl += (exit_price - entry_price) * closed * sign
                        remaining -= closed
                        lots[0][0] -= closed
                        if lots[0][0] <= 1e-12:
                            lots.pop(0)

            for dimension in ("analyst", "provider"):
                key = f"{dimension}:{signal.get(dimension) or 'unknown'}"
                row = groups.setdefault(key, {
                    "name": signal.get(dimension) or "unknown",
                    "type": dimension,
                    "issued_count": 0,
                    "executed_count": 0,
                    "not_executed_count": 0,
                    "outcome_sample_count": 0,
                    "tp1_hit_count": 0,
                    "tp2_hit_count": 0,
                    "tp3_hit_count": 0,
                    "stop_hit_count": 0,
                    "realized_pnl": 0.0,
                })
                row["issued_count"] += 1
                row["executed_count"] += int(executed)
                row["not_executed_count"] += int(decision == "not_executed")
                row["outcome_sample_count"] += int(bool(target_hits) or stop_hit)
                row["tp1_hit_count"] += int(1 in target_hits)
                row["tp2_hit_count"] += int(2 in target_hits)
                row["tp3_hit_count"] += int(3 in target_hits)
                row["stop_hit_count"] += int(stop_hit)
                row["realized_pnl"] += realized_pnl

        results = list(groups.values())
        for row in results:
            sample_count = int(row["outcome_sample_count"])
            row["tp1_hit_rate"] = (
                round(int(row["tp1_hit_count"]) / sample_count, 4)
                if sample_count else None
            )
            row["realized_pnl"] = round(float(row["realized_pnl"]), 8)
        return {"scorecards": results, "count": len(results)}

    @tool
    def get_signal_journal(self, limit: int = 100) -> dict[str, object]:
        """Read recent signals and their recorded event histories."""
        signals = self.repository.list_signals(limit)
        for signal in signals:
            signal["events"] = self.repository.list_events(signal["signal_id"])
        return {"signals": signals, "count": len(signals)}


    @tool
    def export_signal_journal(self) -> dict[str, object]:
        """Export the complete signal journal in a versioned JSON-compatible format."""
        return self.repository.export_data()

    @tool(read_only=False, idempotent=True)
    def import_signal_journal(self, backup: dict[str, object]) -> dict[str, int]:
        """Atomically merge a previously exported signal journal backup."""
        return self.repository.import_data(backup)
