from typing import Any, Callable, Dict, List, Optional
import numpy as np
import pandas as pd
import requests

import config


class OkxSwapClient:
    BASE_URL = "https://www.okx.com"

    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self.session = requests.Session()

    def get_top_symbols(self, limit: int = 150) -> List[str]:
        url = f"{self.BASE_URL}/api/v5/market/tickers"
        resp = self.session.get(url, params={"instType": "SWAP"}, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json().get("data", [])

        usdt_swaps = [
            row
            for row in data
            if str(row.get("instId", "")).endswith("-USDT-SWAP")
        ]
        usdt_swaps.sort(
            key=lambda row: float(row.get("volCcy24h") or 0.0),
            reverse=True,
        )
        return [str(row["instId"]) for row in usdt_swaps[:limit]]

    def get_klines(
        self,
        symbol: str,
        timeframe: str = "15m",
        limit: int = 200,
    ) -> pd.DataFrame:
        bar_map = {
            "1m": "1m",
            "3m": "3m",
            "5m": "5m",
            "15m": "15m",
            "30m": "30m",
            "1h": "1H",
            "2h": "2H",
            "4h": "4H",
            "1d": "1D",
        }
        bar = bar_map.get(timeframe, timeframe)
        url = f"{self.BASE_URL}/api/v5/market/candles"
        resp = self.session.get(
            url,
            params={"instId": symbol, "bar": bar, "limit": str(limit)},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        rows = resp.json().get("data", [])
        if not rows:
            return pd.DataFrame()

        # OKX повертає свічки від новіших до старіших — розвертаємо у хронологічний порядок
        rows = list(reversed(rows))
        df = pd.DataFrame(
            rows,
            columns=[
                "ts",
                "open",
                "high",
                "low",
                "close",
                "vol",
                "volCcy",
                "volCcyQuote",
                "confirm",
            ],
        )
        for col in ["open", "high", "low", "close", "volCcyQuote"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        df["volume"] = df["volCcyQuote"]
        df = df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
        return df[["ts", "open", "high", "low", "close", "volume"]]


def _evaluate_symbol(symbol: str, df: pd.DataFrame, timeframe: str) -> Optional[Dict[str, Any]]:
    closes = df["close"].to_numpy(dtype=float)
    highs = df["high"].to_numpy(dtype=float)
    lows = df["low"].to_numpy(dtype=float)
    vols = df["volume"].to_numpy(dtype=float)

    if len(closes) < 30:
        return None

    last_close = closes[-1]
    prev_close = closes[-4]
    if prev_close <= 0 or last_close <= 0:
        return None

    momentum_pct = round(((last_close - prev_close) / prev_close) * 100.0, 2)
    avg_vol = float(np.mean(vols[-21:-1])) if len(vols) >= 21 and np.mean(vols[-21:-1]) > 0 else 1.0
    volume_ratio = round(float(vols[-1]) / avg_vol, 2)

    tr = np.maximum(
        highs[1:] - lows[1:],
        np.maximum(np.abs(highs[1:] - closes[:-1]), np.abs(lows[1:] - closes[:-1])),
    )
    atr_val = float(np.mean(tr[-14:])) if len(tr) >= 14 else float(np.mean(tr))
    atr_pct = round((atr_val / last_close) * 100.0, 2)

    min_momentum = float(getattr(config, "MIN_MOMENTUM_PCT", 0.5))
    min_vol_ratio = float(getattr(config, "MIN_VOLUME_RATIO", 1.5))
    min_atr_pct = float(getattr(config, "MIN_ATR_PCT", 0.3))
    max_atr_pct = float(getattr(config, "MAX_ATR_PCT", 8.0))
    min_score_standard = float(getattr(config, "MIN_SCORE_STANDARD", 85.0))
    min_score_impulse = float(getattr(config, "MIN_SCORE_IMPULSE", 75.0))
    min_rr = float(getattr(config, "MIN_RR_RATIO", 1.5))
    sweep_bonus = float(getattr(config, "SMC_SWEEP_BONUS", 10.0))
    fvg_bonus = float(getattr(config, "SMC_FVG_BONUS", 10.0))

    if atr_pct < min_atr_pct or atr_pct > max_atr_pct:
        return None
    if abs(momentum_pct) < min_momentum or volume_ratio < min_vol_ratio:
        return None

    side = "LONG" if momentum_pct > 0 else "SHORT"
    is_impulse = abs(momentum_pct) >= 1.5 and volume_ratio >= 2.0
    signal_type = (
        ("PUMP" if side == "LONG" else "DUMP")
        if is_impulse
        else ("LONG_SETUP" if side == "LONG" else "SHORT_SETUP")
    )

    smc_tags: List[str] = []
    smc_points = 0.0
    if side == "LONG" and lows[-2] < np.min(lows[-10:-2]) and last_close > np.min(lows[-10:-2]):
        smc_tags.append("SWEEP")
        smc_points += sweep_bonus
    if side == "SHORT" and highs[-2] > np.max(highs[-10:-2]) and last_close < np.max(highs[-10:-2]):
        smc_tags.append("SWEEP")
        smc_points += sweep_bonus
    if len(highs) >= 3 and lows[-1] > highs[-3] and side == "LONG":
        smc_tags.append("FVG")
        smc_points += fvg_bonus
    if len(lows) >= 3 and highs[-1] < lows[-3] and side == "SHORT":
        smc_tags.append("FVG")
        smc_points += fvg_bonus

    smc_boosted = len(smc_tags) > 0
    score = round(
        min(99.0, 55.0 + abs(momentum_pct) * 6.0 + volume_ratio * 5.0 + smc_points),
        1,
    )

    required_score = min_score_impulse if is_impulse else min_score_standard
    if score < required_score:
        return None

    rr = max(min_rr, 1.5)
    risk_dist = max(atr_val, last_close * 0.005)
    if side == "LONG":
        entry = last_close
        stop_loss = entry - risk_dist
        tp1 = entry + risk_dist * rr
        tp2 = entry + risk_dist * (rr + 1.0)
        tp3 = entry + risk_dist * (rr + 2.5)
    else:
        entry = last_close
        stop_loss = entry + risk_dist
        tp1 = entry - risk_dist * rr
        tp2 = entry - risk_dist * (rr + 1.0)
        tp3 = entry - risk_dist * (rr + 2.5)

    prec = 6 if last_close < 1 else (4 if last_close < 100 else 2)
    return {
        "signal_type": signal_type,
        "symbol": symbol,
        "timeframe": timeframe,
        "side": side,
        "score": score,
        "rr": rr,
        "entry": round(entry, prec),
        "stop_loss": round(stop_loss, prec),
        "tp1": round(tp1, prec),
        "tp2": round(tp2, prec),
        "tp3": round(tp3, prec),
        "momentum_pct": momentum_pct,
        "volume_ratio": volume_ratio,
        "atr_pct": atr_pct,
        "smc_tags": smc_tags,
        "smc_boosted": smc_boosted,
    }


def run_scan(
    client: Any = None,
    on_signal: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    client = client or OkxSwapClient()
    timeframe = getattr(config, "TIMEFRAME", "15m")
    limit = int(getattr(config, "TOP_PAIRS_LIMIT", 150))
    symbols = client.get_top_symbols(limit=limit)

    print(f"=== Початок сканування ({timeframe}) | Пар: {len(symbols)} ===", flush=True)
    scanned = 0
    signals_count = 0
    boosted_count = 0
    errors = 0

    for symbol in symbols:
        try:
            df = client.get_klines(symbol=symbol, timeframe=timeframe, limit=120)
            if df.empty or len(df) < 30:
                continue
            scanned += 1
            sig = _evaluate_symbol(symbol, df, timeframe)
            if sig:
                signals_count += 1
                if sig.get("smc_boosted"):
                    boosted_count += 1
                tags_str = ",".join(sig.get("smc_tags") or [])
                print(
                    f"[SIGNAL] {sig['symbol']} | {sig['signal_type']} | "
                    f"SCORE={sig['score']} | RR={sig['rr']} | smc={tags_str} | "
                    f"smc_boosted={sig['smc_boosted']}",
                    flush=True,
                )
                if on_signal:
                    on_signal(sig)
        except Exception as exc:
            errors += 1
            print(f"[ERR] {symbol}: {exc}", flush=True)

    print(
        f"=== ПІДСУМОК СКАНУВАННЯ === Пар: {scanned} | Сигналів: {signals_count} | "
        f"smc_boosted: {boosted_count} | Помилок: {errors}",
        flush=True,
    )
    return {
        "scanned": scanned,
        "signals": signals_count,
        "smc_boosted": boosted_count,
        "errors": errors,
    }
