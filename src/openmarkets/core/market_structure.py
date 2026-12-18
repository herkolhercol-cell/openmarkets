"""OHLC-based market structure and smart-money analytics."""
from __future__ import annotations

from typing import Any


def _mid(highs: list[float], lows: list[float], end: int, window: int) -> float | None:
    start = end - window + 1
    if start < 0:
        return None
    return (max(highs[start:end + 1]) + min(lows[start:end + 1])) / 2


def analyze_market_structure(candles: list[dict[str, Any]], pivot: int = 3) -> dict[str, Any]:
    """Compute Ichimoku, confirmed swing breaks, FVG, order blocks and candle clues."""
    bars = [b for b in candles if all(isinstance(b.get(k), (int, float)) for k in ("open", "high", "low", "close"))]
    empty = {"ichimoku": {}, "structure": {}, "smart_money": {}, "price_action": {}}
    if len(bars) < 60:
        return {**empty, "status": "insufficient_ohlc", "observations": len(bars)}
    o = [float(b["open"]) for b in bars]
    h = [float(b["high"]) for b in bars]
    low_prices = [float(b["low"]) for b in bars]
    c = [float(b["close"]) for b in bars]
    i = len(bars) - 1
    tenkan, kijun = _mid(h, low_prices, i, 9), _mid(h, low_prices, i, 26)
    span_b = _mid(h, low_prices, i, 52)
    span_a = (tenkan + kijun) / 2 if tenkan is not None and kijun is not None else None
    cloud_index = i - 26
    current_tenkan = _mid(h, low_prices, cloud_index, 9)
    current_kijun = _mid(h, low_prices, cloud_index, 26)
    current_span_a = (current_tenkan + current_kijun) / 2 if current_tenkan is not None and current_kijun is not None else None
    current_span_b = _mid(h, low_prices, cloud_index, 52)
    cloud = [v for v in (current_span_a, current_span_b) if v is not None]
    ichi = {"tenkan": tenkan, "kijun": kijun, "senkou_a_projected": span_a, "senkou_b_projected": span_b, "senkou_a_current": current_span_a, "senkou_b_current": current_span_b,
            "price_vs_cloud": "above" if len(cloud) == 2 and c[i] > max(cloud) else "below" if len(cloud) == 2 and c[i] < min(cloud) else "inside" if len(cloud) == 2 else "unavailable",
            "tenkan_kijun": "bullish" if tenkan is not None and kijun is not None and tenkan > kijun else "bearish" if tenkan is not None and kijun is not None and tenkan < kijun else "neutral"}
    highs, lows = [], []
    for j in range(pivot, len(bars) - pivot):
        if h[j] == max(h[j-pivot:j+pivot+1]):
            highs.append((j, h[j]))
        if low_prices[j] == min(low_prices[j-pivot:j+pivot+1]):
            lows.append((j, low_prices[j]))
    last_high = highs[-1] if highs else None
    last_low = lows[-1] if lows else None
    prior_high = highs[-2] if len(highs) > 1 else None
    prior_low = lows[-2] if len(lows) > 1 else None
    broke_up = bool(last_high and c[i] > last_high[1] and c[i-1] <= last_high[1])
    broke_down = bool(last_low and c[i] < last_low[1] and c[i-1] >= last_low[1])
    structure = {"last_swing_high": last_high[1] if last_high else None, "last_swing_low": last_low[1] if last_low else None,
                 "prior_swing_high": prior_high[1] if prior_high else None, "prior_swing_low": prior_low[1] if prior_low else None,
                 "bos": "bullish" if broke_up else "bearish" if broke_down else None,
                 "choch": "bullish" if broke_up and prior_low and last_low and last_low[1] < prior_low[1] else "bearish" if broke_down and prior_high and last_high and last_high[1] > prior_high[1] else None}
    fvgs = []
    for j in range(max(2, len(bars)-30), len(bars)-1):
        zone = None
        if low_prices[j] > h[j-2]:
            zone = {"type": "bullish", "low": h[j-2], "high": low_prices[j], "bar": j}
            mitigated = min(low_prices[j+1:]) <= zone["low"]
        elif h[j] < low_prices[j-2]:
            zone = {"type": "bearish", "low": h[j], "high": low_prices[j-2], "bar": j}
            mitigated = max(h[j+1:]) >= zone["high"]
        if zone and not mitigated:
            zone["active"] = True
            zone["price_position"] = "inside" if zone["low"] <= c[i] <= zone["high"] else "above" if c[i] > zone["high"] else "below"
            fvgs.append(zone)
    blocks = []
    if broke_up:
        candidates = [j for j in range(max(0, last_high[0]-10), i) if c[j] < o[j]]
        if candidates:
            j = candidates[-1]
            blocks.append({"type": "bullish", "low": low_prices[j], "high": h[j], "bar": j})
    if broke_down:
        candidates = [j for j in range(max(0, last_low[0]-10), i) if c[j] > o[j]]
        if candidates:
            j = candidates[-1]
            blocks.append({"type": "bearish", "low": low_prices[j], "high": h[j], "bar": j})
    for block in blocks:
        block["active"] = (min(low_prices[block["bar"]+1:]) > block["low"] if block["type"] == "bullish" else max(h[block["bar"]+1:]) < block["high"]) if block["bar"] < i else True
        block["price_position"] = "inside" if block["low"] <= c[i] <= block["high"] else "above" if c[i] > block["high"] else "below"
    smart = {"fair_value_gaps": fvgs[-5:], "order_blocks": [b for b in blocks if b["active"]],
             "liquidity_sweep": "high_sweep" if last_high and h[i] > last_high[1] and c[i] < last_high[1] else "low_sweep" if last_low and low_prices[i] < last_low[1] and c[i] > last_low[1] else None}
    body = abs(c[i]-o[i])
    candle_range = max(h[i]-low_prices[i], 1e-12)
    price_action = {"candle_direction": "bullish" if c[i] > o[i] else "bearish" if c[i] < o[i] else "doji",
                    "body_to_range": body/candle_range,
                    "upper_wick_ratio": (h[i]-max(o[i],c[i]))/candle_range,
                    "lower_wick_ratio": (min(o[i],c[i])-low_prices[i])/candle_range,
                    "bullish_engulfing": bool(c[i] > o[i] and c[i-1] < o[i-1] and o[i] <= c[i-1] and c[i] >= o[i-1]),
                    "bearish_engulfing": bool(c[i] < o[i] and c[i-1] > o[i-1] and o[i] >= c[i-1] and c[i] <= o[i-1])}
    return {"status": "ok", "observations": len(bars), "ichimoku": ichi, "structure": structure, "smart_money": smart, "price_action": price_action}
