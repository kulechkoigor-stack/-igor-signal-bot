import asyncio
import json
import os
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd
from telegram import Bot

import config
from scanner import run_scan


class MarketDataClient:
    """Клієнт ринкових даних: підтримує публічний API OKX (USDT-SWAP), REST API або mock-режим."""

    OKX_BASE_URL = "https://www.okx.com"
    OKX_BAR_MAP = {
        "1m": "1m",
        "3m": "3m",
        "5m": "5m",
        "15m": "15m",
        "30m": "30m",
        "1h": "1H",
        "2h": "2H",
        "4h": "4H",
        "6h": "6H",
        "12h": "12H",
        "1d": "1D",
    }

    def __init__(
        self,
        source: str = "okx",
        base_url: str = "",
        api_key: str = "",
        use_mock: bool = False,
    ):
        self.source = (source or "okx").strip().lower()
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        if use_mock or self.source == "mock":
            self.use_mock = True
        elif self.source == "okx":
            self.use_mock = False
        else:
            self.use_mock = not bool(self.base_url)

    def _get_json(
        self,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        with_auth: bool = False,
    ) -> Any:
        full_url = f"{url}?{urlencode(params)}" if params else url
        headers = {"Accept": "application/json", "User-Agent": "IGOR-Signal-Bot/1.0"}
        if with_auth and self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
            headers["X-API-Key"] = self.api_key

        req = Request(full_url, headers=headers, method="GET")
        with urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw)

    def get_top_symbols(self, limit: int = 150) -> List[str]:
        if self.use_mock:
            return [f"PAIR{i:03d}-USDT-SWAP" for i in range(1, limit + 1)]

        if self.source == "okx":
            payload = self._get_json(
                f"{self.OKX_BASE_URL}/api/v5/market/tickers",
                {"instType": "SWAP"},
                with_auth=False,
            )
            rows = payload.get("data", []) if isinstance(payload, dict) else []
            usdt_swaps = [
                row
                for row in rows
                if str(row.get("instId", "")).endswith("-USDT-SWAP")
            ]
            usdt_swaps.sort(
                key=lambda row: float(row.get("volCcy24h") or 0.0),
                reverse=True,
            )
            return [str(row["instId"]) for row in usdt_swaps[:limit]]

        data = self._get_json(f"{self.base_url}/symbols", {"limit": limit}, with_auth=True)
        if isinstance(data, list):
            return [str(x) for x in data[:limit]]
        if isinstance(data, dict) and isinstance(data.get("symbols"), list):
            return [str(x) for x in data["symbols"][:limit]]
        return []

    def get_klines(
        self,
        symbol: str,
        timeframe: str = "15m",
        limit: int = 120,
    ) -> pd.DataFrame:
        if self.use_mock:
            return self._mock_klines(symbol, rows=limit)

        if self.source == "okx":
            bar = self.OKX_BAR_MAP.get(timeframe, timeframe)
            payload = self._get_json(
                f"{self.OKX_BASE_URL}/api/v5/market/candles",
                {"instId": symbol, "bar": bar, "limit": str(limit)},
                with_auth=False,
            )
            rows = payload.get("data", []) if isinstance(payload, dict) else []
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
            for col in ("open", "high", "low", "close", "volCcyQuote"):
                df[col] = pd.to_numeric(df[col], errors="coerce")
            df["volume"] = df["volCcyQuote"]
            return df.dropna(subset=["open", "high", "low", "close", "volume"]).reset_index(drop=True)

        data = self._get_json(
            f"{self.base_url}/klines",
            {"symbol": symbol, "timeframe": timeframe, "limit": limit},
            with_auth=True,
        )
        rows = data.get("data", data) if isinstance(data, dict) else data
        if not rows:
            return pd.DataFrame()

        df = pd.DataFrame(rows)
        rename_map = {
            "o": "open",
            "h": "high",
            "l": "low",
            "c": "close",
            "v": "volume",
            "vol": "volume",
        }
        df = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns})
        for col in ("open", "high", "low", "close", "volume"):
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        return df.dropna(subset=["open", "high", "low", "close", "volume"]).reset_index(drop=True)

    @staticmethod
    def _mock_klines(symbol: str, rows: int = 120) -> pd.DataFrame:
        seed = abs(hash(symbol)) % (2**32)
        rng = np.random.default_rng(seed)

        base_price = 10.0 + (seed % 90)
        closes = [base_price]
        for _ in range(1, rows):
            step = rng.normal(0.0, 0.004)
            closes.append(max(0.01, closes[-1] * (1.0 + step)))

        if seed % 15 == 0:
            last_ref = closes[-4]
            closes[-3] = last_ref * 1.003
            closes[-2] = last_ref * 1.008
            closes[-1] = last_ref * 1.018

        close_arr = np.array(closes, dtype=float)
        open_arr = np.roll(close_arr, 1)
        open_arr[0] = close_arr[0]

        spread = np.abs(rng.normal(0.003, 0.0015, size=rows)) * close_arr
        high_arr = np.maximum(open_arr, close_arr) + spread
        low_arr = np.minimum(open_arr, close_arr) - spread

        if seed % 15 == 0:
            low_arr[-2] = min(low_arr[-8:-2]) * 0.996
            close_arr[-1] = max(close_arr[-1], min(low_arr[-8:-2]) * 1.004)
            high_arr[-1] = max(high_arr[-1], close_arr[-1] * 1.003)
            low_arr[-1] = max(low_arr[-1], high_arr[-3] * 1.001)
            high_arr[-2] = max(high_arr[-2], low_arr[-1] * 0.999)

        vol_base = rng.uniform(500.0, 2000.0, size=rows)
        vol_base[-1] = vol_base[-1] * (2.5 if seed % 15 == 0 else 1.0)

        return pd.DataFrame(
            {
                "open": open_arr,
                "high": high_arr,
                "low": low_arr,
                "close": close_arr,
                "volume": vol_base,
            }
        )


