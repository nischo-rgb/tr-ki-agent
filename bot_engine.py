from datetime import datetime
import pytz
import yfinance as yf
from ta.trend import SMAIndicator
from ta.momentum import RSIIndicator, ROCIndicator
from ta.volatility import AverageTrueRange
from universe import get_trade_republic_universe, get_stock_details
from bot_storage import load_state, save_state, send_push_notification

DE_TZ = pytz.timezone("Europe/Berlin")

def get_de_now():
    return datetime.now(DE_TZ)

def get_eur_rate(ticker):
    """Ermittelt den aktuellen Umrechnungsfaktor in Euro (€)."""
    if ticker.endswith((".DE", ".F", ".MU", ".DU", ".BE", ".HM", ".HA", ".PA", ".AS", ".MI", ".MC")):
        return 1.0
    fx_ticker = "HKDEUR=X" if ticker.endswith(".HK") else ("CHFEUR=X" if ticker.endswith(".SW") else "EURUSD=X")
    try:
        fx = yf.download(fx_ticker, period="5d", progress=False)
        if not fx.empty:
            rate = float(fx["Close"].squeeze().iloc[-1])
            return (1.0 / rate) if fx_ticker == "EURUSD=X" else rate
    except Exception:
        pass
    return 0.92 if fx_ticker == "EURUSD=X" else 1.0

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

def analyze_single_df(ticker, df, config, usd_to_eur):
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
            fx = 1.0 if ticker.endswith(".DE") else usd_to_eur
            price_eur = round(curr_price * fx, 2)
            return {
                "ticker": ticker,
                "price": price_eur,
                "score": min(99, total_score),
                "setup_type": setup_type,
                "is_dip": is_dip_buy,
                "profit_target": round(price_eur * 1.12, 2),
                "atr": round(atr * fx, 2),
                "rsi": round(rsi, 1),
                "mom_3m": round(roc3m, 1)
            }
    except Exception:
        return None
    return None

def run_daily_scan():
    state = load_state()
    now_de = get_de_now()
    today_str = now_de.strftime("%Y-%m-%d")
    notified = [x for x in state.get("notified_today", []) if x.startswith(today_str)]
    config = self_optimize_agent(state)
    market_safe = check_market_regime()
    state["market_safe"] = market_safe
    usd_to_eur = get_eur_rate("AAPL")

    updated_portfolio = []
    for pos in state["portfolio"]:
        df = yf.download(pos["ticker"], period="6mo", progress=False)
        if not df.empty and len(df) >= 20:
            fx = get_eur_rate(pos["ticker"])
            close = df["Close"].squeeze()
            curr_price_eur = round(float(close.iloc[-1]) * fx, 2)
            rsi = float(RSIIndicator(close, window=14).rsi().iloc[-1])
            pos["current_price"] = curr_price_eur
            pos["rsi"] = round(rsi, 1)
            if curr_price_eur > pos.get("highest_price", pos["entry_price"]):
                pos["highest_price"] = curr_price_eur
            pnl_pct = round(((curr_price_eur - pos["entry_price"]) / pos["entry_price"]) * 100, 2)
            pos["pnl_pct"] = pnl_pct
            is_dip = (pnl_pct <= -5.0) and (rsi < 38)
            pos["dip_alert"] = is_dip
            dip_key = f"{today_str}_DIP_{pos['ticker']}"
            if is_dip and dip_key not in notified:
                send_push_notification(f"🛒 Dip-Chance: {pos['name']}", f"Aktuell {pnl_pct}% ({curr_price_eur} €), RSI {round(rsi, 1)}.", "high", "shopping_cart")
                notified.append(dip_key)
            min_profit_price = pos["entry_price"] * 1.05
            atr_eur = pos.get("atr", curr_price_eur * 0.03)
            trailing_tp = round(pos["highest_price"] - (atr_eur * 2.0), 2)
            if pnl_pct >= 8.0 and trailing_tp > min_profit_price:
                pos["take_profit_stop"] = trailing_tp
                is_sell = curr_price_eur <= trailing_tp
                pos["sell_alert"] = is_sell
                sell_key = f"{today_str}_SELL_{pos['ticker']}"
                if is_sell and sell_key not in notified:
                    send_push_notification(f"💰 Gewinn sichern: {pos['name']} (+{pnl_pct}%)", f"Ziel {trailing_tp} € erreicht.", "high", "moneybag")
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
                res = analyze_single_df(ticker, df_t, config, usd_to_eur)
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
            send_push_notification(f"{pick['setup_type']}: {name} ({pick['score']}/100)", f"Kurs: {pick['price']} € | ISIN: {isin}", "default", "rocket")
            notified.append(rec_key)

    state["notified_today"] = notified
    state["recommendations"] = top_picks
    state["last_updated"] = now_de.strftime("%d.%m.%Y %H:%M Uhr")
    save_state(state)

if __name__ == "__main__":
    run_daily_scan()
