from typing import Any, Callable, Dict, List, Optional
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
            row for row in data
            if str(row.get("instId", "")).endswith("-USDT-SWAP")
        ]
        usdt_swaps.sort(
            key=lambda row: float(row.get("volCcy24h") or 0.0),
            reverse=True,
        )
        return [row["instId"] for row in usdt_swaps[:limit]]

    def get_klines(self, symbol: str, timeframe: str = "15m", limit: int = 200) -> pd.DataFrame:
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
                "ts", "open", "high", "low", "close",
                "vol", "volCcy", "volCcyQuote", "confirm",
            ],
        )
        for col in ["open", "high", "low", "close", "volCcyQuote"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        df["volume"] = df["volCcyQuote"]
        df = df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
        return df[["ts", "open", "high", "low", "close", "volume"]]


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
    errors = 0

    for symbol in symbols:
        try:
            df = client.get_klines(symbol=symbol, timeframe=timeframe, limit=120)
            if df.empty or len(df) < 20:
                continue
            scanned += 1
        except Exception as exc:
            errors += 1
            print(f"[ERR] {symbol}: {exc}", flush=True)

    print(
        f"=== ПІДСУМОК СКАНУВАННЯ === Пар: {scanned} | Сигналів: 0 | Помилок: {errors}",
        flush=True,
    )
    return {"scanned": scanned, "signals": 0, "errors": errors}