def format_signal_message(signal: Dict[str, Any]) -> str:
    smc_tags = signal.get("smc_tags") or []
    smc_text = ", ".join(smc_tags) if smc_tags else "немає"
    return (
        f"🚨 <b>{signal['signal_type']}</b> | <b>{signal['symbol']}</b> ({signal['timeframe']})\n"
        f"Напрямок: <b>{signal['side']}</b> | Score: <b>{signal['score']}</b> | R:R: <b>{signal['rr']}</b>\n"
        f"Вхід: <code>{signal['entry']}</code> | SL: <code>{signal['stop_loss']}</code>\n"
        f"TP1: <code>{signal['tp1']}</code> | TP2: <code>{signal['tp2']}</code> | TP3: <code>{signal['tp3']}</code>\n"
        f"Імпульс: <b>{signal['momentum_pct']}%</b> | Об'єм x<b>{signal['volume_ratio']}</b> | ATR: <b>{signal['atr_pct']}%</b>\n"
        f"SMC: <b>{smc_text}</b> (boosted: <b>{'так' if signal.get('smc_boosted') else 'ні'}</b>)"
    )


async def send_telegram_messages(messages: List[str]) -> None:
    if not messages:
        return
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        print(
            "[WARN] BOT_TOKEN/TELEGRAM_BOT_TOKEN або CHAT_ID/TELEGRAM_CHAT_ID не задані — відправка в Telegram пропущена.",
            flush=True,
        )
        return

    async with Bot(token=config.TELEGRAM_BOT_TOKEN) as bot:
        for msg in messages:
            await bot.send_message(
                chat_id=config.TELEGRAM_CHAT_ID,
                text=msg,
                parse_mode="HTML",
            )


def build_client() -> MarketDataClient:
    source = os.getenv("DATA_SOURCE", getattr(config, "DATA_SOURCE", "okx")).strip().lower()
    api_url = (
        os.getenv("DATA_API_URL", "").strip()
        or os.getenv("TRADER_PRO_API_URL", "").strip()
    )
    api_key = (
        os.getenv("DATA_API_KEY", "").strip()
        or os.getenv("TRADER_PRO_API_KEY", "").strip()
    )
    use_mock = os.getenv("USE_MOCK_DATA", "").strip().lower() in ("1", "true", "yes")
    client = MarketDataClient(
        source=source,
        base_url=api_url,
        api_key=api_key,
        use_mock=use_mock,
    )
    mode_label = (
        "MOCK"
        if client.use_mock
        else ("OKX SWAP" if client.source == "okx" else f"API ({client.base_url})")
    )
    print(f"[INIT] Джерело ринкових даних: {mode_label}", flush=True)
    return client


def run_loop() -> None:
    client = build_client()
    run_once = os.getenv("RUN_ONCE", "").strip().lower() in ("1", "true", "yes")
    interval = max(10, int(config.SCAN_INTERVAL_SEC))

    while True:
        cycle_start = time.monotonic()
        queued_messages: List[str] = []

        def on_signal(sig: Dict[str, Any]) -> None:
            queued_messages.append(format_signal_message(sig))

        summary = run_scan(client=client, on_signal=on_signal)

        if queued_messages:
            try:
                asyncio.run(send_telegram_messages(queued_messages))
                print(
                    f"[TG] Відправлено повідомлень: {len(queued_messages)}",
                    flush=True,
                )
            except Exception as exc:
                print(f"[TG ERROR] Не вдалося відправити алерти: {exc}", flush=True)

        if run_once:
            break

        elapsed = time.monotonic() - cycle_start
        sleep_for = max(1.0, interval - elapsed)
        print(
            f"[SLEEP] Наступне сканування через {sleep_for:.1f} сек...",
            flush=True,
        )
        time.sleep(sleep_for)


if __name__ == "__main__":
    run_loop()
