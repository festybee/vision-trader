from app.services.time_engine import get_market_state, get_expansion_candle
from app.core.config import get_pair_profile
from app.services.market_data import get_time_series, get_live_price
from app.services.adr_engine import calculate_adr_percent, calculate_adr
from app.services.liquidity_engine import detect_liquidity_sweep, get_previous_day_levels
from app.services.asian_range_engine import get_asian_range
from app.services.london_breakout_engine import detect_london_breakout
from app.services.volatility_engine import detect_volatility
from app.services.trader_guidance_engine import generate_trader_guidance
from app.services.trend_filter import get_h4_trend, h4_agrees_with_bias
from app.services.trendline_engine import get_trendline_signal
from app.services.prev_day_engine import detect_prev_day_signal
from app.session_logic import is_market_open

import logging
logger = logging.getLogger(__name__)


def determine_trade_bias(liquidity_event: str, breakout: dict, environment: str) -> str:
    """
    ICT-correct logic:

    SWEEP BIAS (reversal):
      - Asian High Swept + price closes back below = SELL (institutions grabbed
        buy-side liquidity above and reversed down)
      - Asian Low Swept  + price closes back above = BUY  (institutions grabbed
        sell-side liquidity below and reversed up)
      - Sweep WITHOUT close-back = price is simply breaking out, NOT a reversal.
        Do NOT assign bias — return Neutral.

    BREAKOUT BIAS (continuation):
      - Candle closes above Asian High = Bullish Breakout → BUY continuation
      - Candle closes below Asian Low  = Bearish Breakout → SELL continuation
      - Breakout requires a close — wick alone is a sweep, not a breakout.

    Priority: fresh breakout > confirmed sweep > neutral
    """
    sweep           = liquidity_event.get("event", "No Sweep")
    sweep_confirmed = liquidity_event.get("confirmed", False)
    sweep_stale     = liquidity_event.get("stale", False)
    bo              = breakout.get("breakout", "No Breakout")
    bo_stale        = breakout.get("stale", False)

    if bo == "Bullish Breakout" and not bo_stale:
        if environment in ["Active Expansion", "NY Expansion"]:
            return "Buy Continuation"

    if bo == "Bearish Breakout" and not bo_stale:
        if environment in ["Active Expansion", "NY Expansion"]:
            return "Sell Continuation"

    if not sweep_stale and sweep_confirmed:
        if sweep == "Asian High Swept":
            return "Sell Bias — Liquidity Grabbed Above"
        if sweep == "Asian Low Swept":
            return "Buy Bias — Liquidity Grabbed Below"

    if not sweep_stale and not sweep_confirmed and sweep != "No Sweep":
        return "Neutral — Await Confirmation"

    if environment == "Exhaustion Risk":
        return "Mean Reversion Risk"

    return "Neutral — Await Confirmation"


def classify_environment(adr_percent: float) -> str:
    if adr_percent < 30:
        return "Early Expansion"
    elif 30 <= adr_percent < 60:
        return "Active Expansion"
    elif 60 <= adr_percent < 90:
        return "Mature Move"
    else:
        return "Exhaustion Risk"


def price_vs_asian_range(current_price: float, asian_range: dict) -> str:
    if not asian_range:
        return "No Data"
    if current_price > asian_range["asian_high"]:
        return "Above Asian Range"
    elif current_price < asian_range["asian_low"]:
        return "Below Asian Range"
    else:
        return "Inside Asian Range"


def price_vs_prev_day(current_price: float, prev_levels: dict) -> str:
    if not prev_levels:
        return "No Data"
    if current_price > prev_levels["previous_high"]:
        return "Above Prev Day High"
    elif current_price < prev_levels["previous_low"]:
        return "Below Prev Day Low"
    else:
        return "Inside Prev Day Range"


def get_pair_preview(symbol: str):
    if not is_market_open():
        return {"symbol": symbol, "market_closed": True}

    """Free tier — session, volatility, ADR only. Everything else locked."""
    pair_profile = get_pair_profile(symbol)
    market_state = get_market_state()
    adr_percent  = calculate_adr_percent(symbol)
    volatility_data = detect_volatility(symbol)
    volatility       = volatility_data["state"]

    h1_data = get_time_series(symbol, "1h", 1)
    latest  = h1_data[0]
    live_price_preview = get_live_price(symbol)
    display_price = live_price_preview if live_price_preview else float(latest["close"])

    return {
        "symbol":    symbol,
        "locked":    True,
        "session":   {"state": market_state},
        "volatility":{"state": volatility},
        "range":     {"adr_percent_used": adr_percent, "adr_pips": None},
        "price":     {"close": display_price, "is_live": live_price_preview is not None, "time": latest["datetime"]},
        "liquidity": None,
        "breakout":  None,
        "environment": None,
        "guidance":  None
    }


