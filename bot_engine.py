import json
import os
import requests
from datetime import datetime
import yfinance as yf
import pandas as pd
import numpy as np
from ta.trend import SMAIndicator
from ta.momentum import RSIIndicator, ROCIndicator
from ta.volatility import AverageTrueRange
from universe import get_trade_republic_universe, get_stock_details

NTFY_TOPIC = "tr-depot-nischo-2026"
DATA_FILE = "bot_state.json"

def send_push_notification(title, message, priority="default", tags="chart_with_upwards_trend"):
    if not NTFY_TOPIC:
        return
    try:
        url = "https://ntfy.sh" + NTFY_TOPIC
        requests.post(
            url,
            data=message.encode("utf-8"),
            headers={"Title": title.encode("utf-8"), "Priority": priority, "Tags": tags},
            timeout=10
        )
    except Exception:
        pass

def load_state():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "last_updated": "Noch nie",
        "market_safe": True,
        "scanned_count": 0,
        "notified_today": [],
        "agent_config": {
            "min_score": 78,
            "atr_stop_multiplier": 2.0,
            "max_volatility_pct": 4.2,
            "learning_note": "Live-Überwachung aktiv (Fokus: Dip-Käufe & Gewinn-Sicherung)."
        },
        "recommendations": [],
        "portfolio": [],
        "trade_history": []
    }

def save_state(state):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)

def self_optimize_agent(state):
    history = state.get("trade_history", [])
    config = state["agent_config"]
    if len(history) < 3:
        config["learning_note"] = f"Sammle Daten ({len(history)}/3 abgeschlossene Trades für erste Optimierung)."
        return config
    recent = history[-10:]
    avg_gain = sum(t["pnl_pct"] for t in recent) / len(recent)
    if avg_gain < 5.0:
        config["min_score"] = min(92, config["min_score"] + 3)
        config["learning_note"] = f"Durchschnittsrendite bei {avg_gain:.1f}%. Filter verschärft (Min-Score: {config['min_score']})."
    else:
        config["learning_note"] = f"Starke Durchschnittsrendite (+{avg_gain:.1f}%). Strategie optimal kalibriert."
    return config

def check_market_regime():
    spy = yf.download("^GSPC", period="1y", progress=False)
    if spy.empty:
        return True
    close = spy["Close"].squeeze()
    return bool(close.iloc[-1] > close.rolling(200).mean().iloc[-1])

def generate_ai_reasoning(stock_data, is_dip=False):
    if is_dip:
        return f"Technischer Rücksetzer bei niedrigem RSI ({stock_data['rsi']}). Attraktives Niveau, um den Einstiegskurs zu verbilligen."
    return f"Starker Aufwärtstrend über SMA50 & SMA200 bei gesundem RSI ({stock_data['rsi']}). Starkes 3M-Momentum (+{stock_data['mom_3m']}%)."
def analyze_single_df(ticker, df, config):
    try:
        df = df.dropna(subset=["Close", "High", "Low", "Volume"])
        if len(df) < 200:
            return None
        close = df["Close"].squeeze()
        high = df["High"].squeeze()
        low = df["Low"].squeeze()
        vol = df["Volume"].squeeze()
        curr_price = float(close.iloc[-1])
        if curr_price < 5.0:
            return None
        sma50 = float(SMAIndicator(close, window=50).sma_indicator().iloc[-1])
        sma200 = float(SMAIndicator(close, window=200).sma_indicator().iloc[-1])
        rsi = float(RSIIndicator(close, window=14).rsi().iloc[-1])
        atr = float(AverageTrueRange(high, low, close, window=14).average_true_range().iloc[-1])
        atr_pct = (atr / curr_price) * 100
        roc3m = float(ROCIndicator(close, window=63).roc().iloc[-1])
        vol_avg = float(vol.rolling(20).mean().iloc[-1])
        if vol_avg < 100000:
            return None
        vol_ratio = float(vol.iloc[-1] / vol_avg)
        is_dip_buy = (curr_price > sma200) and (rsi < 40) and (atr_pct <= config["max_volatility_pct"])
        is_trend_buy = (curr_price > sma50 > sma200) and (48 <= rsi <= 72) and (atr_pct <= config["max_volatility_pct"])
        if not (is_dip_buy or is_trend_buy):
            return None
        if is_dip_buy:
            total_score = int(round(80 + (40 - rsi)))
            setup_type = "🛒 Dip-Chance"
        else:
            total_score = int(round(30 + min(25, max(0, roc3m * 1.1)) + (15 if 53 <= rsi <= 66 else 8) + min(15, vol_ratio * 10) + max(0, 15 - (atr_pct * 2.5))))
            setup_type = "🚀 Trend-Kauf"
        if total_score >= config["min_score"]:
            return {
                "ticker": ticker,
                "price": round(curr_price, 2),
                "score": min(99, total_score),
                "setup_type": setup_type,
                "is_dip": is_dip_buy,
                "profit_target": round(curr_price * 1.12, 2),
                "atr": round(atr, 2),
                "rsi": round(rsi, 1),
                "mom_3m": round(roc3m, 1)
            }
    except Exception:
        return None
    return None

