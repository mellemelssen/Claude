"""
Whoop Accountability Bot
=========================

Wat dit script doet, elke keer dat het draait (via GitHub Actions cron):

1. Vernieuwt de Whoop access token met de opgeslagen refresh token.
2. Haalt de meest recente cycle + recovery op bij Whoop (strain, HRV, recovery score).
3. Haalt het meest recente stappenaantal van vandaag op uit Supabase
   (die tabel wordt gevuld door een iPhone Shortcuts-automation, zie README).
4. Berekent of je op schema ligt voor je dagdoel, gegeven het tijdstip.
5. Als je achterloopt EN er is dit uur nog geen bericht gestuurd: stuurt een
   Telegram-bericht met concrete actie, gebaseerd op je recovery.
6. Logt de run in Supabase zodat je een geschiedenis/streak opbouwt en het
   script niet elke run opnieuw spamt.

Alle placeholders staan in .env.example. Vul die aan en zet dezelfde waarden
als secrets in de GitHub repo (Settings > Secrets and variables > Actions).
"""

import os
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import requests

# ---------------------------------------------------------------------------
# Configuratie uit environment variables (worden in GitHub Actions gevuld
# vanuit repo secrets, zie .github/workflows/accountability.yml)
# ---------------------------------------------------------------------------

WHOOP_CLIENT_ID = os.environ["WHOOP_CLIENT_ID"]
WHOOP_CLIENT_SECRET = os.environ["WHOOP_CLIENT_SECRET"]
WHOOP_REFRESH_TOKEN = os.environ["WHOOP_REFRESH_TOKEN"]

TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

SUPABASE_URL = os.environ["SUPABASE_URL"]           # bv https://xxxx.supabase.co
SUPABASE_SERVICE_KEY = os.environ["SUPABASE_SERVICE_KEY"]

STEP_GOAL = int(os.environ.get("STEP_GOAL", "10000"))
DAG_START_UUR = int(os.environ.get("DAG_START_UUR", "7"))   # vanaf welk uur we meetellen
DAG_EIND_UUR = int(os.environ.get("DAG_EIND_UUR", "22"))    # na dit uur geen nudges meer
TIMEZONE = ZoneInfo(os.environ.get("TIMEZONE", "Europe/Amsterdam"))

WHOOP_TOKEN_URL = "https://api.prod.whoop.com/oauth/oauth2/token"
WHOOP_API_BASE = "https://api.prod.whoop.com/developer/v1"

TELEGRAM_API_BASE = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"

SUPABASE_HEADERS = {
    "apikey": SUPABASE_SERVICE_KEY,
    "Authorization": f"Bearer {SUPABASE_SERVICE_KEY}",
    "Content-Type": "application/json",
}


# ---------------------------------------------------------------------------
# Whoop
# ---------------------------------------------------------------------------

