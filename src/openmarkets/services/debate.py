"""Evidence-weighted market debate adjudication."""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Literal

from openmarkets.core.types import Period
from openmarkets.schemas.signal_journal import SignalSnapshot
from openmarkets.services.adapter import ServiceAdapter
from openmarkets.services.llm_committee import analyze_specialist
from openmarkets.services.signal_journal import SignalJournalService
from openmarkets.services.technical_analysis import TechnicalAnalysisService
from openmarkets.services.utils import tool


class DebateService(ServiceAdapter):
    """Evaluate specialist reports without reducing the decision to vote counts."""

    def __init__(
        self,
        *,
        runtime: Any | None = None,
        session: Any | None = None,
        journal_service: SignalJournalService | None = None,
        iran_options_service: Any | None = None,
    ):
        super().__init__(runtime=runtime, session=session)
        self._journal_service = journal_service
        self._iran_options_service = iran_options_service

    def _journal_approved_decision(
        self,
        result: dict[str, Any],
        market_scan: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Persist only adjudicated directional decisions with a valid trade plan."""
        if self._journal_service is None:
            return None
        direction = result.get("decision")
        if direction not in ("BUY", "SELL") or result.get("risk_veto"):
            return None
        plan = result.get("trade_plan")
        if not isinstance(plan, dict):
            return None
        try:
            contributors = [
                report for report in result.get("analysts", [])
                if report.get("direction") == direction and report.get("plan") == plan
            ]
            primary_analyst = max(
                contributors,
                key=lambda report: float(report.get("weight") or 0.0),
                default={},
            )
            signal = SignalSnapshot(
                symbol=str(result["symbol"]),
                direction=direction,
                entry=plan["entry"],
                stop_loss=plan["stop_loss"],
                take_profit_1=plan["target1"],
                take_profit_2=plan.get("target2"),
                analyst=str(primary_analyst.get("analyst") or "OpenMarkets Committee"),
                provider=str(market_scan.get("source") or "unknown"),
                confidence=result.get("confidence"),
                issued_at=market_scan.get("date") or datetime.now(timezone.utc),
                metadata={
                    "schema_version": 1,
                    "origin": "run_market_committee",
                    "market": market_scan.get("market", "equities"),
                    "approval_status": "adjudicated",
                    "judge": "adjudicate_market_debate",
                    "risk_veto": bool(result.get("risk_veto")),
                    "vetoed_by": result.get("vetoed_by", []),
                    "committee_type": result.get("committee_type", "unknown"),
                    "analyst_count": result.get("analyst_count", 0),
                    "primary_analyst_role": primary_analyst.get("role"),
                    "analysts": [
                        {
                            "analyst": report.get("analyst"),
                            "role": report.get("role"),
                            "direction": report.get("direction"),
                            "confidence": report.get("confidence"),
                            "weight": report.get("weight"),
                            "evidence_score": report.get("evidence_score"),
                            "llm_assisted": report.get("llm_assisted", False),
                        }
                        for report in result.get("analysts", [])
                    ],
                    "evidence_groups": result.get("evidence_groups", []),
                    "debate_record": result.get("debate_record", {}),
                    "market_data_timestamp": market_scan.get("date"),
                    "market_data_source": market_scan.get("source"),
                    "trade_plan": plan,
                    "llm_assessments": result.get("llm_assessments", 0),
                    "llm_failures": result.get("llm_failures", 0),
                },
            )
            return self._journal_service.record_signal(signal)
        except Exception as exception:
            return {"status": "error", "reason": str(exception)}

    @property
    def repository(self) -> None:
        """Debate orchestration does not own a dedicated repository."""
        return None

    @tool
    def run_iran_options_committee(
        self,
        underlying: str | None = None,
        expiration: str | None = None,
    ) -> dict[str, Any]:
        """Analyze Iranian option contracts and submit specialist reports to the central market adjudicator.

        Reports use provider-supplied option and underlying price changes.
        Missing execution data triggers a risk veto; no entry or stop is invented.
        """
        if self._iran_options_service is None:
            return {
                "status": "error",
                "reason": "Iranian options module is not enabled alongside the debate module.",
            }

        snapshot = self._iran_options_service.get_iran_option_market(
            underlying=underlying,
            expiration=expiration,
        )
        retrieved_at = datetime.now(timezone.utc).isoformat()
        provider = str(getattr(snapshot, "provider", "unknown")).upper()
        decisions = []

        for contract in getattr(snapshot, "contracts", []):
            def value(name: str) -> Any:
                return getattr(contract, name, None)

            symbol = str(value("symbol") or "")
            side = str(value("side") or "").upper()
            if not symbol:
                continue

            underlying_change = value("underlying_change_pct")
            option_change = value("change_pct")
            evidence_group = f"{provider}:{value('underlying_symbol') or symbol}"

            def make_report(
                analyst: str,
                role: str,
                direction: str,
                confidence: float,
                claim: str,
            ) -> dict[str, Any]:
                return {
                    "analyst": analyst,
                    "role": role,
                    "direction": direction,
                    "confidence": confidence,
                    "reason": claim,
                    "evidence_group": evidence_group,
                    "evidence": [{
                        "source": provider,
                        "claim": claim,
                        "observed_at": retrieved_at,
                        "quality": 0.8,
                        "independence_key": f"{symbol}:{analyst}",
                        "evidence_group": evidence_group,
                    }],
                }

            reports = []

            if underlying_change is not None:
                try:
                    change = float(underlying_change)
                    if math.isfinite(change):
                        direction = (
                            "BUY" if change > 0 else "SELL" if change < 0 else "HOLD"
                        )
                        if side == "PUT":
                            direction = (
                                "SELL" if change > 0 else "BUY" if change < 0 else "HOLD"
                            )
                        reports.append(make_report(
                            "underlying_momentum",
                            "underlying_analyst",
                            direction,
                            min(0.85, 0.55 + abs(change) / 20),
                            f"Underlying price change: {change:.3f}%.",
                        ))
                except (TypeError, ValueError, OverflowError):
                    pass

            if option_change is not None:
                try:
                    change = float(option_change)
                    if math.isfinite(change):
                        direction = "BUY" if change > 0 else "SELL" if change < 0 else "HOLD"
                        reports.append(make_report(
                            "option_momentum",
                            "options_analyst",
                            direction,
                            min(0.85, 0.55 + abs(change) / 20),
                            f"Option last-price change: {change:.3f}%.",
                        ))
                except (TypeError, ValueError, OverflowError):
                    pass

            reports.append({
                "analyst": "options_risk_manager",
                "role": "risk_manager",
                "direction": "WAIT",
                "confidence": 1.0,
                "veto": True,
                "reason": (
                    "No verified option-premium execution plan with defensible "
                    "entry, stop-loss and targets is available from the supplied snapshot."
                ),
            })

            result = self.adjudicate_market_debate(
                symbol=symbol,
                reports=reports,
            )
            result.update({
                "market": "iran_options",
                "provider": provider,
                "retrieved_at": retrieved_at,
                "timestamp_type": "retrieval_time_not_exchange_quote_time",
                "contract": {
                    name: value(name)
                    for name in (
                        "side", "symbol", "contract_name", "underlying_symbol",
                        "strike", "expiration", "remaining_days", "contract_size",
                        "last_price", "closing_price", "yesterday_price",
                        "bid", "bid_size", "ask", "ask_size", "underlying_price",
                        "change_pct", "underlying_change_pct", "volume",
                        "trade_count", "traded_value", "open_interest_reported",
                        "moneyness",
                    )
                },
                "proposed_entry": None,
                "trade_plan_status": "unavailable",
                "trade_plan_reason": (
                    "A defensible option-premium entry, stop-loss and target plan "
                    "cannot be calculated from this snapshot alone."
                ),
            })
            decisions.append(result)

        return {
            "market": "iran_options",
            "provider": provider,
            "retrieved_at": retrieved_at,
            "timestamp_type": "retrieval_time_not_exchange_quote_time",
            "total_contracts": len(decisions),
            "calls_count": getattr(snapshot, "calls_count", 0),
            "puts_count": getattr(snapshot, "puts_count", 0),
            "decisions": decisions,
            "adjudicator": "adjudicate_market_debate",
            "note": "Every contract is adjudicated by the existing central committee. Risk veto prevents unsupported execution signals.",
        }

    @tool
    def run_market_committee(
        self,
        tickers: list[str],
        period: Period = "6mo",
        position_contexts: dict[str, dict[str, Any]] | None = None,
        market: Literal["equities", "crypto", "forex", "commodities"] = "equities",
    ) -> dict[str, Any]:
        scan = TechnicalAnalysisService(runtime=self._runtime, session=self._session).scan_market_signals(
            tickers, period, market=market
        )
        decisions = []
        llm_assessments = 0
        llm_attempts = 0
        llm_failures = 0
        for item in scan.get("signals", []):
            if "error" in item:
                decisions.append({"symbol": item.get("ticker"), "error": item["error"]})
                continue
            symbol = str(item["ticker"])
            price, ema20, ema50 = item["price"], item["ema20"], item["ema50"]
            rsi, histogram = item["rsi14"], item["macd_histogram"]
            trend = "BUY" if price > ema20 > ema50 and item["four_hour_trend"] != "bearish" else "SELL" if price < ema20 < ema50 and item["four_hour_trend"] != "bullish" else "HOLD"
            momentum = "BUY" if rsi >= 55 and histogram > 0 else "SELL" if rsi <= 45 and histogram < 0 else "HOLD"
            ratio = item.get("volume_ratio")
            volume = ("BUY" if item["score"] > 0 else "SELL") if ratio is not None and ratio >= 1.2 and item["score"] != 0 else "WAIT"
            plan = {key: item[key] for key in ("entry", "stop_loss", "target1", "target2") if item.get(key) is not None}
            try:
                entry, stop, target1, target2 = (float(plan[key]) for key in ("entry", "stop_loss", "target1", "target2"))
                reward_risk = float(item.get("risk_reward"))
                finite_plan = all(math.isfinite(value) and value > 0 for value in (entry, stop, target1, target2, reward_risk))
                aligned_plan = (stop < entry < target1 <= target2) if item["signal"] == "BUY" else (stop > entry > target1 >= target2)
                invalid_risk = item["signal"] in ("BUY", "SELL") and (not finite_plan or not aligned_plan or reward_risk < 1.5)
            except (KeyError, TypeError, ValueError, OverflowError):
                invalid_risk = item["signal"] in ("BUY", "SELL")
            observed = item["date"]
            def evidence(name: str, claim: str, source: str = item["source"], observed_at: str = observed, symbol_key: str = symbol) -> list[dict[str, Any]]:
                return [{"source": source, "claim": claim, "observed_at": observed_at, "quality": 0.8, "independence_key": symbol_key + ":" + name, "evidence_group": symbol_key + ":ohlc", "debate_group": symbol_key + ":" + name, "max_age_hours": 168.0}]
            atr = item.get("atr14")
            atr_pct = atr / price * 100 if atr is not None and price else None
            ma = item.get("market_analysis", {})
            pa = ma.get("price_action", {})
            st = ma.get("structure", {})
            sm = ma.get("smart_money", {})
            ichi = ma.get("ichimoku", {})
            pa_dir = "BUY" if pa.get("bullish_engulfing") else "SELL" if pa.get("bearish_engulfing") else "BUY" if pa.get("lower_wick_ratio", 0) >= 0.65 and pa.get("candle_direction") == "bullish" else "SELL" if pa.get("upper_wick_ratio", 0) >= 0.65 and pa.get("candle_direction") == "bearish" else "WAIT"
            st_dir = "BUY" if st.get("bos") == "bullish" else "SELL" if st.get("bos") == "bearish" else "HOLD" if ma.get("status") == "ok" else "WAIT"
            zones = sm.get("order_blocks", []) + sm.get("fair_value_gaps", [])
            bull_zone = any(x.get("type") == "bullish" and x.get("active") and x.get("price_position") == "inside" for x in zones)
            bear_zone = any(x.get("type") == "bearish" and x.get("active") and x.get("price_position") == "inside" for x in zones)
            sm_dir = "BUY" if sm.get("liquidity_sweep") == "low_sweep" else "SELL" if sm.get("liquidity_sweep") == "high_sweep" else "BUY" if bull_zone and not bear_zone else "SELL" if bear_zone and not bull_zone else "WAIT"
            ichi_dir = "BUY" if ichi.get("price_vs_cloud") == "above" and ichi.get("tenkan_kijun") == "bullish" else "SELL" if ichi.get("price_vs_cloud") == "below" and ichi.get("tenkan_kijun") == "bearish" else "HOLD" if ichi else "WAIT"
            bos_dir = "BUY" if st.get("bos") == "bullish" or st.get("choch") == "bullish" else "SELL" if st.get("bos") == "bearish" or st.get("choch") == "bearish" else "WAIT"
            reports = [
                {"analyst":"trend_specialist","role":"trend","direction":trend,"confidence":0.75,"reason":"EMA20/50 و روند چهار‌ساعته","evidence":evidence("trend",str((price,ema20,ema50,item["four_hour_trend"]))),**plan},
                {"analyst":"price_action_specialist","role":"price_action","direction":pa_dir,"confidence":0.65 if pa_dir in ("BUY","SELL") else 0.35,"reason":"الگوهای کندلی و نسبت سایه‌ها: "+str(pa),"evidence":evidence("price_action",str(pa)) if pa else []},
                {"analyst":"market_structure_specialist","role":"market_structure","direction":st_dir,"confidence":0.7 if st_dir in ("BUY","SELL") else 0.4,"reason":"ساختار سویینگ و شکست سقف/کف: "+str(st),"evidence":evidence("market_structure",str(st)) if st else []},
                {"analyst":"momentum_specialist","role":"momentum","direction":momentum,"confidence":0.7,"reason":"RSI14 و MACD histogram","evidence":evidence("momentum",str((rsi,histogram)))},
                {"analyst":"volume_orderflow_specialist","role":"volume_orderflow","direction":volume,"confidence":0.65 if volume!="WAIT" else 0.35,"reason":"نسبت حجم معاملات؛ دفتر سفارش و جریان سفارش متصل نیست","evidence":evidence("volume",str(ratio)) if ratio is not None else []},
                {"analyst":"volatility_specialist","role":"volatility","direction":"HOLD","confidence":0.6 if atr_pct is not None else 0.2,"reason":("ATR14 برابر "+str(round(atr_pct,3))+" درصد قیمت است") if atr_pct is not None else "ATR در دسترس نیست","evidence":evidence("atr",str((atr,atr_pct))) if atr is not None else []},
                {"analyst":"onchain_whale_specialist","role":"onchain_whales","direction":"WAIT","confidence":0.2,"reason":"داده واقعی آن‌چین، تراکنش نهنگ‌ها و جریان صرافی متصل نیست","evidence":[]},
                {"analyst":"fundamental_news_specialist","role":"fundamental_news","direction":"WAIT","confidence":0.2,"reason":"داده بنیادی و اخبار زمان‌دار نماد متصل نیست","evidence":[]},
                {"analyst":"smart_money_specialist","role":"smart_money","direction":sm_dir,"confidence":0.65 if sm_dir in ("BUY","SELL") else 0.35,"reason":"FVG، اوردر‌بلاک و نقدینگی: "+str(sm),"evidence":evidence("smart_money",str(sm)) if sm else []},
                {"analyst":"ichimoku_specialist","role":"ichimoku","direction":ichi_dir,"confidence":0.7 if ichi_dir in ("BUY","SELL") else 0.4,"reason":"موقعیت کومو و تنکان/کیجون: "+str(ichi),"evidence":evidence("ichimoku",str(ichi)) if ichi else []},
                {"analyst":"bos_choch_specialist","role":"bos_choch","direction":bos_dir,"confidence":0.75 if bos_dir in ("BUY","SELL") else 0.35,"reason":"شکست ساختار و تغییر کاراکتر: "+str(st),"evidence":evidence("bos_choch",str(st)) if st else []},
                {"analyst":"risk_manager","role":"risk_manager","direction":"WAIT","confidence":1.0,"veto":invalid_risk,"reason":"حد ضرر، اهداف و نسبت سود به زیان بررسی شد","evidence":evidence("risk",str((plan,item.get("risk_reward")))),**plan},
            ]
            llm_analysts = 0
            symbol_llm_failures = 0
            if self._runtime is not None and self._runtime.llm_base_url and self._runtime.llm_model:
                eligible = [report for report in reports if report.get("role") != "risk_manager" and report.get("evidence")]
                llm_attempts += len(eligible)
                calls = {str(index): (lambda report=report, market_item=item: analyze_specialist(self._runtime, report, market_item)) for index, report in enumerate(eligible)}
                try:
                    assessments = self._runtime.execution.gather(calls)
                except Exception:
                    assessments = {}
                for index, report in enumerate(eligible):
                    assessment = assessments.get(str(index))
                    if assessment is not None:
                        report.update(assessment)
                        report["llm_assisted"] = True
                        llm_analysts += 1
                        llm_assessments += 1
                    else:
                        llm_failures += 1
                        symbol_llm_failures += 1
            position_context = (position_contexts or {}).get(symbol)
            result = self.adjudicate_market_debate(symbol, reports, position_context=position_context)
            market_scan = {**item, "market": market}
            result["market"] = market
            result["market_scan"] = market_scan
            result["committee_type"] = "llm_assisted_specialists" if llm_analysts else "rule_based_specialists"
            result["llm_assessments"] = llm_analysts
            result["llm_failures"] = symbol_llm_failures
            journal_result = self._journal_approved_decision(result, market_scan)
            if journal_result is not None:
                result["journal"] = journal_result
            decisions.append(result)
        return {"market": market, "decisions": decisions, "scanned": len(decisions), "committee_type": "llm_assisted_specialists" if any(x.get("committee_type") == "llm_assisted_specialists" for x in decisions) else "rule_based_specialists", "llm_assessments": llm_assessments, "llm_attempts": llm_attempts, "llm_failures": llm_failures, "note": "LLM specialist assessments are evidence-constrained; deterministic adjudication and risk veto remain authoritative. Track records are not yet calibrated."}

    @tool
    def adjudicate_market_debate(
        self,
        symbol: str,
        reports: list[dict[str, Any]],
        position: str = "flat",
        max_evidence_age_hours: float = 24.0,
        position_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Adjudicate analyst reports using evidence quality, freshness and track record.

        Each report may contain: analyst, role, direction, confidence (0..1),
        track_record (0..1), evidence[], veto, entry, stop_loss, target1, target2.
        Each evidence item may contain: source, claim, observed_at (ISO-8601),
        quality (0..1), independence_key.
        """
        now = datetime.now(timezone.utc)
        directions = {"BUY": 1, "SELL": -1, "HOLD": 0, "WAIT": 0}
        scored: list[dict[str, Any]] = []
        vetoes: list[str] = []

        for index, report in enumerate(reports):
            direction = str(report.get("direction", "WAIT")).upper()
            if direction not in directions:
                continue

            analyst = str(report.get("analyst", f"analyst_{index + 1}"))
            role = str(report.get("role", "specialist")).lower()
            confidence = max(0.0, min(1.0, float(report.get("confidence", 0.5))))
            track_record = max(0.0, min(1.0, float(report.get("track_record", 0.5))))
            evidence_items = report.get("evidence", [])
            evidence_quality = 0.0
            evidence_weight = 0.0
            accepted = 0
            stale = 0

            report_seen: set[str] = set()
            for item in evidence_items:
                if not isinstance(item, dict):
                    continue
                source = str(item.get("source", "unknown"))
                claim = str(item.get("claim", ""))
                key = str(item.get("independence_key") or f"{source}:{claim}")
                if key in report_seen:
                    continue
                report_seen.add(key)

                quality = max(0.0, min(1.0, float(item.get("quality", 0.5))))
                observed = item.get("observed_at")
                freshness = 0.0
                if observed:
                    try:
                        timestamp = datetime.fromisoformat(str(observed).replace("Z", "+00:00"))
                        if timestamp.tzinfo is None:
                            timestamp = timestamp.replace(tzinfo=timezone.utc)
                        age = (now - timestamp).total_seconds() / 3600
                        age_limit = float(item.get("max_age_hours", max_evidence_age_hours))
                        freshness = max(0.0, 1.0 - age / max(1.0, age_limit)) if age >= 0 else 0.0
                    except (ValueError, TypeError):
                        freshness = 0.0
                if freshness == 0:
                    stale += 1
                else:
                    accepted += 1
                evidence_quality += quality * freshness
                evidence_weight += 1.0

            evidence_score = evidence_quality / evidence_weight if evidence_weight else 0.0
            reliability_weight = 0.5 + track_record
            weight = confidence * (0.35 + 0.65 * evidence_score) * reliability_weight if evidence_score > 0 else 0.0
            groups = sorted({str(item.get("evidence_group") or item.get("source", "unknown")) for item in evidence_items if isinstance(item, dict)})
            evidence_group = str(report.get("evidence_group") or ("evidence:" + "+".join(groups) if groups else "ungrounded:" + analyst))

            if role in ("risk_manager", "risk") and report.get("veto") is True:
                vetoes.append(analyst)

            scored.append({
                "analyst": analyst,
                "role": role,
                "direction": direction,
                "confidence": round(confidence, 3),
                "track_record": round(track_record, 3),
                "track_record_provided": "track_record" in report,
                "evidence_score": round(evidence_score, 3),
                "accepted_evidence": accepted,
                "stale_evidence": stale,
                "weight": round(weight, 4),
                "evidence_group": evidence_group,
                "debate_group": str(report.get("debate_group") or ("debate:" + analyst)),
                "evidence_keys": sorted({str(item.get("independence_key") or f"{item.get(chr(115)+chr(111)+chr(117)+chr(114)+chr(99)+chr(101), chr(117)+chr(110)+chr(107)+chr(110)+chr(111)+chr(119)+chr(110))}:{item.get(chr(99)+chr(108)+chr(97)+chr(105)+chr(109), chr(39)+chr(39))}") for item in evidence_items if isinstance(item, dict)}),
                "reason": str(report.get("reason", "")),
                "plan": {
                    key: report[key]
                    for key in ("entry", "stop_loss", "target1", "target2")
                    if key in report
                },
            })

        opening_positions = [{"analyst": x["analyst"], "role": x["role"], "direction": x["direction"], "confidence": x["confidence"], "reason": x["reason"], "evidence_keys": x["evidence_keys"], "evidence_group": x["evidence_group"], "debate_group": x["debate_group"], "evidence_score": x["evidence_score"], "weight": x["weight"]} for x in scored]
        rounds = []
        revisions = []
        source_reports = {str(report.get("analyst", "")): report for report in reports}
        for analyst in scored:
            initial = analyst["direction"]
            if initial not in ("BUY", "SELL"):
                continue
            candidates = [x for x in opening_positions if x["direction"] in ("BUY", "SELL") and x["direction"] != initial and x["debate_group"] != analyst["debate_group"] and x["weight"] > 0]
            independent = {}
            for candidate in candidates:
                group = candidate["evidence_group"]
                if group not in independent or candidate["weight"] > independent[group]["weight"]:
                    independent[group] = candidate
            opponents = sorted(independent.values(), key=lambda x: (-x["weight"], -x["evidence_score"], x["analyst"]))
            challenge_weight = sum(x["weight"] for x in opponents)
            challenge_quality = sum(x["weight"] * x["evidence_score"] for x in opponents) / challenge_weight if challenge_weight else 0.0
            response = {"analyst": analyst["analyst"], "opening_vote": initial, "challenged_by": [x["analyst"] for x in opponents], "challenges": [{"analyst": x["analyst"], "direction": x["direction"], "reason": x["reason"], "evidence_group": x["evidence_group"], "weight": x["weight"]} for x in opponents], "response": "No independent opposing evidence; opening vote retained.", "final_vote": initial}
            if opponents:
                response["response"] = "Opening vote retained after reviewing all independent opposing evidence."
                if challenge_quality >= analyst["evidence_score"] + 0.15 and challenge_weight >= analyst["weight"] * 1.5:
                    analyst["direction"] = opponents[0]["direction"]
                    analyst["plan"] = {}
                    response["response"] = "Vote revised after stronger independent opposing evidence."
                    response["final_vote"] = analyst["direction"]
                    revisions.append({"analyst": analyst["analyst"], "from": initial, "to": analyst["direction"], "persuaded_by": [x["analyst"] for x in opponents], "reason": response["response"]})
            original_report = source_reports.get(analyst["analyst"])
            if opponents and self._runtime is not None and getattr(self._runtime, "llm_base_url", "") and getattr(self._runtime, "llm_model", "") and original_report and original_report.get("evidence"):
                challenges = [{"analyst": x["analyst"], "role": x["role"], "direction": x["direction"], "reason": x["reason"], "evidence_keys": x["evidence_keys"], "evidence_score": x["evidence_score"]} for x in opponents]
                reassessment = analyze_specialist(self._runtime, original_report, {"symbol": symbol}, challenges)
                if reassessment is not None and reassessment.get("evidence"):
                    revised = reassessment["direction"]
                    previous = analyst["direction"]
                    analyst["direction"] = revised
                    analyst["confidence"] = reassessment["confidence"]
                    analyst["reason"] = reassessment["reason"]
                    if revised != previous:
                        analyst["plan"] = {}
                        revisions.append({"analyst": analyst["analyst"], "from": previous, "to": revised, "persuaded_by": [x["analyst"] for x in opponents], "reason": "LLM reconsidered opposing arguments using its own cited evidence."})
                    response["llm_reassessment"] = {"direction": revised, "confidence": reassessment["confidence"], "reason": reassessment["reason"], "evidence": reassessment["evidence"]}
                    response["response"] = "LLM reviewed independent opposing arguments and reassessed its position."
                    response["final_vote"] = analyst["direction"]
            if analyst["direction"] not in ("BUY", "SELL"):
                analyst["weight"] = 0.0
            elif analyst["evidence_score"] > 0:
                analyst["weight"] = round(analyst["confidence"] * (0.35 + 0.65 * analyst["evidence_score"]) * (0.5 + analyst["track_record"]), 4)
            else:
                analyst["weight"] = 0.0
            rounds.append(response)
        debate_record = {"status": "completed", "rounds": [{"round": 1, "type": "evidence_cross_examination", "responses": rounds}], "revisions": revisions, "note": "Evidence-based cross-examination with optional LLM rebuttal and evidence-constrained reassessment."}
        grouped = {}
        for item in scored:
            if item["direction"] in ("BUY", "SELL") and item["weight"] > 0:
                group = grouped.setdefault(item["evidence_group"], [])
                group.append(item)
        group_total = 0.0
        group_denominator = 0.0
        group_breakdown = []
        for group_name, members in grouped.items():
            strength = max(member["weight"] for member in members)
            member_weight = sum(member["weight"] for member in members)
            group_score = sum(directions[member["direction"]] * member["weight"] for member in members) / member_weight
            group_total += group_score * strength
            group_denominator += strength
            group_breakdown.append({"group": group_name, "analysts": [member["analyst"] for member in members], "direction": "BUY" if group_score > 0 else "SELL" if group_score < 0 else "NEUTRAL", "conviction": round(group_score, 3), "weight": round(strength, 4)})
        conviction = group_total / group_denominator if group_denominator else 0.0
        if conviction >= 0.20:
            committee_direction = "BUY"
        elif conviction <= -0.20:
            committee_direction = "SELL"
        else:
            committee_direction = "HOLD" if position.lower() in ("long", "short") else "WAIT"
        decision = "WAIT" if vetoes else committee_direction

        def valid_plan(item: dict[str, Any]) -> bool:
            plan = item["plan"]
            try:
                entry, stop = float(plan["entry"]), float(plan["stop_loss"])
                target1, target2 = float(plan["target1"]), float(plan["target2"])
            except (KeyError, TypeError, ValueError):
                return False
            values = (entry, stop, target1, target2)
            if not all(math.isfinite(value) and value > 0 for value in values):
                return False
            if item["direction"] == "BUY":
                return stop < entry < target1 <= target2
            if item["direction"] == "SELL":
                return stop > entry > target1 >= target2
            return False

        aligned = [
            item for item in scored
            if item["direction"] == decision and item["direction"] in ("BUY", "SELL") and valid_plan(item)
        ]
        aligned.sort(key=lambda item: item["weight"], reverse=True)
        if decision in ("BUY", "SELL") and not aligned:
            decision = "WAIT"
        selected_plan = aligned[0]["plan"] if aligned and decision in ("BUY", "SELL") else {}
        position_management: dict[str, Any] = {"status": "NOT_ASSESSED", "reasons": [], "unrealized_pnl_pct": None}
        if position_context is not None:
            side = str(position_context.get("side", "")).lower()
            try:
                entry = float(position_context["average_entry"])
                stop = float(position_context["stop_loss"])
                current = float(position_context["current_price"])
                valid = all(map(math.isfinite, (entry, stop, current))) and entry > 0 and current > 0 and ((side == "long" and stop < entry) or (side == "short" and stop > entry))
            except (KeyError, TypeError, ValueError, OverflowError):
                valid = False
            if side not in ("long", "short") or not valid:
                position_management["reasons"].append("اطلاعات پوزیشن ناقص یا نامعتبر است؛ تصمیم مدیریتی صادر نشد.")
            else:
                pnl = ((current / entry) - 1) * 100 * (1 if side == "long" else -1)
                breached = current <= stop if side == "long" else current >= stop
                opposing = committee_direction == ("SELL" if side == "long" else "BUY")
                status = "EXIT" if breached or opposing else "HOLD"
                reasons = []
                if breached:
                    reasons.append("قیمت فعلی به حد ضرر پوزیشن رسیده یا از آن عبور کرده است.")
                if opposing:
                    reasons.append("جهت رأی کمیته مخالف جهت پوزیشن باز است.")
                if not reasons:
                    reasons.append("حد ضرر نقض نشده و تصمیم کمیته سیگنال مخالف معتبری ندارد.")
                position_management = {"status": status, "side": side.upper(), "average_entry": entry, "current_price": current, "stop_loss": stop, "unrealized_pnl_pct": round(pnl, 3), "reasons": reasons}
                if position_context.get("quantity") is not None:
                    try:
                        quantity = float(position_context["quantity"])
                        if math.isfinite(quantity) and quantity > 0:
                            position_management["quantity"] = quantity
                    except (TypeError, ValueError, OverflowError):
                        pass

        dissent = [
            {"analyst": item["analyst"], "direction": item["direction"], "reason": item["reason"]}
            for item in scored if item["direction"] not in (decision, "HOLD", "WAIT")
        ]

        return {
            "symbol": symbol,
            "decision": decision,
            "conviction": round(conviction, 3),
            "confidence": round(min(1.0, abs(conviction)), 3),
            "risk_veto": bool(vetoes),
            "vetoed_by": vetoes,
            "analyst_count": len(scored),
            "evidence_deduplication": True,
            "evidence_group_count": len(grouped),
            "evidence_groups": group_breakdown,
            "analysts": scored,
            "opening_positions": opening_positions,
            "debate_record": debate_record,
            "dissent": dissent,
            "trade_plan": selected_plan,
            "position_management": position_management,
            "disclaimer": "Decision quality depends on the supplied reports and evidence; this is not a guarantee of performance.",
        }
