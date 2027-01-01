import asyncio
import os
import time
from typing import Any, Dict, List, Tuple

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


async def send_telegram_messages(messages: List[str]) -> Tuple[int, List[bool]]:
    """Повертає (кількість успішних, список результатів для кожного повідомлення)."""
    if not messages:
        return 0, []
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        print(
            "[WARN] BOT_TOKEN/TELEGRAM_BOT_TOKEN або CHAT_ID/TELEGRAM_CHAT_ID не задані — відправка в Telegram пропущена.",
            flush=True,
        )
        return 0, [False] * len(messages)

    results: List[bool] = []
    async with Bot(token=config.TELEGRAM_BOT_TOKEN) as bot:
        for msg in messages:
            try:
                await bot.send_message(
                    chat_id=config.TELEGRAM_CHAT_ID,
                    text=msg,
                    parse_mode="HTML",
                )
                results.append(True)
            except Exception as exc:
                print(f"[TG MSG ERR] Не вдалося відправити одне повідомлення: {exc}", flush=True)
                results.append(False)
    return sum(results), results


def build_client() -> Any:
    source = str(getattr(config, "DATA_SOURCE", "okx")).strip().lower()
    if source in ("binance", "binance_futures", "fapi"):
        print("[INIT] Джерело ринкових даних: BINANCE FUTURES (LIVE)", flush=True)
        return BinanceFuturesClient(timeout=15)
    print("[INIT] Джерело ринкових даних: OKX SWAP (LIVE)", flush=True)
    return OkxSwapClient(timeout=15)


def run_cycle(client: Any) -> None:
    trades = load_open_trades()
    # evaluate_open_trades повертає і угоди, і повідомлення про їх події
    trades, trade_updates = evaluate_open_trades(client=client, trades=trades)

    # Нові сигнали додаємо до списку угод, але стан ще не зберігаємо
    new_signal_messages: List[str] = []

    def on_signal(sig: Dict[str, Any]) -> None:
        nonlocal trades
        trades = add_trade_from_signal(trades, sig)
        new_signal_messages.append(format_signal_message(sig))

    run_scan(client=client, on_signal=on_signal)

    all_messages = list(trade_updates) + new_signal_messages
    if not all_messages:
        save_open_trades(trades)
        print(f"[INFO] Нових подій немає (відкритих угод: {len(trades)})", flush=True)
        return

    try:
        sent, results = asyncio.run(send_telegram_messages(all_messages))
    except Exception as exc:
        print(f"[TG ERROR] Не вдалося відправити алерти: {exc}", flush=True)
        # Не зберігаємо стан, щоб повідомлення відправилось у наступному циклі
        return

    print(
        f"[TG] Відправлено повідомлень: {sent}/{len(all_messages)} (відкритих угод: {len(trades)})",
        flush=True,
    )

    if all(results):
        save_open_trades(trades)
    else:
        # Частина повідомлень не пішла. Зберігаємо стан, але не втрачаємо угоди:
        # угоди з невідправленими подіями повертаємо в OPEN, щоб подія повторилась.
        failed = len(results) - sum(results)
        print(
            f"[TG WARN] Не відправлено {failed} повідомлень. Стан не оновлено для повторної спроби.",
            flush=True,
        )
        # Пропускаємо збереження, щоб невідправлені закриття не загубились
        return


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
