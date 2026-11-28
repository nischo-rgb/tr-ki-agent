import streamlit as st
import yfinance as yf
from ta.volatility import AverageTrueRange
from datetime import datetime
from bot_engine import load_state, save_state, run_daily_scan
from universe import get_stock_details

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
    st.success("🟢 Markt-Ampel: GRÜN (Aufwärtstrend aktiv – Käufe freigegeben)")
else:
    st.error("🔴 Markt-Ampel: ROT (Abwärtstrend – Kapitalschutz aktiv, keine Neukäufe)")

with st.expander("🧠 Selbstlern-Status & Risikoparameter"):
    cfg = state["agent_config"]
    st.write(f"**Status:** {cfg['learning_note']}")
    st.write(f"• Mindest-Score für Kauf: **{cfg['min_score']}/100**")
    st.write(f"• Max. Volatilität (ATR): **{cfg['max_volatility_pct']}%**")
    st.write(f"• Stop-Loss Faktor: **{cfg['atr_stop_multiplier']}x ATR**")
    if st.button("🔄 Markt jetzt manuell scannen"):
        with st.spinner("Scanne ca. 700 DAX-, MDAX- & US-Aktien..."):
            run_daily_scan()
            st.rerun()

tab1, tab2, tab3 = st.tabs(["🎯 Empfehlungen", "💼 Mein TR-Depot", "📜 Historie"])

with tab1:
    st.subheader("Top-Kaufkandidaten heute")
    recs = state.get("recommendations", [])
    if not recs:
        st.info("Heute keine Aktie mit ausreichend hohem Sicherheits-Score gefunden. Kapital bleibt geschützt.")
    for i, r in enumerate(recs):
        with st.container(border=True):
            col1, col2 = st.columns(2)
            col1.markdown(f"### {r['name']}")
            col2.metric("Score", f"{r['score']}/100")
            
            st.code(r["isin"], language=None)
            
            c1, c2, c3 = st.columns(3)
            c1.metric("Kurs", f"{r['price']} €/$")
            c2.metric("Stop-Loss", f"{r['stop_loss']}")
            c3.metric("Max. Risiko", f"-{r['risk_pct']}%")
            
            st.write(f"💡 *{r['reason']}*")
            
            if st.button("✅ In Trade Republic gekauft", key=f"buy_{r['ticker']}"):
                state["portfolio"].append({
                    "ticker": r["ticker"],
                    "name": r["name"],
                    "isin": r["isin"],
                    "entry_price": r["price"],
                    "current_price": r["price"],
                    "highest_price": r["price"],
                    "stop_loss": r["stop_loss"],
                    "atr": r["atr"],
                    "pnl_pct": 0.0,
                    "sell_alert": False,
                    "bought_at": datetime.now().strftime("%d.%m.%Y")
                })
                state["recommendations"] = [x for x in recs if x["ticker"] != r["ticker"]]
                save_state(state)
                st.rerun()

with tab2:
    st.subheader("Aktive Positionen & Trailing-Stops")
    
    # Formular zum Nachtragen bereits gekaufter Aktien
    with st.expander("➕ Bestehende TR-Aktie manuell hinzufügen"):
        st.caption("Hinweis: Deutsche Aktien mit .DE eingeben (z. B. SAP.DE, RHM.DE, ALV.DE), US-Aktien normal (z. B. AAPL, NVDA, MSFT).")
        manual_ticker = st.text_input("Börsen-Kürzel (Ticker)", placeholder="z. B. SAP.DE oder AAPL").strip().upper()
        manual_entry = st.number_input("Dein Kaufkurs (in € bzw. $ je nach Heimatbörse)", min_value=0.01, value=100.0, step=0.5)
        
        if st.button("💾 Aktie ins Depot übernehmen"):
            if manual_ticker:
                with st.spinner(f"Lade Live-Daten für {manual_ticker}..."):
                    df = yf.download(manual_ticker, period="3mo", progress=False)
                    if not df.empty and len(df) >= 15:
                        close = df["Close"].squeeze()
                        high = df["High"].squeeze()
                        low = df["Low"].squeeze()
                        curr_price = float(close.iloc[-1])
                        atr = float(AverageTrueRange(high, low, close, window=14).average_true_range().iloc[-1])
                        highest = max(curr_price, manual_entry)
                        stop_loss = round(highest - (atr * state["agent_config"]["atr_stop_multiplier"]), 2)
                        pnl_pct = round(((curr_price - manual_entry) / manual_entry) * 100, 2)
                        name, isin = get_stock_details(manual_ticker)
                        
                        state["portfolio"].append({
                            "ticker": manual_ticker,
                            "name": name,
                            "isin": isin,
                            "entry_price": round(manual_entry, 2),
                            "current_price": round(curr_price, 2),
                            "highest_price": round(highest, 2),
                            "stop_loss": stop_loss,
                            "atr": round(atr, 2),
                            "pnl_pct": pnl_pct,
                            "sell_alert": curr_price <= stop_loss,
                            "bought_at": "Bestand"
                        })
                        save_state(state)
                        st.success(f"{name} wurde hinzugefügt!")
                        st.rerun()
                    else:
                        st.error("Aktie nicht gefunden. Bitte Kürzel prüfen (bei deutschen Aktien '.DE' anhängen, z. B. SIE.DE).")

    portfolio = state.get("portfolio", [])
    if not portfolio:
        st.write("Aktuell keine offenen Positionen hinterlegt.")
    for p in portfolio:
        with st.container(border=True):
            if p.get("sell_alert"):
                st.error(f"🚨 STOP-LOSS AUSGELÖST! Bitte {p['name']} in Trade Republic verkaufen!")
            
            st.markdown(f"### {p['name']} ({p['ticker']})")
            c1, c2, c3 = st.columns(3)
            c1.metric("Einstieg", f"{p['entry_price']}")
            c2.metric("Aktuell", f"{p['current_price']}", f"{p['pnl_pct']}%")
            c3.metric("Trailing-Stop", f"{p['stop_loss']}")
            
            if st.button("💸 Position verkauft (Abschließen)", key=f"sell_{p['ticker']}"):
                state["trade_history"].append({
                    "name": p["name"],
                    "entry": p["entry_price"],
                    "exit": p["current_price"],
                    "pnl_pct": p["pnl_pct"],
                    "closed_at": datetime.now().strftime("%d.%m.%Y")
                })
                state["portfolio"] = [x for x in portfolio if x["ticker"] != p["ticker"]]
                save_state(state)
                st.rerun()

with tab3:
    st.subheader("Lern-Historie des Agenten")
    hist = state.get("trade_history", [])
    if not hist:
        st.write("Noch keine abgeschlossenen Trades vorhanden.")
    for h in reversed(hist):
        color = "🟢" if h["pnl_pct"] > 0 else "🔴"
        st.write(f"{color} **{h['name']}**: {h['pnl_pct']}% (geschlossen am {h['closed_at']})")
