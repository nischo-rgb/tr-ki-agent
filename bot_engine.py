import json
import os
from datetime import datetime
import yfinance as yf
import pandas as pd
import numpy as np
from ta.trend import SMAIndicator
from ta.momentum import RSIIndicator, ROCIndicator
from ta.volatility import AverageTrueRange
from universe import get_trade_republic_universe, get_stock_details

DATA_FILE = "bot_state.json"

def load_state():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "last_updated": "Noch nie",
        "market_safe": True,
        "scanned_count": 0,
        "agent_config": {
            "min_score": 78,
            "atr_stop_multiplier": 2.0,
            "max_volatility_pct": 4.2,
            "learning_note": "Initiale konservative Startparameter für großes Universum aktiv."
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
    wins = sum(1 for t in recent if t["pnl_pct"] > 0)
    win_rate = wins / len(recent)

    if win_rate < 0.55:
        config["min_score"] = min(92, config["min_score"] + 4)
        config["max_volatility_pct"] = max(2.5, round(config["max_volatility_pct"] - 0.3, 1))
        config["learning_note"] = f"Trefferquote bei {int(win_rate*100)}%. Agent hat Filter verschärft (Min-Score: {config['min_score']})."
    elif win_rate > 0.75 and config["min_score"] > 75:
        config["min_score"] = max(72, config["min_score"] - 2)
        config["learning_note"] = f"Starke Trefferquote ({int(win_rate*100)}%). Parameter optimal kalibriert."
    else:
        config["learning_note"] = f"Trefferquote stabil bei {int(win_rate*100)}%. Keine Anpassung nötig."

    return config

def check_market_regime():
    spy = yf.download("^GSPC", period="1y", progress=False)
    if spy.empty:
        return True
    close = spy["Close"].squeeze()
    sma200 = close.rolling(200).mean().iloc[-1]
    current = close.iloc[-1]
    return bool(current > sma200)

def generate_ai_reasoning(stock_data):
    api_key = os.environ.get("GEMINI_API_KEY", "")
    if api_key:
        try:
            from google import genai
            client = genai.Client(api_key=api_key)
            prompt = (
                f"Du bist ein risikoaverser Aktien-Analyst. Erkläre in maximal 2 kurzen deutschen Sätzen, "
                f"warum {stock_data['name']} (Score: {stock_data['score']}/100, RSI: {stock_data['rsi']}, "
                f"3M-Momentum: {stock_data['mom_3m']}%) heute ein solider Kaufkandidat mit engem Stop-Loss ist."
            )
            response = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
            return response.text.strip()
        except Exception:
            pass

    return (
        f"Starker Aufwärtstrend über SMA50 & SMA200 bei gesundem RSI ({stock_data['rsi']}). "
        f"Überdurchschnittliches 3M-Momentum (+{stock_data['mom_3m']}%) bei kontrollierter Volatilität."
    )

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
        if curr_price < 5.0:  # Keine Pennystocks (hohes Verlustrisiko / Spread)
            return None

        sma50 = float(SMAIndicator(close, window=50).sma_indicator().iloc[-1])
        sma200 = float(SMAIndicator(close, window=200).sma_indicator().iloc[-1])
        if not (curr_price > sma50 > sma200):
            return None

        atr = float(AverageTrueRange(high, low, close, window=14).average_true_range().iloc[-1])
        atr_pct = (atr / curr_price) * 100
        if atr_pct > config["max_volatility_pct"]:
            return None

        rsi = float(RSIIndicator(close, window=14).rsi().iloc[-1])
        if rsi > 72 or rsi < 48:
            return None

        roc3m = float(ROCIndicator(close, window=63).roc().iloc[-1])
        vol_avg = float(vol.rolling(20).mean().iloc[-1])
        if vol_avg < 100000:  # Mindestliquidität für geringe Spreads bei Trade Republic
            return None
        vol_ratio = float(vol.iloc[-1] / vol_avg)

        trend_score = 30
        mom_score = min(25, max(0, roc3m * 1.1))
        rsi_score = 15 if 53 <= rsi <= 66 else 8
        vol_score = min(15, vol_ratio * 10)
        vola_score = max(0, 15 - (atr_pct * 2.5))

        total_score = int(round(trend_score + mom_score + rsi_score + vol_score + vola_score))

        if total_score >= config["min_score"]:
            stop_loss = round(curr_price - (atr * config["atr_stop_multiplier"]), 2)
            return {
                "ticker": ticker,
                "price": round(curr_price, 2),
                "score": total_score,
                "stop_loss": stop_loss,
                "atr": round(atr, 2),
                "rsi": round(rsi, 1),
                "mom_3m": round(roc3m, 1),
                "risk_pct": round(((curr_price - stop_loss) / curr_price) * 100, 1)
            }
    except Exception:
        return None
    return None

def run_daily_scan():
    state = load_state()
    config = self_optimize_agent(state)
    market_safe = check_market_regime()
    state["market_safe"] = market_safe

    # 1. Bestehendes Portfolio & Trailing-Stops aktualisieren
    updated_portfolio = []
    for pos in state["portfolio"]:
        df = yf.download(pos["ticker"], period="5d", progress=False)
        if not df.empty:
            curr_price = float(df["Close"].squeeze().iloc[-1])
            pos["current_price"] = round(curr_price, 2)
            if curr_price > pos["highest_price"]:
                pos["highest_price"] = round(curr_price, 2)
                new_stop = round(curr_price - (pos["atr"] * config["atr_stop_multiplier"]), 2)
                if new_stop > pos["stop_loss"]:
                    pos["stop_loss"] = new_stop
            pos["pnl_pct"] = round(((curr_price - pos["entry_price"]) / pos["entry_price"]) * 100, 2)
            pos["sell_alert"] = curr_price <= pos["stop_loss"]
        updated_portfolio.append(pos)
    state["portfolio"] = updated_portfolio

    # 2. Gesamtes Aktienuniversum im Batch-Modus scannen
    candidates = []
    held_tickers = {p["ticker"] for p in state["portfolio"]}
    all_tickers = get_trade_republic_universe()
    state["scanned_count"] = len(all_tickers)

    if market_safe:
        batch_size = 60
        for i in range(0, len(all_tickers), batch_size):
            batch = [t for t in all_tickers[i:i + batch_size] if t not in held_tickers]
            if not batch:
                continue
            try:
                data = yf.download(batch, period="1y", group_by="ticker", progress=False, threads=True)
                for ticker in batch:
                    if len(batch) == 1:
                        df_t = data
                    else:
                        if ticker not in data.columns.get_level_values(0):
                            continue
                        df_t = data[ticker]
                    res = analyze_single_df(ticker, df_t, config)
                    if res:
                        candidates.append(res)
            except Exception:
                continue

    candidates.sort(key=lambda x: x["score"], reverse=True)
    top_picks = candidates[:5]

    for pick in top_picks:
        name, isin = get_stock_details(pick["ticker"])
        pick["name"] = name
        pick["isin"] = isin
        pick["reason"] = generate_ai_reasoning(pick)

    state["recommendations"] = top_picks
    state["last_updated"] = datetime.now().strftime("%d.%m.%Y %H:%M Uhr")
    save_state(state)

if __name__ == "__main__":
    run_daily_scan()
