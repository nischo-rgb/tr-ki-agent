import pandas as pd
import yfinance as yf
import urllib.request

def get_trade_republic_universe():
    """Lädt dynamisch ca. 700 liquide US- und deutsche Top-Aktien (alle bei TR handelbar)."""
    tickers = set()
    headers = {"User-Agent": "Mozilla/5.0"}

    # 1. S&P 500 (500 größte US-Aktien)
    try:
        req = urllib.request.Request("https://wikipedia.org", headers=headers)
        tables = pd.read_html(urllib.request.urlopen(req).read())
        for t in tables[0]["Symbol"].tolist():
            tickers.add(str(t).replace(".", "-"))
    except Exception:
        pass

    # 2. NASDAQ 100 (100 wachstumsstarke US-Tech- & Wachstumswerte)
    try:
        req = urllib.request.Request("https://wikipedia.org", headers=headers)
        tables = pd.read_html(urllib.request.urlopen(req).read())
        for tbl in tables:
            if "Ticker" in tbl.columns:
                for t in tbl["Ticker"].tolist():
                    tickers.add(str(t).replace(".", "-"))
            elif "Symbol" in tbl.columns:
                for t in tbl["Symbol"].tolist():
                    tickers.add(str(t).replace(".", "-"))
    except Exception:
        pass

    # 3. DAX 40 & MDAX (90 größte deutsche Aktien)
    for wiki_url in [
        "https://wikipedia.org",
        "https://wikipedia.org"
    ]:
        try:
            req = urllib.request.Request(wiki_url, headers=headers)
            tables = pd.read_html(urllib.request.urlopen(req).read())
            for tbl in tables:
                if "Ticker" in tbl.columns:
                    for t in tbl["Ticker"].tolist():
                        t_clean = str(t).strip()
                        if not t_clean.endswith(".DE"):
                            t_clean += ".DE"
                        tickers.add(t_clean)
        except Exception:
            pass

    # Fallback, falls Wikipedia kurz nicht erreichbar ist
    if len(tickers) < 50:
        tickers.update([
            "SAP.DE", "SIE.DE", "ALV.DE", "DTE.DE", "AIR.DE", "MUV2.DE", "IFX.DE",
            "MBG.DE", "DHL.DE", "RHM.DE", "ADS.DE", "DB1.DE", "AAPL", "MSFT",
            "NVDA", "AMZN", "GOOGL", "META", "TSLA", "BRK-B", "LLY", "AVGO", "V", "MA"
        ])

    return sorted(list(tickers))

def get_stock_details(ticker):
    """Holt Namen und ISIN für die Top-Kandidaten zum Kopieren in Trade Republic."""
    try:
        info = yf.Ticker(ticker).info
        name = info.get("shortName") or info.get("longName") or ticker
        isin = info.get("isin") or ticker
        return name, isin
    except Exception:
        return ticker, ticker
