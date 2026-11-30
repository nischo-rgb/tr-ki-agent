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

st.markdown("""
<style>
    .block-container { padding-top: 1.5rem; padding-bottom: 2rem; }
    .stButton>button { width: 100%; border-radius: 10px; font-weight: bold; }
</style>
""", unsafe_allow_html=True)

state = load_state()

st.title("🤖 Trade Republic KI-Agent")
st.caption(f"Letzter Scan: {state['last_updated']} | Gescannte Aktien: {state.get('scanned_count', 0)}")

if state["market_safe"]:
    st.success("🟢 Markt-Ampel: GRÜN (Trend- & Dip-Käufe aktiv)")
else:
    st.warning("🟡 Markt-Ampel: VORSICHT (Fokus ausschließlich auf günstige Dip-Käufe)")

with st.expander("🧠 Selbstlern-Status & Strategie-Regeln"):
    cfg = state["agent_config"]
    st.write(f"**Status:** {cfg['learning_note']}")
    st.write("• **Verlust-Schutz:** Keine Verkaufssignale im Minus (Halten & Dip-Nachkauf).")
    st.write(f"• **Mindest-Score für Neukauf:** {cfg['min_score']}/100")
    if st.button("🔄 Markt jetzt manuell scannen"):
        with st.spinner("Scanne ca. 700 Aktien nach Trends & Dip-Chancen (in €)..."):
            run_daily_scan()
            st.rerun()

tab1, tab2, tab3 = st.tabs(["🎯 Empfehlungen", "💼 Mein TR-Depot", "📜 Historie"])

with tab1:
    st.subheader("Kauf- & Dip-Empfehlungen")
    recs = state.get("recommendations", [])
    if not recs:
        st.info("Aktuell keine extrem starke Kauf- oder Dip-Chance gefunden.")
    for i, r in enumerate(recs):
        with st.container(border=True):
            col1, col2 = st.columns(2)
            col1.markdown(f"### {r['name']}")
            col2.metric(r.get("setup_type", "Score"), f"{r['score']}/100")
            
            st.code(r["isin"], language=None)
            
            c1, c2, c3 = st.columns(3)
            c1.metric("Kurs", f"{r['price']:.2f} €")
            c2.metric("RSI (14)", f"{r['rsi']}")
            c3.metric("Erstes Ziel", f"{r.get('profit_target', round(r['price']*1.1, 2)):.2f} €")
            
            st.write(f"💡 *{r['reason']}*")
            
            if st.button("✅ In Trade Republic gekauft", key=f"buy_{r['ticker']}"):
                state["portfolio"].append({
                    "ticker": r["ticker"],
                    "name": r["name"],
                    "isin": r["isin"],
                    "entry_price": r["price"],
                    "current_price": r["price"],
                    "highest_price": r["price"],
                    "take_profit_stop": r.get("profit_target", round(r["price"]*1.1, 2)),
                    "atr": r["atr"],
                    "rsi": r["rsi"],
                    "pnl_pct": 0.0,
                    "dip_alert": False,
                    "sell_alert": False,
                    "bought_at": datetime.now(DE_TZ).strftime("%d.%m.%Y")
                })
                state["recommendations"] = [x for x in recs if x["ticker"] != r["ticker"]]
                sync_msg = save_state(state)
                st.info(sync_msg)

with tab2:
    st.subheader("Mein Depot (Halten & Dip-Nachkäufe)")
    
    with st.expander("➕ Bestehende TR-Aktie manuell hinzufügen"):
        st.caption("Gib einfach deinen Trade-Republic-Kaufkurs in Euro (€) ein. Deutsche Aktien mit .DE oder .F (z. B. SAP.DE, C7A0.F), US-Aktien normal (z. B. AAPL, NVDA).")
        manual_ticker = st.text_input("Börsen-Kürzel (Ticker)", placeholder="z. B. C7A0.F oder AAPL").strip().upper()
        manual_entry = st.number_input("Dein Kaufkurs in Euro (€)", min_value=0.01, value=38.0, step=0.5)
        
        if st.button("💾 Aktie ins Depot übernehmen"):
            if manual_ticker:
                with st.spinner(f"Lade Live-Daten in Euro für {manual_ticker}..."):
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
                        st.success(f"{name} wurde hinzugefügt!")
                        st.info(sync_msg)
                    else:
                        st.error("Aktie nicht gefunden. Bitte Börsen-Kürzel prüfen.")

    portfolio = state.get("portfolio", [])
    if not portfolio:
        st.write("Aktuell keine offenen Positionen hinterlegt.")
    for idx, p in enumerate(portfolio):
        with st.container(border=True):
            if p.get("sell_alert"):
                st.success(f"💰 GEWINN-SICHERUNG: {p['name']} liegt im Plus und hat den Trailing-Take-Profit erreicht!")
            elif p.get("dip_alert"):
                st.info(f"🛒 DIP-NACHKAUF-CHANCE: {p['name']} ist überverkauft (RSI: {p.get('rsi', '-')}). Guter Zeitpunkt, um den Einstiegskurs zu senken!")
            
            st.markdown(f"### {p['name']} ({p['ticker']})")
            c1, c2, c3 = st.columns(3)
            c1.metric("Ø Einstieg", f"{p['entry_price']:.2f} €")
            c2.metric("Aktuell", f"{p['current_price']:.2f} €", f"{p['pnl_pct']}%")
            c3.metric("Gewinn-Ziel", f"{p.get('take_profit_stop', 0):.2f} €")
            
            with st.expander("🛒 Nachgekauft? Neuen Ø-Kurs anpassen"):
                new_avg = st.number_input("Neuer Durchschnittskurs in € laut Trade Republic", min_value=0.01, value=float(p["entry_price"]), key=f"avg_{p['ticker']}")
                if st.button("Neuen Ø-Kurs speichern", key=f"save_avg_{p['ticker']}"):
                    state["portfolio"][idx]["entry_price"] = round(new_avg, 2)
                    state["portfolio"][idx]["pnl_pct"] = round(((p["current_price"] - new_avg) / new_avg) * 100, 2)
                    sync_msg = save_state(state)
                    st.info(sync_msg)

            if st.button("💰 Mit Gewinn verkauft (Abschließen)", key=f"sell_{p['ticker']}"):
                state["trade_history"].append({
                    "name": p["name"],
                    "entry": p["entry_price"],
                    "exit": p["current_price"],
                    "pnl_pct": p["pnl_pct"],
                    "closed_at": datetime.now(DE_TZ).strftime("%d.%m.%Y")
                })
                state["portfolio"] = [x for x in portfolio if x["ticker"] != p["ticker"]]
                sync_msg = save_state(state)
                st.info(sync_msg)

with tab3:
    st.subheader("Abgeschlossene Gewinn-Trades")
    hist = state.get("trade_history", [])
    if not hist:
        st.write("Noch keine abgeschlossenen Trades vorhanden.")
    for h in reversed(hist):
        st.write(f"🟢 **{h['name']}**: +{h['pnl_pct']}% (geschlossen am {h['closed_at']})")
