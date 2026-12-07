from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd

import config


def _calc_atr_pct(df: pd.DataFrame, period: int = 14) -> float:
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    close = df["close"].astype(float)
    prev_close = close.shift(1)

    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    atr = tr.rolling(period).mean().iloc[-1]
    last_close = close.iloc[-1]
    if pd.isna(atr) or not last_close or last_close <= 0:
        return 0.0
    return float((atr / last_close) * 100.0)


def _calc_volume_ratio(df: pd.DataFrame, lookback: int = 20) -> float:
    vol = df["volume"].astype(float)
    if len(vol) < lookback + 1:
        return 1.0
    avg_vol = vol.iloc[-(lookback + 1):-1].mean()
    last_vol = vol.iloc[-1]
    if not avg_vol or avg_vol <= 0:
        return 1.0
    return float(last_vol / avg_vol)


def _detect_smc(df: pd.DataFrame, side: str) -> List[str]:
    tags: List[str] = []
    if len(df) < 10:
        return tags

    highs = df["high"].astype(float).values
    lows = df["low"].astype(float).values
    closes = df["close"].astype(float).values

    # Liquidity Sweep (збір ліквідності за локальним екстремумом і повернення всередину)
    prev_high = np.max(highs[-8:-2])
    prev_low = np.min(lows[-8:-2])

    if side == "LONG":
        if lows[-2] < prev_low and closes[-1] > prev_low:
            tags.append("SWEEP")
    elif side == "SHORT":
        if highs[-2] > prev_high and closes[-1] < prev_high:
            tags.append("SWEEP")

    # Fair Value Gap (3-свічковий імбаланс між свічками -3 та -1)
    if side == "LONG":
        if highs[-3] < lows[-1]:
            tags.append("FVG")
    elif side == "SHORT":
        if lows[-3] > highs[-1]:
            tags.append("FVG")

    return tags


def generate_signal(symbol: str, df: pd.DataFrame) -> Optional[Dict[str, Any]]:
    required_cols = {"open", "high", "low", "close", "volume"}
    if df is None or df.empty or not required_cols.issubset(df.columns):
        return None
    if len(df) < 25:
        return None

    close = df["close"].astype(float)
    entry = float(close.iloc[-1])
    base_close = float(close.iloc[-4])  # імпульс за останні 3 свічки (45 хв на 15m)
    if entry <= 0 or base_close <= 0:
        return None

    momentum_pct = ((entry - base_close) / base_close) * 100.0
    abs_momentum = abs(momentum_pct)
    if abs_momentum < config.MIN_MOMENTUM_PCT:
        return None

    side = "LONG" if momentum_pct > 0 else "SHORT"
    is_impulse = abs_momentum >= (config.MIN_MOMENTUM_PCT * 2.0)
    signal_type = "PUMP" if (side == "LONG" and is_impulse) else (
        "DUMP" if (side == "SHORT" and is_impulse) else side
    )

    atr_pct = _calc_atr_pct(df)
    if atr_pct < config.MIN_ATR_PCT or atr_pct > config.MAX_ATR_PCT:
        return None

    vol_ratio = _calc_volume_ratio(df)
    if vol_ratio < config.MIN_VOLUME_RATIO:
        return None

    # Базові рівні SL та TP
    risk_unit = max(entry * (atr_pct / 100.0) * 1.2, entry * 0.002)
    if side == "LONG":
        stop_loss = entry - risk_unit
        tp1 = entry + risk_unit * config.MIN_RR_RATIO
        tp2 = entry + risk_unit * (config.MIN_RR_RATIO * 1.5)
        tp3 = entry + risk_unit * (config.MIN_RR_RATIO * 2.2)
        risk_dist = entry - stop_loss
        reward_dist = tp1 - entry
    else:
        stop_loss = entry + risk_unit
        tp1 = entry - risk_unit * config.MIN_RR_RATIO
        tp2 = entry - risk_unit * (config.MIN_RR_RATIO * 1.5)
        tp3 = entry - risk_unit * (config.MIN_RR_RATIO * 2.2)
        risk_dist = stop_loss - entry
        reward_dist = entry - tp1

    if risk_dist <= 0:
        return None

    rr_ratio = reward_dist / risk_dist
    if rr_ratio < config.MIN_RR_RATIO:
        return None

    # Базовий скор (0..80) + м'який бонус SMC (+10 за SWEEP, +10 за FVG)
    momentum_pts = min(35.0, abs_momentum * 12.0)
    volume_pts = min(25.0, vol_ratio * 10.0)
    rr_pts = min(20.0, rr_ratio * 8.0)
    base_score = momentum_pts + volume_pts + rr_pts

    smc_tags = _detect_smc(df, side)
    smc_bonus = 0.0
    if "SWEEP" in smc_tags:
        smc_bonus += config.SMC_SWEEP_BONUS
    if "FVG" in smc_tags:
        smc_bonus += config.SMC_FVG_BONUS

    score = round(base_score + smc_bonus, 2)
    smc_boosted = len(smc_tags) > 0 and smc_bonus > 0

    min_score = (
        config.MIN_SCORE_IMPULSE if is_impulse else config.MIN_SCORE_STANDARD
    )
    if score < min_score:
        return None

    return {
        "symbol": symbol,
        "timeframe": config.TIMEFRAME,
        "side": side,
        "signal_type": signal_type,
        "entry": round(entry, 8),
        "stop_loss": round(stop_loss, 8),
        "tp1": round(tp1, 8),
        "tp2": round(tp2, 8),
        "tp3": round(tp3, 8),
        "rr": round(rr_ratio, 2),
        "momentum_pct": round(momentum_pct, 2),
        "volume_ratio": round(vol_ratio, 2),
        "atr_pct": round(atr_pct, 2),
        "score": score,
        "smc_tags": smc_tags,
        "smc_boosted": smc_boosted,
    }
