"""
trendline_service/adapters.py
------------------------------
Converts raw TwelveData API responses into Candle objects.
Also includes a helper to compute EMA from a candle list (for H4 EMA50).

Usage:
    candles = TwelveDataAdapter.from_api_response(api_json)
    ema50   = TwelveDataAdapter.ema(candles, period=50)
"""

from __future__ import annotations
from datetime import datetime, timezone
from typing import Any
from .models import Candle


class TwelveDataAdapter:

    @staticmethod
    def from_api_response(data: dict[str, Any]) -> list[Candle]:
        """
        Convert TwelveData /time_series response to a list of Candle objects.
        Candles are returned oldest-first (index 0 = oldest).

        TwelveData returns newest-first by default, so we reverse.

        Args:
            data: Raw JSON dict from TwelveData /time_series endpoint

        Returns:
            List of Candle objects sorted oldest → newest
        """
        raw_values: list[dict] = data.get("values", [])
        if not raw_values:
            return []

        # TwelveData returns newest first — reverse for chronological order
        raw_values = list(reversed(raw_values))

        candles = []
        for i, v in enumerate(raw_values):
            ts = TwelveDataAdapter._parse_timestamp(v["datetime"])
            candles.append(Candle(
                index=i,
                timestamp=ts,
                open=float(v["open"]),
                high=float(v["high"]),
                low=float(v["low"]),
                close=float(v["close"]),
                volume=float(v.get("volume", 0)),
            ))

        return candles

    @staticmethod
    def from_list(
        rows: list[dict],
        timestamp_key: str = "datetime",
        oldest_first: bool = False,
    ) -> list[Candle]:
        """
        Generic converter from any list of OHLC dicts.
        Set oldest_first=True if your data is already chronological.
        """
        if not oldest_first:
            rows = list(reversed(rows))

        candles = []
        for i, row in enumerate(rows):
            ts = TwelveDataAdapter._parse_timestamp(row[timestamp_key])
            candles.append(Candle(
                index=i,
                timestamp=ts,
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
                volume=float(row.get("volume", 0)),
            ))
        return candles

    # ------------------------------------------------------------------
    # Indicators
    # ------------------------------------------------------------------

    @staticmethod
    def ema(candles: list[Candle], period: int = 50) -> float | None:
        """
        Compute the current (last bar) EMA value for a given period.
        Returns None if not enough candles.
        """
        if len(candles) < period:
            return None

        closes = [c.close for c in candles]
        k      = 2 / (period + 1)
        ema    = sum(closes[:period]) / period  # SMA seed

        for price in closes[period:]:
            ema = price * k + ema * (1 - k)

        return round(ema, 6)

    @staticmethod
    def atr(candles: list[Candle], period: int = 14) -> float | None:
        """Compute current ATR value."""
        if len(candles) < period + 1:
            return None

        trs = []
        for i in range(1, len(candles)):
            c    = candles[i]
            prev = candles[i - 1]
            tr   = max(
                c.high - c.low,
                abs(c.high - prev.close),
                abs(c.low  - prev.close),
            )
            trs.append(tr)

        return round(sum(trs[-period:]) / period, 6)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_timestamp(value: str) -> datetime:
        """Parse TwelveData datetime string to UTC-aware datetime."""
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(value, fmt)
                return dt.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        raise ValueError(f"Cannot parse timestamp: {value!r}")
