import json
import os
import base64
import requests

NTFY_TOPIC = "tr-depot-nischo-2026"
DATA_FILE = "bot_state.json"

def get_default_state():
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

def get_creds():
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPO", "nischo-rgb/tr-ki-agent").strip()
    if not token:
        try:
            import streamlit as st
            token = str(st.secrets.get("GITHUB_TOKEN", "")).strip()
            repo = str(st.secrets.get("GITHUB_REPO", "nischo-rgb/tr-ki-agent")).strip()
        except Exception:
            pass
    return token, repo

def get_github_api_url(repo):
    return "".join(["https://", "api.", "github.", "com", "/repos/", repo, "/contents/", DATA_FILE])

def send_push_notification(title, message, priority="default", tags="chart_with_upwards_trend"):
    if not NTFY_TOPIC:
        return
    try:
        push_url = "".join(["https://", "ntfy.", "sh/", NTFY_TOPIC])
        requests.post(
            push_url,
            data=message.encode("utf-8"),
            headers={"Title": title.encode("utf-8"), "Priority": priority, "Tags": tags},
            timeout=10
        )
    except Exception:
        pass

def load_state():
    token, repo = get_creds()
    if token:
        try:
            url = get_github_api_url(repo)
            headers = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"}
            res = requests.get(url, headers=headers, timeout=10)
            if res.status_code == 200:
                content_b64 = res.json().get("content", "")
                decoded = base64.b64decode(content_b64).decode("utf-8").strip()
                if decoded:
                    data = json.loads(decoded)
                    with open(DATA_FILE, "w", encoding="utf-8") as f:
                        f.write(decoded)
                    return data
        except Exception:
            pass

    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                raw = f.read().strip()
                if raw:
                    return json.loads(raw)
        except Exception:
            pass

    return get_default_state()

def save_state(state):
    content_str = json.dumps(state, indent=2, ensure_ascii=False)
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        f.write(content_str)

    token, repo = get_creds()
    if not token:
        return "⚠️ Kein GitHub-Token gefunden (nur lokal gespeichert)"

    try:
        url = get_github_api_url(repo)
        headers = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"}
        res = requests.get(url, headers=headers, timeout=10)
        sha = res.json().get("sha") if res.status_code == 200 else None
        payload = {
            "message": "Sync portfolio & state",
            "content": base64.b64encode(content_str.encode("utf-8")).decode("utf-8")
        }
        if sha:
            payload["sha"] = sha
        put_res = requests.put(url, headers=headers, json=payload, timeout=10)
        if put_res.status_code in (200, 201):
            return "✅ Dauerhaft auf GitHub gespeichert!"
        return f"❌ GitHub-Fehler {put_res.status_code}: {put_res.json().get('message', '')}"
    except Exception as e:
        return f"❌ Verbindungsfehler: {e}"
