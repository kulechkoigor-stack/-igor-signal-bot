import logging
import time
from typing import Any, Callable, Dict, List, Optional

import numpy as np
import pandas as pd
import requests

import config

logger = logging.getLogger(__name__)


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

        rows = list(reversed(rows))
        df = pd.DataFrame(
            rows,
            columns=[
                "ts", "open", "high", "low", "close",
                "vol", "volCcy", "volCcyQuote", "confirm",
            ],
        )
        for col in ["open", "high", "low", "close", "volCcyQuote"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        df["volume"] = df["volCcyQuote"]
        df = df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
        return df[["ts", "open", "high", "low", "close", "volume"]]


class BinanceFuturesClient:
    BASE_URL = "https://fapi.binance.com"

    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self.session = requests.Session()

    def get_usdt_futures_symbols(self, limit: int = 150) -> List[str]:
        url = f"{self.BASE_URL}/fapi/v1/exchangeInfo"
        resp = self.session.get(url, timeout=self.timeout)
        print(f"[BINANCE] exchangeInfo STATUS: {resp.status_code}", flush=True)
        resp.raise_for_status()

        data = resp.json()
        symbols_data = data.get("symbols")
        if not isinstance(symbols_data, list):
            raise RuntimeError(f"Binance returned unexpected payload: {data}")

        symbols = [
            str(s["symbol"])
            for s in symbols_data
            if s.get("quoteAsset") == "USDT"
            and s.get("status") == "TRADING"
            and s.get("contractType") == "PERPETUAL"
            and "symbol" in s
        ]
        return symbols[:limit] if limit > 0 else symbols

    def get_top_symbols(self, limit: int = 150) -> List[str]:
        active_symbols = set(self.get_usdt_futures_symbols(limit=0))
        ticker_url = f"{self.BASE_URL}/fapi/v1/ticker/24hr"
        resp = self.session.get(ticker_url, timeout=self.timeout)
        resp.raise_for_status()
        tickers = resp.json()

        if isinstance(tickers, list):
            filtered = [
                row for row in tickers if str(row.get("symbol", "")) in active_symbols
            ]
            filtered.sort(
                key=lambda row: float(row.get("quoteVolume") or 0.0),
                reverse=True,
            )
            ranked = [str(row["symbol"]) for row in filtered]
            if ranked:
                return ranked[:limit]

        return list(active_symbols)[:limit]

    def get_klines(
        self,
        symbol: str,
        timeframe: str = "15m",
        limit: int = 200,
    ) -> pd.DataFrame:
        interval_map = {
            "1m": "1m",
            "3m": "3m",
            "5m": "5m",
            "15m": "15m",
            "30m": "30m",
            "1h": "1h",
            "2h": "2h",
            "4h": "4h",
            "1d": "1d",
        }
        interval = interval_map.get(timeframe, timeframe)
        url = f"{self.BASE_URL}/fapi/v1/klines"
        resp = self.session.get(
            url,
            params={
                "symbol": symbol,
                "interval": interval,
                "limit": min(int(limit), 1500),
            },
            timeout=self.timeout,
        )
        resp.raise_for_status()
        rows = resp.json()
        if not isinstance(rows, list) or not rows:
            return pd.DataFrame()

        df = pd.DataFrame(
            rows,
            columns=[
                "open_time",
                "open",
                "high",
                "low",
                "close",
                "volume_base",
                "close_time",
                "volume",
                "trades",
                "taker_buy_base",
                "taker_buy_quote",
                "ignore",
            ],
        )
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        df["ts"] = df["open_time"]
        df = df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
        return df[["ts", "open", "high", "low", "close", "volume"]]


def _compute_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.where(delta > 0, 0.0).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0.0)).rolling(window=period).mean()
    rs = gain / loss.replace(0.0, np.nan)
    return 100.0 - (100.0 / (1.0 + rs))


