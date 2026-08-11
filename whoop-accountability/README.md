# Whoop Accountability Bot

Stuurt je een Telegram-bericht als je achterloopt op je dagelijkse stappendoel,
met context uit je Whoop-recovery. Draait automatisch via GitHub Actions, geen
server nodig. Reageer je met ✅ op het bericht, dan telt dat mee voor je streak,
zichtbaar in het dashboard.

## Wat is er al klaar

- `whoop_accountability.py` - het hoofdscript, volledig werkend, tijdzone-bewust
  (Europe/Amsterdam, geen zomer-/wintertijd-gedoe meer)
- `whoop_get_refresh_token.py` - eenmalige OAuth-setup voor Whoop
- `supabase_schema.sql` - database schema, inclusief read-only policy voor het dashboard
- `supabase/functions/telegram-webhook/index.ts` - verwerkt je ✅-reply automatisch
  en houdt de streak bij
- `dashboard/index.html` - los, zelfstandig streak-dashboard (geen build-stap,
  geen server: gewoon een HTML-bestand)
- `.github/workflows/accountability.yml` - de cron job, draait elk uur en bepaalt
  zelf (op lokale tijd) of dat binnen 07:00-22:00 valt
- `.env.example` - alle benodigde variabelen op een rij

## Wat jij nog moet doen (eenmalig, ongeveer 25-30 minuten)

### 1. Whoop developer app

1. Ga naar https://developer.whoop.com, log in met je Whoop-account.
2. Dashboard > Create App.
3. Redirect URI: `http://localhost:8000/callback`
4. Noteer je Client ID en Client Secret.
5. Draai lokaal (op een device waar je even Python kan draaien, dit hoeft
   maar één keer):
   ```
   pip install requests
   export WHOOP_CLIENT_ID=...
   export WHOOP_CLIENT_SECRET=...
   python whoop_get_refresh_token.py
   ```
6. Volg de link, log in, keur goed. Het script print je `WHOOP_REFRESH_TOKEN`.
   Bewaar die.

### 2. Telegram bot

1. Open Telegram, zoek `@BotFather`, stuur `/newbot`, volg de stappen.
2. Je krijgt een token terug, dat is je `TELEGRAM_BOT_TOKEN`.
3. Zoek `@userinfobot`, stuur een bericht, hij geeft je jouw `chat_id` terug.
   Dat is je `TELEGRAM_CHAT_ID`.
4. Stuur zelf één bericht naar je nieuwe bot (anders mag hij jou nog niet
   berichten sturen, Telegram-regel).

### 3. Supabase

1. Nieuw project op supabase.com (of gebruik een bestaand project).
2. SQL Editor > plak de inhoud van `supabase_schema.sql` > Run.
3. Settings > API: noteer je Project URL (`SUPABASE_URL`), de
   `service_role` key (`SUPABASE_SERVICE_KEY`) én de `anon` key (voor het
   dashboard, hierna).

### 4. GitHub secrets

In je repo: Settings > Secrets and variables > Actions > New repository secret.
Zet daar deze zeven secrets neer:

- `WHOOP_CLIENT_ID`
- `WHOOP_CLIENT_SECRET`
- `WHOOP_REFRESH_TOKEN`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `SUPABASE_URL`
- `SUPABASE_SERVICE_KEY`

### 5. Stappen naar Supabase krijgen (iPhone Shortcut)

Whoop heeft geen stappenteller in de API, dus die haal je uit de Gezondheid-app
van je iPhone via een Shortcuts-automation.

1. Open de Shortcuts-app > tab Automatie > + > Persoonlijke automatisering.
2. Kies trigger "Tijd van de dag", herhalend, elk uur (of gebruik "Gezondheid"
   als trigger als je dat liever hebt, dan draait hij bij elke sync).
3. Voeg actie toe: "Gezondheidsgegevens ophalen" > Type: Stappen > Vandaag.
4. Voeg actie toe: "Inhoud van URL ophalen":
   - URL: `https://JOUW-PROJECT.supabase.co/rest/v1/steps_log`
   - Methode: POST
   - Headers:
     - `apikey`: jouw service_role key
     - `Authorization`: `Bearer JOUW-SERVICE-ROLE-KEY`
     - `Content-Type`: `application/json`
   - Request Body (JSON): `{ "step_count": [Stappen van stap 3] }`
5. Zet "Voor uitvoering vragen" uit, zodat hij stil op de achtergrond draait.