def whoop_get_access_token() -> str:
    """Wissel de refresh token in voor een nieuwe access token.

    Let op: Whoop kan bij elke refresh een NIEUWE refresh token teruggeven.
    Dit script print die naar de logs zodat je 'm kan bijwerken als de oude
    verloopt. Voor nu blijft de refresh token die je in .env/secrets zet
    geldig totdat Whoop 'm intrekt.
    """
    resp = requests.post(
        WHOOP_TOKEN_URL,
        data={
            "grant_type": "refresh_token",
            "refresh_token": WHOOP_REFRESH_TOKEN,
            "client_id": WHOOP_CLIENT_ID,
            "client_secret": WHOOP_CLIENT_SECRET,
            "scope": "offline read:cycles read:recovery read:workout",
        },
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    nieuwe_refresh_token = data.get("refresh_token")
    if nieuwe_refresh_token and nieuwe_refresh_token != WHOOP_REFRESH_TOKEN:
        print(
            "LET OP: Whoop gaf een nieuwe refresh_token terug. "
            "Update de GitHub secret WHOOP_REFRESH_TOKEN met deze waarde:"
        )
        print(nieuwe_refresh_token)
    return data["access_token"]


def whoop_get_latest_recovery(access_token: str) -> dict | None:
    """Haal de meest recente cycle op en de bijbehorende recovery, indien aanwezig."""
    headers = {"Authorization": f"Bearer {access_token}"}

    cycle_resp = requests.get(
        f"{WHOOP_API_BASE}/cycle",
        headers=headers,
        params={"limit": 1},
        timeout=30,
    )
    cycle_resp.raise_for_status()
    cycles = cycle_resp.json().get("records", [])
    if not cycles:
        return None

    cycle = cycles[0]
    cycle_id = cycle["id"]

    recovery_resp = requests.get(
        f"{WHOOP_API_BASE}/cycle/{cycle_id}/recovery",
        headers=headers,
        timeout=30,
    )
    if recovery_resp.status_code == 404:
        recovery = None
    else:
        recovery_resp.raise_for_status()
        recovery = recovery_resp.json()

    return {
        "cycle": cycle,
        "recovery": recovery,
    }


# ---------------------------------------------------------------------------
# Supabase: stappen lezen, runs loggen, dedupliceren
# ---------------------------------------------------------------------------

def supabase_get_todays_steps() -> int:
    """Laatste bekende stappenteller van vandaag, gevuld door de iPhone Shortcut.

    Verwacht een tabel `steps_log` met kolommen: id, created_at, step_count.
    We pakken simpelweg de laatst binnengekomen rij van vandaag (lokale dag,
    niet UTC-dag, anders telt na middernacht UTC alvast als "morgen").
    """
    start_lokale_dag = (
        datetime.now(TIMEZONE)
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .astimezone(timezone.utc)
        .isoformat()
    )
    resp = requests.get(
        f"{SUPABASE_URL}/rest/v1/steps_log",
        headers=SUPABASE_HEADERS,
        params={
            "select": "step_count,created_at",
            "created_at": f"gte.{start_lokale_dag}",
            "order": "created_at.desc",
            "limit": 1,
        },
        timeout=30,
    )
    resp.raise_for_status()
    rows = resp.json()
    if not rows:
        return 0
    return int(rows[0]["step_count"])


def supabase_already_nudged_this_hour() -> bool:
    """Voorkomt spam: check of er dit kalenderuur al een nudge is gelogd."""
    nu = datetime.now(timezone.utc)
    uur_start = nu.replace(minute=0, second=0, microsecond=0).isoformat()
    resp = requests.get(
        f"{SUPABASE_URL}/rest/v1/accountability_log",
        headers=SUPABASE_HEADERS,
        params={
            "select": "id",
            "created_at": f"gte.{uur_start}",
            "event_type": "eq.nudge_sent",
            "limit": 1,
        },
        timeout=30,
    )
    resp.raise_for_status()
    return len(resp.json()) > 0


def supabase_already_logged_today(event_type: str) -> bool:
    """Voorkomt dubbele 'goal_reached'-rijen: check of dit event vandaag
    (lokale dag) al gelogd is."""
    start_lokale_dag = (
        datetime.now(TIMEZONE)
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .astimezone(timezone.utc)
        .isoformat()
    )
    resp = requests.get(
        f"{SUPABASE_URL}/rest/v1/accountability_log",
        headers=SUPABASE_HEADERS,
        params={
            "select": "id",
            "created_at": f"gte.{start_lokale_dag}",
            "event_type": f"eq.{event_type}",
            "limit": 1,
        },
        timeout=30,
    )
    resp.raise_for_status()
    return len(resp.json()) > 0


def supabase_log(event_type: str, details: dict) -> None:
    resp = requests.post(
        f"{SUPABASE_URL}/rest/v1/accountability_log",
        headers=SUPABASE_HEADERS,
        json={"event_type": event_type, "details": details},
        timeout=30,
    )
    resp.raise_for_status()


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------

def telegram_send(text: str) -> None:
    resp = requests.post(
        f"{TELEGRAM_API_BASE}/sendMessage",
        json={"chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "HTML"},
        timeout=30,
    )
    resp.raise_for_status()


# ---------------------------------------------------------------------------
# Beslislogica
# ---------------------------------------------------------------------------

def bereken_verwachte_stappen(nu_lokaal: datetime) -> int:
    """Lineaire pace-verwachting: hoeveel stappen je nu al zou moeten hebben
    als je STEP_GOAL gelijkmatig verdeelt over de wakkere uren.

    `nu_lokaal` moet al in TIMEZONE staan, anders schuift dit mee met UTC."""
    wakkere_uren = max(DAG_EIND_UUR - DAG_START_UUR, 1)
    uren_verstreken = max(0, min(nu_lokaal.hour - DAG_START_UUR, wakkere_uren))
    return int(STEP_GOAL * (uren_verstreken / wakkere_uren))


def maak_bericht(steps: int, verwacht: int, recovery_data: dict | None) -> str:
    tekort = verwacht - steps
    recovery_score = None
    if recovery_data and recovery_data.get("recovery"):
        recovery_score = recovery_data["recovery"].get("score", {}).get("recovery_score")

    regels = [f"⚠️ Je loopt achter op je stappendoel."]
    regels.append(f"Nu: {steps} stappen. Op dit punt van de dag zou je ongeveer {verwacht} moeten hebben.")
    regels.append(f"Nog {tekort} stappen tekort ten opzichte van je pace.")

    if recovery_score is not None:
        if recovery_score >= 67:
            regels.append(f"Recovery vandaag: {recovery_score}%. Genoeg ruimte, ga nu even lopen.")
        elif recovery_score >= 34:
            regels.append(f"Recovery vandaag: {recovery_score}%. Rustig tempo is prima, maar blijf bewegen.")
        else:
            regels.append(f"Recovery vandaag: {recovery_score}%. Laag, dus een korte wandeling volstaat.")

    regels.append("Reageer met ✅ zodra je onderweg bent.")
    return "\n".join(regels)


def main() -> None:
    nu_lokaal = datetime.now(TIMEZONE)

    if not (DAG_START_UUR <= nu_lokaal.hour < DAG_EIND_UUR):
        print(f"Buiten actieve uren ({nu_lokaal.strftime('%H:%M')} lokale tijd), geen check.")
        return

    steps = supabase_get_todays_steps()
    verwacht = bereken_verwachte_stappen(nu_lokaal)

    print(f"Stappen vandaag: {steps}, verwacht op dit tijdstip: {verwacht}")

    if steps >= STEP_GOAL:
        print("Dagdoel al gehaald, geen nudge nodig.")
        if not supabase_already_logged_today("goal_reached"):
            supabase_log("goal_reached", {"steps": steps})
        return

    if steps >= verwacht:
        print("Je ligt op schema, geen nudge nodig.")
        return

    if supabase_already_nudged_this_hour():
        print("Al genudged dit uur, wachten tot volgend uur.")
        return

    try:
        access_token = whoop_get_access_token()
        recovery_data = whoop_get_latest_recovery(access_token)
    except requests.HTTPError as e:
        print(f"Whoop-call mislukt, stuur bericht zonder recovery-context: {e}")
        recovery_data = None

    bericht = maak_bericht(steps, verwacht, recovery_data)
    telegram_send(bericht)
    supabase_log("nudge_sent", {"steps": steps, "verwacht": verwacht})
    print("Nudge verstuurd.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"Fout tijdens run: {e}", file=sys.stderr)
        sys.exit(1)
