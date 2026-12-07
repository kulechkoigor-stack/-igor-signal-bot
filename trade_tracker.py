import json
import os
from typing import Any, Dict, List

import pandas as pd

STATE_FILE = os.getenv("TRADE_STATE_FILE", "open_trades.json")
MAX_TRADE_BARS = int(os.getenv("MAX_TRADE_BARS", "48"))  # 48 * 15m = 12 годин


def load_open_trades(path: str = STATE_FILE) -> List[Dict[str, Any]]:
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_open_trades(trades: List[Dict[str, Any]], path: str = STATE_FILE) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(trades, f, ensure_ascii=False, indent=2)


def add_trade_from_signal(trades: List[Dict[str, Any]], signal: Dict[str, Any]) -> List[Dict[str, Any]]:
    symbol = signal["symbol"]
    side = signal["side"]
    # Уникаємо дубля активної угоди по тій самій парі й напрямку
    for t in trades:
        if t.get("symbol") == symbol and t.get("side") == side and t.get("status") == "OPEN":
            return trades

    trade = {
        "symbol": symbol,
        "timeframe": signal.get("timeframe", "15m"),
        "side": side,
        "signal_type": signal.get("signal_type", "SETUP"),
        "entry": float(signal["entry"]),
        "stop_loss": float(signal["stop_loss"]),
        "tp1": float(signal["tp1"]),
        "tp2": float(signal["tp2"]),
        "tp3": float(signal["tp3"]),
        "tp1_hit": False,
        "tp2_hit": False,
        "bars_held": 0,
        "status": "OPEN",
    }
    trades.append(trade)
    return trades


def _format_update_message(trade: Dict[str, Any], event: str, price: float) -> str:
    icon = "🛑" if event == "SL" else ("⏱️" if "TIMEOUT" in event else "✅")
    return (
        f"{icon} <b>{event}</b> | <b>{trade['symbol']}</b> ({trade['timeframe']})\n"
        f"Напрямок: <b>{trade['side']}</b> | Вхід: <code>{trade['entry']}</code> | Ціна: <code>{price}</code>\n"
        f"SL: <code>{trade['stop_loss']}</code> | TP1: <code>{trade['tp1']}</code> | "
        f"TP2: <code>{trade['tp2']}</code> | TP3: <code>{trade['tp3']}</code>"
    )


def evaluate_open_trades(
    client: Any,
    trades: List[Dict[str, Any]],
    max_bars: int = MAX_TRADE_BARS,
) -> tuple[List[Dict[str, Any]], List[str]]:
    remaining: List[Dict[str, Any]] = []
    notifications: List[str] = []

    for trade in trades:
        if trade.get("status") != "OPEN":
            continue

        symbol = trade["symbol"]
        tf = trade.get("timeframe", "15m")
        side = trade["side"]
        sl = float(trade["stop_loss"])
        tp1 = float(trade["tp1"])
        tp2 = float(trade["tp2"])
        tp3 = float(trade["tp3"])

        try:
            df: pd.DataFrame = client.get_klines(symbol=symbol, timeframe=tf, limit=10)
            if df.empty:
                remaining.append(trade)
                continue

            last_row = df.iloc[-1]
            high = float(last_row["high"])
            low = float(last_row["low"])
            close = float(last_row["close"])

            trade["bars_held"] = int(trade.get("bars_held", 0)) + 1
            closed = False

            if side == "LONG":
                if low <= sl:
                    notifications.append(_format_update_message(trade, "SL", sl))
                    closed = True
                else:
                    if not trade.get("tp1_hit") and high >= tp1:
                        trade["tp1_hit"] = True
                        notifications.append(_format_update_message(trade, "TP1", tp1))
                    if not trade.get("tp2_hit") and high >= tp2:
                        trade["tp2_hit"] = True
                        notifications.append(_format_update_message(trade, "TP2", tp2))
                    if high >= tp3:
                        notifications.append(_format_update_message(trade, "TP3", tp3))
                        closed = True
            else:  # SHORT
                if high >= sl:
                    notifications.append(_format_update_message(trade, "SL", sl))
                    closed = True
                else:
                    if not trade.get("tp1_hit") and low <= tp1:
                        trade["tp1_hit"] = True
                        notifications.append(_format_update_message(trade, "TP1", tp1))
                    if not trade.get("tp2_hit") and low <= tp2:
                        trade["tp2_hit"] = True
                        notifications.append(_format_update_message(trade, "TP2", tp2))
                    if low <= tp3:
                        notifications.append(_format_update_message(trade, "TP3", tp3))
                        closed = True

            if not closed and trade["bars_held"] >= max_bars:
                event = (
                    "TP2_TIMEOUT"
                    if trade.get("tp2_hit")
                    else ("TP1_TIMEOUT" if trade.get("tp1_hit") else "TIMEOUT")
                )
                notifications.append(_format_update_message(trade, event, close))
                closed = True

            if not closed:
                remaining.append(trade)

        except Exception as exc:
            print(f"[TRACK ERR] {symbol}: {exc}", flush=True)
            remaining.append(trade)

    return remaining, notifications