Test het door de automation handmatig te draaien en in Supabase (Table
Editor > steps_log) te checken of er een rij bijkomt.

### 6. Telegram-webhook deployen (voor de streak / ✅-verwerking)

Vereist de [Supabase CLI](https://supabase.com/docs/guides/cli) (`npm install -g supabase`
of `brew install supabase/tap/supabase`), eenmalig op een device met terminal-toegang:

```
supabase login
supabase link --project-ref JOUW-PROJECT-REF
supabase functions deploy telegram-webhook --no-verify-jwt
supabase secrets set \
  TELEGRAM_BOT_TOKEN=... \
  TELEGRAM_CHAT_ID=... \
  TELEGRAM_WEBHOOK_SECRET=$(openssl rand -hex 24) \
  SUPABASE_URL=https://JOUW-PROJECT.supabase.co \
  SUPABASE_SERVICE_KEY=...
```

Vertel Telegram daarna waar hij updates naartoe moet sturen (gebruik dezelfde
`TELEGRAM_WEBHOOK_SECRET` als hierboven):

```
curl "https://api.telegram.org/bot<TELEGRAM_BOT_TOKEN>/setWebhook" \
  -d "url=https://JOUW-PROJECT-REF.supabase.co/functions/v1/telegram-webhook" \
  -d "secret_token=<TELEGRAM_WEBHOOK_SECRET>"
```

Test door in Telegram op een nudge-bericht te reageren met ✅ — je krijgt een
bevestiging terug met je actuele streak.

### 7. Dashboard bekijken

`dashboard/index.html` is een los, zelfstandig bestand — geen build-stap,
geen hosting nodig. Twee manieren om 'm te gebruiken:

- **Lokaal**: download het bestand en open het in een browser (dubbelklikken
  volstaat). Vul boven in de pagina je `SUPABASE_URL` en `anon`-key in
  (Settings > API in Supabase). Die worden alleen in de localStorage van díe
  browser bewaard, nergens anders.
- **Gehost, zodat het overal werkt zonder bestand te bewaren**: zet GitHub
  Pages aan voor deze repo (Settings > Pages > Deploy from branch > map
  `/whoop-accountability/dashboard`). Dan heb je een permanente URL die je
  vanaf elk device kan openen.

## Lokaal testen (van het hoofdscript)

```
cp .env.example .env
# vul .env in
pip install -r requirements.txt
export $(cat .env | xargs)   # of gebruik python-dotenv
python whoop_accountability.py
```

## Hoe de logica werkt

- Het script verwacht dat je stappen lineair over de dag verdeelt tussen
  `DAG_START_UUR` en `DAG_EIND_UUR` (standaard 07:00-22:00, lokale tijd
  Europe/Amsterdam).
- Ligt je actuele stappenaantal onder die verwachte pace, dan krijg je een
  bericht, met je Whoop-recoveryscore als context (hoog = ga gewoon lopen,
  laag = een korte wandeling is genoeg).
- Er wordt maximaal één keer per uur genudged, ook al draait de cron vaker.
- Zodra je dagdoel gehaald is, stopt het voor die dag en telt de dag mee voor
  je streak.
- Reageer met ✅ (of "gedaan"/"klaar"/"done") op het Telegram-bericht om het
  af te vinken. De `telegram-webhook` Edge Function verwerkt dat automatisch
  en stuurt je actuele streak terug.
- Een dag telt mee voor de streak als je die dag óf het doel hebt gehaald,
  óf hebt bevestigd met ✅ na een nudge.
- Het dashboard (`dashboard/index.html`) visualiseert dat: een kalender van
  de laatste 35 dagen, je huidige streak, en je stappen per dag.

## Nog open (bewuste scope-keuzes)

- **Notificaties bij nieuwe refresh token**: Whoop kan bij elke refresh een
  nieuwe `WHOOP_REFRESH_TOKEN` teruggeven. Het script print die naar de
  Actions-logs, maar werkt de GitHub secret niet automatisch bij (dat vraagt
  een GitHub API-token met secret-schrijfrechten in de workflow, een bewuste
  extra attack-surface). Check zo nu en dan de Actions-logs, of zeg het als
  je wilt dat ik dat automatisch maak.
- **Dashboard-hosting**: werkt lokaal of via GitHub Pages (zie hierboven).
  Een eigen domein of integratie in Nora is een kleine vervolgstap zodra je
  weer bij je Mac bent.
