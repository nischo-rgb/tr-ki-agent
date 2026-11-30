import os
import pytz
import streamlit as st
import yfinance as yf
from ta.volatility import AverageTrueRange
from ta.momentum import RSIIndicator
from datetime import datetime

for k, v in st.secrets.items():
    os.environ[k] = str(v)

from bot_engine import load_state, save_state, run_daily_scan, get_eur_rate
from universe import get_stock_details

DE_TZ = pytz.timezone("Europe/Berlin")

st.set_page_config(page_title="TR KI-Agent", page_icon="📈", layout="centered")

# Modernes App-Design (versteckt Browser/Streamlit-Leisten, stylische Karten & Buttons)
st.markdown("""
<style>
    @import url('https://googleapis.com');
    html, body, [class*="css"] { font-family: 'Inter', sans-serif; }
    #MainMenu, footer, header { visibility: hidden; }
    .block-container { padding-top: 1rem; padding-bottom: 3rem; max-width: 500px; }
    
    /* Stylische Karten */
    div[data-testid="stVerticalBlockBorderWrapper"] {
        background: linear-gradient(145deg, #161b26 0%, #11151e 100%);
        border: 1px solid #262f40 !important;
        border-radius: 16px !important;
        padding: 12px !important;
        box-shadow: 0 8px 20px rgba(0, 0, 0, 0.35);
    }
    
    /* Moderne Buttons */
    .stButton>button {
        width: 100%;
        border-radius: 12px;
        font-weight: 600;
        padding: 0.6rem 1rem;
        background: linear-gradient(90deg, #00c805 0%, #009e04 100%);
        color: white;
        border: none;
        transition: all 0.2s ease;
    }
    .stButton>button:hover { opacity: 0.9; transform: translateY(-1px); }
    
    /* Tabs wie eine echte App-Leiste */
    .stTabs [data-baseweb="tab-list"] {
        gap: 8px;
        background-color: #11151e;
        padding: 6px;
        border-radius: 14px;
    }
    .stTabs [data-baseweb="tab"] {
        border-radius: 10px;
        padding: 8px 12px;
        font-weight: 600;
    }
</style>
""", unsafe_allow_html=True)

state = load_state()

st.markdown("## ⚡ TR KI-Agent")
st.caption(f"Stand: {state['last_updated']} • {state.get('scanned_count', 0)} Aktien aktiv überwacht")

if state["market_safe"]:
    st.success("🟢 Markt-Ampel: GRÜN — Trend- & Dip-Chancen aktiv")
else:
    st.warning("🟡 Markt-Ampel: VORSICHT — Fokus auf günstige Dip-Käufe")

with st.expander("⚙️ Agenten-Steuerung & Lernstatus"):
    cfg = state["agent_config"]
    st.write(f"**KI-Status:** {cfg['learning_note']}")
    st.write(f"• Mindest-Score: **{cfg['min_score']}/100** | Verlust-Schutz: **Aktiv**")
    col_a, col_b = st.columns(2)
    with col_a:
        if st.button("🔄 Jetzt scannen"):
            with st.spinner("Analysiere Märkte..."):
                run_daily_scan()
                st.rerun()
    with col_b:
        if st.button("🔔 Test-Push"):
            from bot_storage import send_push_notification
            send_push_notification("⚡ TR KI-Agent", "Verbindung zur Android-App steht!", "high", "zap")
            st.toast("Push gesendet!")

tab1, tab2, tab3 = st.tabs(["🎯 Signale", "💼 Depot", "📜 Historie"])

with tab1:
    recs = state.get("recommendations", [])
    if not recs:
        st.info("Aktuell keine Top-Signale über dem Mindest-Score. Dein Kapital bleibt geschützt.")
    for r in recs:
        with st.container(border=True):
            col1, col2 = st.columns([2, 1])
            col1.markdown(f"### {r['name']}")
            col2.metric(r.get("setup_type", "Score"), f"{r['score']}/100")
            
            st.code(r["isin"], language=None)
            
            c1, c2, c3 = st.columns(3)
            c1.metric("Kurs", f"{r['price']:.2f} €")
            c2.metric("RSI", f"{r['rsi']}")
            c3.metric("Ziel (+12%)", f"{r.get('profit_target', round(r['price']*1.12, 2)):.2f} €")
            
            st.caption(f"💡 {r['reason']}")
            
            if st.button("✅ In Trade Republic gekauft", key=f"buy_{r['ticker']}"):
                state["portfolio"].append({
                    "ticker": r["ticker"],
                    "name": r["name"],
                    "isin": r["isin"],
                    "entry_price": r["price"],
                    "current_price": r["price"],
                    "highest_price": r["price"],
                    "take_profit_stop": r.get("profit_target", round(r["price"]*1.12, 2)),
                    "atr": r["atr"],
                    "rsi": r["rsi"],
                    "pnl_pct": 0.0,
                    "dip_alert": False,
                    "sell_alert": False,
                    "bought_at": datetime.now(DE_TZ).strftime("%d.%m.%Y")
                })
                state["recommendations"] = [x for x in recs if x["ticker"] != r["ticker"]]
                save_state(state)
                st.rerun()