def run_daily_scan():
    state = load_state()
    today_str = datetime.now().strftime("%Y-%m-%d")
    notified = [x for x in state.get("notified_today", []) if x.startswith(today_str)]
    config = self_optimize_agent(state)
    market_safe = check_market_regime()
    state["market_safe"] = market_safe
    updated_portfolio = []
    for pos in state["portfolio"]:
        df = yf.download(pos["ticker"], period="6mo", progress=False)
        if not df.empty and len(df) >= 20:
            close = df["Close"].squeeze()
            curr_price = float(close.iloc[-1])
            rsi = float(RSIIndicator(close, window=14).rsi().iloc[-1])
            pos["current_price"] = round(curr_price, 2)
            pos["rsi"] = round(rsi, 1)
            if curr_price > pos.get("highest_price", pos["entry_price"]):
                pos["highest_price"] = round(curr_price, 2)
            pnl_pct = round(((curr_price - pos["entry_price"]) / pos["entry_price"]) * 100, 2)
            pos["pnl_pct"] = pnl_pct
            is_dip = (pnl_pct <= -5.0) and (rsi < 38)
            pos["dip_alert"] = is_dip
            dip_key = f"{today_str}_DIP_{pos['ticker']}"
            if is_dip and dip_key not in notified:
                send_push_notification(f"🛒 Dip-Chance: {pos['name']}", f"Aktuell {pnl_pct}% ({curr_price}), RSI {round(rsi, 1)}.", "high", "shopping_cart")
                notified.append(dip_key)
            min_profit_price = pos["entry_price"] * 1.05
            trailing_tp = round(pos["highest_price"] - (pos.get("atr", curr_price * 0.03) * 2.0), 2)
            if pnl_pct >= 8.0 and trailing_tp > min_profit_price:
                pos["take_profit_stop"] = trailing_tp
                is_sell = curr_price <= trailing_tp
                pos["sell_alert"] = is_sell
                sell_key = f"{today_str}_SELL_{pos['ticker']}"
                if is_sell and sell_key not in notified:
                    send_push_notification(f"💰 Gewinn sichern: {pos['name']} (+{pnl_pct}%)", f"Ziel {trailing_tp} erreicht.", "high", "moneybag")
                    notified.append(sell_key)
            else:
                pos["take_profit_stop"] = round(pos["entry_price"] * 1.10, 2)
                pos["sell_alert"] = False
        updated_portfolio.append(pos)
    state["portfolio"] = updated_portfolio
    candidates = []
    held_tickers = {p["ticker"] for p in state["portfolio"]}
    all_tickers = get_trade_republic_universe()
    state["scanned_count"] = len(all_tickers)
    for i in range(0, len(all_tickers), 60):
        batch = [t for t in all_tickers[i:i + 60] if t not in held_tickers]
        if not batch:
            continue
        try:
            data = yf.download(batch, period="1y", group_by="ticker", progress=False, threads=True)
            for ticker in batch:
                df_t = data if len(batch) == 1 else (data[ticker] if ticker in data.columns.get_level_values(0) else None)
                if df_t is None:
                    continue
                res = analyze_single_df(ticker, df_t, config)
                if res and (market_safe or res["is_dip"]):
                        candidates.append(res)
        except Exception:
            continue
    candidates.sort(key=lambda x: x["score"], reverse=True)
    top_picks = candidates[:5]
    for pick in top_picks:
        name, isin = get_stock_details(pick["ticker"])
        pick["name"] = name
        pick["isin"] = isin
        pick["reason"] = generate_ai_reasoning(pick, is_dip=pick["is_dip"])
        rec_key = f"{today_str}_REC_{pick['ticker']}"
        if pick["score"] >= 85 and rec_key not in notified:
            send_push_notification(f"{pick['setup_type']}: {name} ({pick['score']}/100)", f"Kurs: {pick['price']} | ISIN: {isin}", "default", "rocket")
            notified.append(rec_key)
    state["notified_today"] = notified
    state["recommendations"] = top_picks
    state["last_updated"] = datetime.now().strftime("%d.%m.%Y %H:%M Uhr")
    save_state(state)

if __name__ == "__main__":
    run_daily_scan()