def get_pair_state(symbol: str):
    if not is_market_open():
        return {"symbol": symbol, "market_closed": True}

    pair_profile  = get_pair_profile(symbol)
    market_state  = get_market_state()
    adr_percent   = calculate_adr_percent(symbol)
    adr_pips      = round(calculate_adr(symbol) * 10000, 1)

    h1_data       = get_time_series(symbol, "1h", 150)  # 150 — largest consumer is trendline_engine
    latest_candle = h1_data[0]
    latest_time   = latest_candle["datetime"]
    live_price    = get_live_price(symbol)
    latest_price  = live_price if live_price else float(latest_candle["close"])

    asian_range     = get_asian_range(symbol)
    prev_levels     = get_previous_day_levels(symbol)
    liquidity       = detect_liquidity_sweep(symbol)
    breakout        = detect_london_breakout(symbol)
    volatility_data = detect_volatility(symbol)
    volatility      = volatility_data["state"]
    atr             = volatility_data["atr"]
    h4              = get_h4_trend(symbol)
    trendline       = get_trendline_signal(symbol, timeframe="1h")
    prev_day_signal = detect_prev_day_signal(symbol, adr_pips, adr_percent)

    expansion_candle = get_expansion_candle(latest_time)
    environment      = classify_environment(adr_percent)
    trade_bias       = determine_trade_bias(liquidity, breakout, environment)

    price_context_asian   = price_vs_asian_range(latest_price, asian_range)
    price_context_prevday = price_vs_prev_day(latest_price, prev_levels)

    # ── H4 trend filter ───────────────────────────────────────────
    h4_blocked = False
    if not h4_agrees_with_bias(h4["trend"], trade_bias):
        logger.info(f"{symbol} — bias '{trade_bias}' blocked by H4 trend ({h4['trend']})")
        h4_blocked = True
        trade_bias = "Neutral — Await Confirmation"

    # ── Trendline confluence — resolved here because trade_bias is finalised ──
    if trendline["available"]:
        sig          = trendline["signal"]
        bias_is_buy  = any(b in trade_bias for b in ("Buy Bias",  "Buy Continuation"))
        bias_is_sell = any(b in trade_bias for b in ("Sell Bias", "Sell Continuation"))
        bias_is_directional = bias_is_buy or bias_is_sell

        if bias_is_directional:
            agrees = (sig == "BUY" and bias_is_buy) or (sig == "SELL" and bias_is_sell)
            trendline["sweep_confirms"] = agrees
            trendline["conflict"]       = not agrees
        else:
            trendline["sweep_confirms"] = False
            trendline["conflict"]       = False

        if trendline["sweep_confirms"] and "sweep_confirmed" not in trendline["reasons"]:
            trendline["reasons"].insert(0, "sweep_confirmed")
            trendline["confidence"] = min(round((trendline["confidence"] or 0) + 0.15, 2), 1.0)
        elif trendline["conflict"]:
            trendline["reasons"].insert(0, "conflict_with_sweep")

    guidance = generate_trader_guidance(
        session_state    = market_state,
        liquidity_event  = liquidity["event"],
        breakout         = breakout["breakout"],
        adr_percent      = adr_percent,
        volatility_state = volatility,
        market_context   = trade_bias,
        pair_profile     = pair_profile,
        symbol           = symbol,
        current_price    = latest_price,
        asian_high       = asian_range["asian_high"] if asian_range else None,
        asian_low        = asian_range["asian_low"]  if asian_range else None,
        prev_day_high    = prev_levels["previous_high"] if prev_levels else None,
        prev_day_low     = prev_levels["previous_low"]  if prev_levels else None,
        adr_pips         = adr_pips,
        swept_level      = liquidity.get("swept_level"),
        sweep_stale      = liquidity.get("stale", False),
        breakout_stale   = breakout.get("stale", False),
        sweep_confirmed  = liquidity.get("confirmed", False),
        sweep_candles_ago = liquidity.get("candles_ago"),
        atr              = atr,
        trendline_signal  = trendline,
        prev_day_signal   = prev_day_signal,
    )

    return {
        "symbol": symbol,
        "session": {
            "state":            market_state,
            "expansion_candle": expansion_candle,
            "pair_profile":     pair_profile
        },
        "price": {
            "close":          latest_price,
            "is_live":        live_price is not None,
            "time":           latest_time,
            "vs_asian_range": price_context_asian,
            "vs_prev_day":    price_context_prevday
        },
        "liquidity": {
            "event":       liquidity["event"],
            "swept_level": liquidity["swept_level"],
            "candles_ago": liquidity["candles_ago"],
            "confirmed":   liquidity["confirmed"],
            "stale":       liquidity["stale"]
        },
        "breakout": {
            "london_breakout": breakout["breakout"],
            "broken_level":    breakout["broken_level"],
            "candles_ago":     breakout["candles_ago"],
            "stale":           breakout["stale"]
        },
        "range": {
            "adr_pips":         adr_pips,
            "adr_percent_used": adr_percent,
            "asian_high":       asian_range["asian_high"] if asian_range else None,
            "asian_low":        asian_range["asian_low"]  if asian_range else None,
            "asian_range_pips": round(asian_range["asian_range"] * 10000, 1) if asian_range else None,
            "prev_day_high":    prev_levels["previous_high"] if prev_levels else None,
            "prev_day_low":     prev_levels["previous_low"]  if prev_levels else None
        },
        "volatility": {
            "state":    volatility,
            "atr_pips": round(atr / (0.01 if "JPY" in symbol else 0.0001), 1) if atr else None
        },
        "h4_trend": {
            "trend":   h4["trend"],
            "ema50":   h4["ema50"],
            "blocked": h4_blocked,
        },
        "environment": {
            "state":          environment,
            "market_context": trade_bias
        },
        "guidance":    guidance,
        "trendline":   trendline,
        "prev_day":    prev_day_signal,
    }