with tab2:
    with st.expander("➕ Aktie aus Trade Republic hinzufügen"):
        manual_ticker = st.text_input("Börsen-Kürzel (z. B. C7A0.F, SAP.DE, AAPL)", placeholder="Ticker eingeben...").strip().upper()
        manual_entry = st.number_input("Kaufkurs in Euro (€)", min_value=0.01, value=40.0, step=0.5)
        
        if st.button("💾 Ins Depot speichern"):
            if manual_ticker:
                with st.spinner("Lade Euro-Kursdaten..."):
                    df = yf.download(manual_ticker, period="6mo", progress=False)
                    if not df.empty and len(df) >= 20:
                        fx = get_eur_rate(manual_ticker)
                        close = df["Close"].squeeze()
                        high = df["High"].squeeze()
                        low = df["Low"].squeeze()
                        curr_price_eur = round(float(close.iloc[-1]) * fx, 2)
                        atr_eur = round(float(AverageTrueRange(high, low, close, window=14).average_true_range().iloc[-1]) * fx, 2)
                        rsi = float(RSIIndicator(close, window=14).rsi().iloc[-1])
                        highest = max(curr_price_eur, manual_entry)
                        pnl_pct = round(((curr_price_eur - manual_entry) / manual_entry) * 100, 2)
                        name, isin = get_stock_details(manual_ticker)
                        
                        state["portfolio"].append({
                            "ticker": manual_ticker,
                            "name": name,
                            "isin": isin,
                            "entry_price": round(manual_entry, 2),
                            "current_price": curr_price_eur,
                            "highest_price": round(highest, 2),
                            "take_profit_stop": round(manual_entry * 1.10, 2),
                            "atr": atr_eur,
                            "rsi": round(rsi, 1),
                            "pnl_pct": pnl_pct,
                            "dip_alert": (pnl_pct <= -5.0) and (rsi < 38),
                            "sell_alert": False,
                            "bought_at": "Bestand"
                        })
                        sync_msg = save_state(state)
                        st.toast(sync_msg)
                        st.rerun()
                    else:
                        st.error("Aktie nicht gefunden. Bitte Kürzel prüfen.")

    portfolio = state.get("portfolio", [])
    if not portfolio:
        st.info("Dein Depot ist noch leer. Füge oben deine Aktien hinzu.")
    for idx, p in enumerate(portfolio):
        with st.container(border=True):
            if p.get("sell_alert"):
                st.success(f"💰 GEWINN-SICHERUNG: {p['name']} hat das Gewinn-Ziel erreicht!")
            elif p.get("dip_alert"):
                st.info(f"🛒 DIP-CHANCE: {p['name']} ist überverkauft (RSI: {p.get('rsi', '-')}). Günstig nachkaufen!")
            
            st.markdown(f"### {p['name']}")
            st.caption(f"Ticker: {p['ticker']} • RSI: {p.get('rsi', '-')}")
            c1, c2, c3 = st.columns(3)
            c1.metric("Ø Kauf", f"{p['entry_price']:.2f} €")
            c2.metric("Aktuell", f"{p['current_price']:.2f} €", f"{p['pnl_pct']}%")
            c3.metric("Ziel", f"{p.get('take_profit_stop', 0):.2f} €")
            
            with st.expander("🛒 Nachgekauft? Ø-Kurs anpassen"):
                new_avg = st.number_input("Neuer Ø-Kurs (€)", min_value=0.01, value=float(p["entry_price"]), key=f"avg_{p['ticker']}")
                if st.button("Speichern", key=f"save_avg_{p['ticker']}"):
                    state["portfolio"][idx]["entry_price"] = round(new_avg, 2)
                    state["portfolio"][idx]["pnl_pct"] = round(((p["current_price"] - new_avg) / new_avg) * 100, 2)
                    save_state(state)
                    st.rerun()

            if st.button("💰 Mit Gewinn verkaufen", key=f"sell_{p['ticker']}"):
                state["trade_history"].append({
                    "name": p["name"],
                    "entry": p["entry_price"],
                    "exit": p["current_price"],
                    "pnl_pct": p["pnl_pct"],
                    "closed_at": datetime.now(DE_TZ).strftime("%d.%m.%Y")
                })
                state["portfolio"] = [x for x in portfolio if x["ticker"] != p["ticker"]]
                save_state(state)
                st.rerun()

with tab3:
    hist = state.get("trade_history", [])
    if not hist:
        st.info("Noch keine abgeschlossenen Gewinn-Trades vorhanden.")
    for h in reversed(hist):
        st.markdown(f"🟢 **{h['name']}**: `+{h['pnl_pct']}%` *(am {h['closed_at']})*")
