"""Service layer for technical analysis operations.

Provides business logic for retrieving technical indicators, volatility metrics,
support and resistance levels for stock analysis. Acts as an intermediary between
the MCP tools layer and repository layer.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from curl_cffi.requests import Session
from pydantic import Field

from openmarkets.core import indicators
from openmarkets.core.market_structure import analyze_market_structure
from openmarkets.core.provider import validate_provider_resources
from openmarkets.core.runtime import ProviderRuntime
from openmarkets.core.types import AnnualizationFactor, Interval, Period, Ticker
from openmarkets.repositories.indicators import TechnicalIndicatorRepository
from openmarkets.repositories.market_history import MarketHistoryReader
from openmarkets.schemas.history import PriceSource
from openmarkets.schemas.technical_analysis import (
    BollingerSeries,
    IndicatorSeries,
    MACDSeries,
    SupportResistanceLevelsDict,
    TechnicalIndicatorsDict,
    VolatilityMetricsDict,
)
from openmarkets.services.adapter import ServiceAdapter, service_cached
from openmarkets.services.utils import tool

PositiveWindow = Annotated[int, Field(ge=1, le=1000)]
RSIWindow = Annotated[int, Field(ge=2, le=1000)]


class TechnicalAnalysisService(ServiceAdapter):
    """
    Service layer for technical analysis business logic.
    Provides methods to retrieve technical indicators, volatility metrics, and support/resistance levels for a given ticker.
    """

    def __init__(
        self,
        repository: TechnicalIndicatorRepository | None = None,
        session: Session | None = None,
        *,
        runtime: ProviderRuntime | None = None,
    ):
        """Initialize the TechnicalAnalysisService.

        Args:
            repository: Shared local calculations over routed history.
            session: HTTP session for requests.
        """
        super().__init__(runtime=runtime, session=session)
        self._repository = validate_provider_resources(
            repository if repository is not None else TechnicalIndicatorRepository(session=session, runtime=runtime),
            runtime=runtime,
            session=session,
        )

    @property
    def repository(self) -> TechnicalIndicatorRepository:
        """The dependency selected at construction; create a new service to replace it."""
        return self._repository

    @tool
    def scan_market_signals(
        self,
        tickers: list[Ticker],
        period: Period = "6mo",
        *,
        market: Literal["equities", "crypto", "forex", "commodities"] = "equities",
        source: PriceSource | None = None,
        adjusted: bool = False,
    ) -> dict[str, object]:
        """Scan a supported market using technical indicators and risk checks."""
        selected_source = self.resolve_source("scan_market_signals", source)
        history_reader = (
            self.repository.history_reader
            if market == "equities"
            else MarketHistoryReader(market, session=self.session, runtime=self._runtime)
        )
        results = []
        for ticker in dict.fromkeys(tickers):
            try:
                history = history_reader.get_history(
                    ticker, period, "1d", source=selected_source, adjusted=adjusted
                )
                closes = [bar.close for bar in history.data_points]
                valid = [i for i, value in enumerate(closes) if value is not None]
                if len(valid) < 60:
                    raise ValueError("At least 60 valid daily closes are required")
                index = valid[-1]
                observed_at = history.data_points[index].date
                now = datetime.now(timezone.utc)
                if observed_at.tzinfo is None:
                    observed_at = observed_at.replace(tzinfo=timezone.utc)
                age = now - observed_at.astimezone(timezone.utc)
                if age < -timedelta(minutes=5):
                    raise ValueError(f"Latest daily candle is future-dated: {observed_at.isoformat()}")
                if age > timedelta(days=7):
                    raise ValueError(f"Latest daily candle is stale ({age.days} days old): {observed_at.isoformat()}")
                price = closes[index]
                ema20 = indicators.ema(closes, 20)[index]
                ema50 = indicators.ema(closes, 50)[index]
                rsi14 = indicators.rsi(closes, 14)[index]
                macd_value = indicators.macd(closes, 12, 26, 9)[index]
                if (
                    price is None
                    or ema20 is None
                    or ema50 is None
                    or rsi14 is None
                    or macd_value is None
                ):
                    raise ValueError("Insufficient continuous observations for indicator warm-up")

                macd_line, macd_signal, macd_histogram = macd_value
                score = 0
                reasons = []
                if price > ema20 > ema50:
                    score += 2
                    reasons.append("قیمت بالای EMA20 و EMA20 بالای EMA50: روند صعودی")
                elif price < ema20 < ema50:
                    score -= 2
                    reasons.append("قیمت زیر EMA20 و EMA20 زیر EMA50: روند نزولی")
                else:
                    reasons.append("میانگین‌ها هم‌جهت نیستند: روند نامشخص")

                if macd_histogram > 1e-10:
                    score += 1
                    reasons.append("هیستوگرام MACD مثبت است")
                elif macd_histogram < -1e-10:
                    score -= 1
                    reasons.append("هیستوگرام MACD منفی است")

                if rsi14 >= 55:
                    score += 1
                    reasons.append("RSI بالای 55: مومنتوم صعودی")
                elif rsi14 <= 45:
                    score -= 1
                    reasons.append("RSI زیر 45: مومنتوم نزولی")
                else:
                    reasons.append("RSI در محدوده خنثی است")

                prior_volumes = [bar.volume for bar in history.data_points[max(0, index - 20):index] if bar.volume is not None and bar.volume > 0]
                current_volume = history.data_points[index].volume
                volume_ratio = current_volume / (sum(prior_volumes) / len(prior_volumes)) if current_volume is not None and current_volume > 0 and len(prior_volumes) >= 10 else None
                if volume_ratio is not None and volume_ratio >= 1.2 and score != 0:
                    score += 1 if score > 0 else -1
                    reasons.append("حجم معاملات " + str(round(volume_ratio, 2)) + " برابر میانگین ۲۰ روز قبل است: تأیید سیگنال")
                elif volume_ratio is not None:
                    reasons.append("حجم معاملات " + str(round(volume_ratio, 2)) + " برابر میانگین است: تأیید حجمی ندارد")
                four_hour_trend = "unavailable"
                four_hour_candles: list[dict[str, float]] = []
                try:
                    hourly = history_reader.get_history(ticker, period, "1h", source=selected_source, adjusted=adjusted)
                    buckets = {}
                    for bar in hourly.data_points:
                        if (
                            bar.open is None
                            or bar.high is None
                            or bar.low is None
                            or bar.close is None
                        ):
                            continue
                        key = int(bar.date.timestamp() // 14400)
                        buckets.setdefault(key, []).append(bar)
                    for bucket, bars in buckets.items():
                        if (bucket + 1) * 14400 > now.timestamp():
                            continue
                        bars.sort(key=lambda item: item.date)
                        if len(bars) == 4 and all((bars[j].date - bars[j-1].date).total_seconds() == 3600 for j in range(1, 4)):
                            four_hour_candles.append({
                                "open": float(bars[0].open),
                                "high": max(float(b.high) for b in bars if b.high is not None),
                                "low": min(float(b.low) for b in bars if b.low is not None),
                                "close": float(bars[-1].close),
                                "volume": float(sum(b.volume or 0 for b in bars)),
                            })
                    four_closes = [bar["close"] for bar in four_hour_candles]
                    if len(four_closes) >= 60:
                        four_ema20 = indicators.ema(four_closes, 20)[-1]
                        four_ema50 = indicators.ema(four_closes, 50)[-1]
                        if (
                            four_ema20 is not None
                            and four_ema50 is not None
                            and four_closes[-1] > four_ema20 > four_ema50
                        ):
                            four_hour_trend = "bullish"
                            score += 2
                            reasons.append("روند چهار‌ساعته صعودی است: تأیید خرید")
                        elif (
                            four_ema20 is not None
                            and four_ema50 is not None
                            and four_closes[-1] < four_ema20 < four_ema50
                        ):
                            four_hour_trend = "bearish"
                            score -= 2
                            reasons.append("روند چهار‌ساعته نزولی است: تأیید فروش")
                        else:
                            four_hour_trend = "neutral"
                            reasons.append("روند چهار‌ساعته خنثی است: تأیید جهت ندارد")
                    else:
                        reasons.append("داده کافی برای تأیید روند چهار‌ساعته وجود ندارد")
                except Exception as hourly_error:
                    reasons.append("تأیید چهار‌ساعته در دسترس نیست: " + str(hourly_error))
                daily_ohlc = [{k: getattr(bar, k) for k in ("open", "high", "low", "close", "volume")} for bar in history.data_points[:index+1]]
                market_analysis = analyze_market_structure(daily_ohlc)
                four_hour_market_analysis = analyze_market_structure(four_hour_candles)
                signal = "BUY" if score >= 3 else "SELL" if score <= -3 else "HOLD"
                if signal == "BUY" and four_hour_trend != "bullish":
                    signal = "HOLD"
                    reasons.append("سیگنال خرید بدون تأیید صعودی چهار‌ساعته قابل معامله نیست")
                elif signal == "SELL" and four_hour_trend != "bearish":
                    signal = "HOLD"
                    reasons.append("سیگنال فروش بدون تأیید نزولی چهار‌ساعته قابل معامله نیست")

                true_ranges: list[float] = []
                for j, bar in enumerate(history.data_points[:index + 1]):
                    if j == 0:
                        continue
                    previous_close = closes[j - 1]
                    if bar.high is None or bar.low is None or previous_close is None:
                        continue
                    true_ranges.append(max(
                        bar.high - bar.low,
                        abs(bar.high - previous_close),
                        abs(bar.low - previous_close),
                    ))
                atr14 = sum(true_ranges[-14:]) / 14 if len(true_ranges) >= 14 else None
                if atr14 is not None and (not math.isfinite(atr14) or atr14 <= 0):
                    atr14 = None
                entry = price
                stop_loss = target1 = target2 = risk_reward = None
                if (atr14 is None or not math.isfinite(entry) or entry <= 0) and signal in ("BUY", "SELL"):
                    signal = "HOLD"
                if atr14 is not None and signal == "BUY":
                    stop_loss, target1, target2, risk_reward = entry-1.5*atr14, entry+3*atr14, entry+4.5*atr14, 2.0
                elif atr14 is not None and signal == "SELL":
                    stop_loss, target1, target2, risk_reward = entry+1.5*atr14, entry-3*atr14, entry-4.5*atr14, 2.0
                if signal in ("BUY", "SELL"):
                    if (
                        stop_loss is None
                        or target1 is None
                        or target2 is None
                    ):
                        valid_values = False
                        valid_geometry = False
                    else:
                        plan_values = (entry, stop_loss, target1, target2)
                        valid_values = all(
                            math.isfinite(value) and value > 0
                            for value in plan_values
                        )
                        valid_geometry = (
                            stop_loss < entry < target1 <= target2
                            if signal == "BUY"
                            else stop_loss > entry > target1 >= target2
                        )
                    if not valid_values or not valid_geometry:
                        signal = "HOLD"
                        stop_loss = target1 = target2 = risk_reward = None
                results.append({
                    "ticker": ticker,
                    "market": market,
                    "signal": signal,
                    "score": score,
                    "price": price,
                    "entry": entry,
                    "atr14": atr14,
                    "stop_loss": stop_loss,
                    "target1": target1,
                    "target2": target2,
                    "risk_reward": risk_reward,
                    "date": history.data_points[index].date.isoformat(),
                    "ema20": ema20,
                    "ema50": ema50,
                    "rsi14": rsi14,
                    "macd": macd_line,
                    "macd_signal": macd_signal,
                    "macd_histogram": macd_histogram,
                    "volume_ratio": volume_ratio,
                    "four_hour_trend": four_hour_trend,
                    "four_hour_candles": len(four_hour_candles),
                    "market_analysis": market_analysis,
                    "four_hour_market_analysis": four_hour_market_analysis,
                    "reasons": reasons,
                    "source": history.source,
                })
            except Exception as exc:
                results.append({"ticker": ticker, "error": str(exc)})
        return {
            "signals": results,
            "scanned": len(results),
            "method": "EMA20/EMA50 + RSI14 + MACD + volume + mandatory 4h trend confirmation",
            "disclaimer": "Signals are technical snapshots, not guaranteed returns or personalized financial advice.",
        }

    @tool
    def get_technical_indicators(
        self,
        ticker: Ticker,
        period: Period = "1y",
        *,
        source: PriceSource | None = None,
        extended_hours: bool = False,
        adjusted: bool = False,
    ) -> TechnicalIndicatorsDict:
        """
        Retrieve technical indicators for a given ticker and period.

        Args:
            ticker (str): The symbol of the security.
            period (str, optional): Time period for indicators (e.g., '6mo'). Defaults to '1y'.

        Returns:
            TechnicalIndicatorsDict: Technical indicators data.
        """
        return self.repository.get_technical_indicators(
            ticker,
            period,
            source=self.resolve_source("get_technical_indicators", source),
            extended_hours=extended_hours,
            adjusted=adjusted,
        )

    @tool
    def get_volatility_metrics(
        self,
        ticker: Ticker,
        period: Period = "1y",
        annualization_factor: AnnualizationFactor = 252.0,
        *,
        source: PriceSource | None = None,
        extended_hours: bool = False,
        adjusted: bool = False,
    ) -> VolatilityMetricsDict:
        """
        Retrieve volatility metrics for a given ticker and period.

        Args:
            ticker (str): The symbol of the security.
            period (str, optional): Time period for metrics (e.g., '1y'). Defaults to '1y'.

        Returns:
            VolatilityMetricsDict: Volatility metrics data.
        """
        return self.repository.get_volatility_metrics(
            ticker,
            period,
            annualization_factor=annualization_factor,
            source=self.resolve_source("get_volatility_metrics", source),
            extended_hours=extended_hours,
            adjusted=adjusted,
        )

    @tool
    def get_support_resistance_levels(
        self,
        ticker: Ticker,
        period: Period = "6mo",
        *,
        source: PriceSource | None = None,
        extended_hours: bool = False,
        adjusted: bool = False,
    ) -> SupportResistanceLevelsDict:
        """
        Retrieve support and resistance levels for a given ticker and period.

        Args:
            ticker (str): The symbol of the security.
            period (str, optional): Time period for levels (e.g., '6mo'). Defaults to '6mo'.

        Returns:
            SupportResistanceLevelsDict: Support and resistance levels data.
        """
        return self.repository.get_support_resistance_levels(
            ticker,
            period,
            source=self.resolve_source("get_support_resistance_levels", source),
            extended_hours=extended_hours,
            adjusted=adjusted,
        )

    @tool
    @service_cached(ttl=300.0)
    def get_sma(
        self,
        ticker: Ticker,
        window: PositiveWindow = 50,
        period: Period = "1y",
        interval: Interval = "1d",
        *,
        source: PriceSource | None = None,
        extended_hours: bool = False,
        adjusted: bool = False,
    ) -> IndicatorSeries:
        """Calculate a simple moving-average series from observed closes.

        Compute locally with the same conventions for Yahoo and WSJ inputs.
        Results identify source, adjustment policy, and warm-up handling.
        """
        return self.repository.get_line(
            ticker,
            "sma",
            window,
            period,
            interval,
            source=self.resolve_source("get_sma", source),
            extended_hours=extended_hours,
            adjusted=adjusted,
        )

    @tool
    @service_cached(ttl=300.0)
    def get_ema(
        self,
        ticker: Ticker,
        window: PositiveWindow = 20,
        period: Period = "1y",
        interval: Interval = "1d",
        *,
        source: PriceSource | None = None,
        extended_hours: bool = False,
        adjusted: bool = False,
    ) -> IndicatorSeries:
        """Calculate an exponential moving-average series using an SMA seed.

        Compute locally with the same conventions for Yahoo and WSJ inputs.
        Results identify source, adjustment policy, and warm-up handling.
        """
        return self.repository.get_line(
            ticker,
            "ema",
            window,
            period,
            interval,
            source=self.resolve_source("get_ema", source),
            extended_hours=extended_hours,
            adjusted=adjusted,
        )

    @tool
    @service_cached(ttl=300.0)
    def get_rsi(
        self,
        ticker: Ticker,
        window: RSIWindow = 14,
        period: Period = "1y",
        interval: Interval = "1d",
        *,
        source: PriceSource | None = None,
        extended_hours: bool = False,
        adjusted: bool = False,
    ) -> IndicatorSeries:
        """Calculate Wilder RSI; a flat window has RSI 50.

        Compute locally with the same conventions for Yahoo and WSJ inputs.
        Results identify source, adjustment policy, and warm-up handling.
        """
        return self.repository.get_line(
            ticker,
            "rsi",
            window,
            period,
            interval,
            source=self.resolve_source("get_rsi", source),
            extended_hours=extended_hours,
            adjusted=adjusted,
        )

    @tool
    @service_cached(ttl=300.0)
    def get_macd(
        self,
        ticker: Ticker,
        fast_window: PositiveWindow = 12,
        slow_window: PositiveWindow = 26,
        signal_window: PositiveWindow = 9,
        period: Period = "1y",
        interval: Interval = "1d",
        *,
        source: PriceSource | None = None,
        extended_hours: bool = False,
        adjusted: bool = False,
    ) -> MACDSeries:
        """Calculate MACD, signal and histogram with locally computed SMA-seeded EMAs.

        Both price sources use identical calculations; results identify the
        source and adjustment policy. Warm-up observations are omitted.
        """
        return self.repository.get_macd(
            ticker,
            fast_window,
            slow_window,
            signal_window,
            period,
            interval,
            source=self.resolve_source("get_macd", source),
            extended_hours=extended_hours,
            adjusted=adjusted,
        )

    @tool
    @service_cached(ttl=300.0)
    def get_bollinger_bands(
        self,
        ticker: Ticker,
        window: PositiveWindow = 20,
        multiplier: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 2.0,
        period: Period = "1y",
        interval: Interval = "1d",
        *,
        source: PriceSource | None = None,
        extended_hours: bool = False,
        adjusted: bool = False,
    ) -> BollingerSeries:
        """Calculate Bollinger Bands using a simple mean and population standard deviation.

        Both price sources use identical calculations; results identify the
        source and adjustment policy. Warm-up observations are omitted.
        """
        return self.repository.get_bollinger_bands(
            ticker,
            window,
            multiplier,
            period,
            interval,
            source=self.resolve_source("get_bollinger_bands", source),
            extended_hours=extended_hours,
            adjusted=adjusted,
        )
