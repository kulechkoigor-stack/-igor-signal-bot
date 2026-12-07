import asyncio
import json
import os
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pandas as pd
from telegram import Bot

import config
from scanner import run_scan


class OkxMarketDataClient:
    """Клієнт реальних ринкових даних OKX для інструментів USDT-SWAP."""

    BASE_URL = "https://www.okx.com"
    BAR_MAP = {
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

    def __init__(self, timeout: int = 15):
        self.timeout = timeout

    def _get_json(self, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        query = f"?{urlencode(params)}" if params else ""
        url = f"{self.BASE_URL}{path}{query}"
        headers = {
            "Accept": "application/json",
            "User-Agent": "IGOR-Signal-Bot/1.0",
        }
        req = Request(url, headers=headers, method="GET")
        with urlopen(req, timeout=self.timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw)

    def get_top_symbols(self, limit: int = 150) -> List[str]:
        payload = self._get_json("/api/v5/market/tickers", {"instType": "SWAP"})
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

    def get_klines(
        self,
        symbol: str,
        timeframe: str = "15m",
        limit: int = 120,
    ) -> pd.DataFrame:
        bar = self.BAR_MAP.get(timeframe, timeframe)
        payload = self._get_json(
            "/api/v5/market/candles",
            {"instId": symbol, "bar": bar, "limit": str(limit)},
        )
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        if not rows:
            return pd.DataFrame()

        # OKX повертає свічки від новіших до старіших — переводимо у хронологічний порядок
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


def build_client() -> OkxMarketDataClient:
    print("[INIT] Джерело ринкових даних: OKX SWAP (LIVE)", flush=True)
    return OkxMarketDataClient(timeout=15)


def run_loop() -> None:
    client = build_client()
    run_once = os.getenv("RUN_ONCE", "").strip().lower() in ("1", "true", "yes")
    interval = max(10, int(config.SCAN_INTERVAL_SEC))

    while True:
        cycle_start = time.monotonic()
        queued_messages: List[str] = []

        def on_signal(sig: Dict[str, Any]) -> None:
            queued_messages.append(format_signal_message(sig))

        run_scan(client=client, on_signal=on_signal)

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
