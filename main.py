import asyncio
import os
import time
from typing import Any, Dict, List

from telegram import Bot

import config
from scanner import BinanceFuturesClient, OkxSwapClient, run_scan
from trade_tracker import (
    add_trade_from_signal,
    evaluate_open_trades,
    load_open_trades,
    save_open_trades,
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


async def send_telegram_messages(messages: List[str]) -> int:
    if not messages:
        return 0
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        print(
            "[WARN] BOT_TOKEN/TELEGRAM_BOT_TOKEN або CHAT_ID/TELEGRAM_CHAT_ID не задані — відправка в Telegram пропущена.",
            flush=True,
        )
        return 0

    sent_count = 0
    async with Bot(token=config.TELEGRAM_BOT_TOKEN) as bot:
        for msg in messages:
            try:
                await bot.send_message(
                    chat_id=config.TELEGRAM_CHAT_ID,
                    text=msg,
                    parse_mode="HTML",
                )
                sent_count += 1
            except Exception as exc:
                print(f"[TG MSG ERR] Не вдалося відправити одне повідомлення: {exc}", flush=True)
    return sent_count


def build_client() -> Any:
    source = str(getattr(config, "DATA_SOURCE", "okx")).strip().lower()
    if source in ("binance", "binance_futures", "fapi"):
        print("[INIT] Джерело ринкових даних: BINANCE FUTURES (LIVE)", flush=True)
        return BinanceFuturesClient(timeout=15)
    print("[INIT] Джерело ринкових даних: OKX SWAP (LIVE)", flush=True)
    return OkxSwapClient(timeout=15)


def run_cycle(client: Any) -> None:
    trades = load_open_trades()
    trades, trade_updates = evaluate_open_trades(client=client, trades=trades)

    queued_messages: List[str] = list(trade_updates)

    def on_signal(sig: Dict[str, Any]) -> None:
        nonlocal trades
        trades = add_trade_from_signal(trades, sig)
        queued_messages.append(format_signal_message(sig))

    run_scan(client=client, on_signal=on_signal)
    save_open_trades(trades)

    if queued_messages:
        try:
            sent = asyncio.run(send_telegram_messages(queued_messages))
            print(
                f"[TG] Відправлено повідомлень: {sent}/{len(queued_messages)} (відкритих угод: {len(trades)})",
                flush=True,
            )
        except Exception as exc:
            print(f"[TG ERROR] Не вдалося відправити алерти: {exc}", flush=True)
    else:
        print(f"[INFO] Нових подій немає (відкритих угод: {len(trades)})", flush=True)


def run_loop() -> None:
    client = build_client()
    run_once = os.getenv("RUN_ONCE", "").strip().lower() in ("1", "true", "yes")
    interval = max(10, int(config.SCAN_INTERVAL_SEC))

    while True:
        cycle_start = time.monotonic()
        try:
            run_cycle(client)
        except Exception as exc:
            print(f"[CYCLE ERR] Помилка під час циклу: {exc}", flush=True)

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
