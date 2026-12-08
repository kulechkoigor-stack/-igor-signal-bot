import html
import json
import os
from typing import Any, Dict, List, Tuple

import pandas as pd

STATE_FILE = os.getenv("TRADE_STATE_FILE", "open_trades.json")
MAX_TRADE_BARS = int(os.getenv("MAX_TRADE_BARS", "96"))  # 96 * 15m = 24 години


def load_open_trades(path: str = STATE_FILE) -> List[Dict[str, Any]]:
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
        return [t for t in data if isinstance(t, dict) and t.get("status") == "OPEN"]
    except Exception as exc:
        print(f"[STATE WARN] Не вдалося прочитати {path}: {exc}", flush=True)
        return []


def save_open_trades(trades: List[Dict[str, Any]], path: str = STATE_FILE) -> None:
    open_only = [t for t in trades if t.get("status") == "OPEN"]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(open_only, f, ensure_ascii=False, indent=2)


def add_trade_from_signal(trades: List[Dict[str, Any]], signal: Dict[str, Any]) -> List[Dict[str, Any]]:
    symbol = str(signal["symbol"])
    side = str(signal["side"])

    for t in trades:
        if t.get("symbol") == symbol and t.get("side") == side and t.get("status") == "OPEN":
            return trades

    trades.append(
        {
            "symbol": symbol,
            "timeframe": str(signal.get("timeframe", "15m")),
            "side": side,
            "signal_type": str(signal.get("signal_type", "SETUP")),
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
    )
    return trades


def _format_update_message(trade: Dict[str, Any], event: str, price: float) -> str:
    icon = "🛑" if event == "SL" else ("⏱️" if "TIMEOUT" in event else "✅")
    symbol = html.escape(str(trade["symbol"]))
    tf = html.escape(str(trade.get("timeframe", "15m")))
    side = html.escape(str(trade["side"]))
    safe_event = html.escape(event)
    return (
        f"{icon} <b>{safe_event}</b> | <b>{symbol}</b> ({tf})\n"
        f"Напрямок: <b>{side}</b> | Вхід: <code>{trade['entry']}</code> | Ціна: <code>{price}</code>\n"
        f"SL: <code>{trade['stop_loss']}</code> | TP1: <code>{trade['tp1']}</code> | "
        f"TP2: <code>{trade['tp2']}</code> | TP3: <code>{trade['tp3']}</code>"
    )


def evaluate_open_trades(
    client: Any,
    trades: List[Dict[str, Any]],
    max_bars: int = MAX_TRADE_BARS,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    remaining: List[Dict[str, Any]] = []
    notifications: List[str] = []

    print(f"[TRADES] Перевірка відкритих угод: {len(trades)}", flush=True)

    for trade in trades:
        if trade.get("status") != "OPEN":
            continue

        symbol = str(trade["symbol"])
        tf = str(trade.get("timeframe", "15m"))
        side = str(trade["side"])
        sl = float(trade["stop_loss"])
        tp1 = float(trade["tp1"])
        tp2 = float(trade["tp2"])
        tp3 = float(trade["tp3"])

        try:
            df: pd.DataFrame = client.get_klines(symbol=symbol, timeframe=tf, limit=5)
            if df is None or df.empty:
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
                    print(f"[TRADE EXIT] {symbol} LONG -> SL ({sl})", flush=True)
                    notifications.append(_format_update_message(trade, "SL", sl))
                    closed = True
                else:
                    if not trade.get("tp1_hit") and high >= tp1:
                        trade["tp1_hit"] = True
                        print(f"[TRADE HIT] {symbol} LONG -> TP1 ({tp1})", flush=True)
                        notifications.append(_format_update_message(trade, "TP1", tp1))
                    if not trade.get("tp2_hit") and high >= tp2:
                        trade["tp2_hit"] = True
                        print(f"[TRADE HIT] {symbol} LONG -> TP2 ({tp2})", flush=True)
                        notifications.append(_format_update_message(trade, "TP2", tp2))
                    if high >= tp3:
                        print(f"[TRADE EXIT] {symbol} LONG -> TP3 ({tp3})", flush=True)
                        notifications.append(_format_update_message(trade, "TP3", tp3))
                        closed = True
            else:
                if high >= sl:
                    print(f"[TRADE EXIT] {symbol} SHORT -> SL ({sl})", flush=True)
                    notifications.append(_format_update_message(trade, "SL", sl))
                    closed = True
                else:
                    if not trade.get("tp1_hit") and low <= tp1:
                        trade["tp1_hit"] = True
                        print(f"[TRADE HIT] {symbol} SHORT -> TP1 ({tp1})", flush=True)
                        notifications.append(_format_update_message(trade, "TP1", tp1))
                    if not trade.get("tp2_hit") and low <= tp2:
                        trade["tp2_hit"] = True
                        print(f"[TRADE HIT] {symbol} SHORT -> TP2 ({tp2})", flush=True)
                        notifications.append(_format_update_message(trade, "TP2", tp2))
                    if low <= tp3:
                        print(f"[TRADE EXIT] {symbol} SHORT -> TP3 ({tp3})", flush=True)
                        notifications.append(_format_update_message(trade, "TP3", tp3))
                        closed = True

            if not closed and trade["bars_held"] >= max_bars:
                event = (
                    "TP2_TIMEOUT"
                    if trade.get("tp2_hit")
                    else ("TP1_TIMEOUT" if trade.get("tp1_hit") else "TIMEOUT")
                )
                print(f"[TRADE EXIT] {symbol} {side} -> {event} ({close})", flush=True)
                notifications.append(_format_update_message(trade, event, close))
                closed = True

            if not closed:
                remaining.append(trade)
            else:
                trade["status"] = "CLOSED"

        except Exception as exc:
            print(f"[TRACK ERR] {symbol}: {exc}", flush=True)
            remaining.append(trade)

    return remaining, notifications