def _evaluate_symbol(symbol: str, df_15m: pd.DataFrame, timeframe: str) -> Optional[Dict[str, Any]]:
    if df_15m is None or len(df_15m) < 30:
        return None

    df = df_15m.copy()

    if "atr" not in df.columns:
        high_low = df["high"] - df["low"]
        high_close = np.abs(df["high"] - df["close"].shift())
        low_close = np.abs(df["low"] - df["close"].shift())
        ranges = pd.concat([high_low, high_close, low_close], axis=1)
        df["atr"] = ranges.max(axis=1).rolling(14).mean()

    if "vol_ma" not in df.columns:
        df["vol_ma"] = df["volume"].rolling(window=20).mean()

    if "rsi" not in df.columns:
        df["rsi"] = _compute_rsi(df["close"], period=14)

    # Беремо останню ЗАКРИТУ свічку (передостанню), бо поточна ще змінюється
    if len(df) < 2:
        return None
    latest = df.iloc[-2]

    open_val = float(latest.get("open", 0.0))
    high = float(latest.get("high", 0.0))
    low = float(latest.get("low", 0.0))
    close = float(latest.get("close", 0.0))
    volume = float(latest.get("volume", 0.0))
    vol_ma = float(latest.get("vol_ma", 0.0))
    atr = float(latest.get("atr", 0.0))
    rsi = float(latest.get("rsi", 50.0)) if pd.notna(latest.get("rsi")) else 50.0

    if open_val <= 0.0 or close <= 0.0 or atr <= 0.0 or vol_ma <= 0.0:
        return None

    min_vol_ratio = float(getattr(config, "MIN_VOLUME_RATIO", 2.3))
    volume_ratio = volume / vol_ma
    if volume_ratio < min_vol_ratio:
        return None

    min_mom = float(getattr(config, "MIN_MOMENTUM_PCT", 1.8))
    price_change_pct = (close - open_val) / open_val * 100.0
    candle_range = high - low
    if candle_range <= 0.0:
        return None

    max_wick_ratio = float(getattr(config, "MAX_WICK_RATIO", 0.30))
    max_rsi_long = float(getattr(config, "MAX_RSI_LONG", 85.0))
    min_rsi_short = float(getattr(config, "MIN_RSI_SHORT", 25.0))

    if price_change_pct >= min_mom:
        side = "LONG"
        close_pos_ratio = (high - close) / candle_range
        if close_pos_ratio > max_wick_ratio or rsi > max_rsi_long:
            return None
    elif price_change_pct <= -min_mom:
        side = "SHORT"
        close_pos_ratio = (close - low) / candle_range
        if close_pos_ratio > max_wick_ratio or rsi < min_rsi_short:
            return None
    else:
        return None

    score = 80.0
    if volume_ratio >= 4.0:
        score += 15.0

    # Масиви без останньої (ще не закритої) свічки: [-1] тепер = latest
    lows = df["low"].to_numpy(dtype=float)[:-1]
    highs = df["high"].to_numpy(dtype=float)[:-1]
    smc_tags: List[str] = []
    sweep_bonus = float(getattr(config, "SMC_SWEEP_BONUS", 5.0))
    fvg_bonus = float(getattr(config, "SMC_FVG_BONUS", 5.0))

    if len(lows) >= 11 and side == "LONG" and lows[-1] < np.min(lows[-10:-1]) and close > np.min(lows[-10:-1]):
        smc_tags.append("SWEEP")
        score += sweep_bonus
    if len(highs) >= 11 and side == "SHORT" and highs[-1] > np.max(highs[-10:-1]) and close < np.max(highs[-10:-1]):
        smc_tags.append("SWEEP")
        score += sweep_bonus
    if len(highs) >= 3 and side == "LONG" and lows[-1] > highs[-3]:
        smc_tags.append("FVG")
        score += fvg_bonus
    if len(lows) >= 3 and side == "SHORT" and highs[-1] < lows[-3]:
        smc_tags.append("FVG")
        score += fvg_bonus

    score = round(min(99.0, score), 1)
    min_score_limit = float(
        getattr(config, "MIN_SCORE_NORMAL", getattr(config, "MIN_SCORE_IMPULSE", 75.0))
    )
    if score < min_score_limit:
        return None

    sl_mult = float(getattr(config, "ATR_SL_MULT", 1.8))
    tp1_mult = float(getattr(config, "ATR_TP1_MULT", 1.5))
    tp2_mult = float(getattr(config, "ATR_TP2_MULT", 2.5))
    tp3_mult = float(getattr(config, "ATR_TP3_MULT", 4.0))

    entry = close
    sl_dist = atr * sl_mult
    tp1_dist = atr * tp1_mult
    tp2_dist = atr * tp2_mult
    tp3_dist = atr * tp3_mult

    if side == "LONG":
        sl = entry - sl_dist
        tp1 = entry + tp1_dist
        tp2 = entry + tp2_dist
        tp3 = entry + tp3_dist
    else:
        sl = entry + sl_dist
        tp1 = entry - tp1_dist
        tp2 = entry - tp2_dist
        tp3 = entry - tp3_dist

    if min(entry, sl, tp1, tp2, tp3) <= 0.0:
        return None

    rr = round(tp1_dist / sl_dist, 2) if sl_dist > 0 else 1.5
    atr_pct = round((atr / close) * 100.0, 2)
    signal_type = "PUMP" if side == "LONG" else "DUMP"

    if close < 0.01:
        prec = 8
    elif close < 1:
        prec = 6
    elif close < 100:
        prec = 4
    else:
        prec = 2

    return {
        "signal_type": signal_type,
        "symbol": symbol,
        "timeframe": timeframe,
        "side": side,
        "score": score,
        "rr": rr,
        "entry": round(entry, prec),
        "stop_loss": round(sl, prec),
        "tp1": round(tp1, prec),
        "tp2": round(tp2, prec),
        "tp3": round(tp3, prec),
        "momentum_pct": round(price_change_pct, 2),
        "volume_ratio": round(volume_ratio, 2),
        "atr_pct": atr_pct,
        "smc_tags": smc_tags,
        "smc_boosted": len(smc_tags) > 0,
        "rsi": round(rsi, 1),
    }


def _build_default_client() -> Any:
    source = str(getattr(config, "DATA_SOURCE", "okx")).strip().lower()
    if source in ("binance", "binance_futures", "fapi"):
        return BinanceFuturesClient(timeout=15)
    return OkxSwapClient(timeout=15)


def run_scan(
    client: Any = None,
    on_signal: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    client = client or _build_default_client()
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
                    f"SCORE={sig['score']} | RR={sig['rr']} | RSI={sig.get('rsi')} | "
                    f"smc={tags_str} | smc_boosted={sig['smc_boosted']}",
                    flush=True,
                )
                if on_signal:
                    on_signal(sig)
            time.sleep(0.05)
        except Exception as exc:
            errors += 1
            logger.error("[%s] Помилка сканування: %s", symbol, exc)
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
