// Supabase Edge Function: verwerkt Telegram-replies op de accountability-bot.
//
// Whoop heeft geen streak-teller, dus die bouwen we hier: als je op het
// nudge-bericht reageert met ✅ (of "gedaan"/"klaar"/"done", voor de zekerheid),
// loggen we dat als `reply_confirmed` in `accountability_log`. Een dag telt
// mee voor de streak als er die dag een `reply_confirmed` OF een
// `goal_reached` event is (zie whoop_accountability.py).
//
// Setup (eenmalig):
//   1. Deploy: supabase functions deploy telegram-webhook --no-verify-jwt
//   2. Zet secrets op het project (Edge Function secrets, niet repo secrets):
//        supabase secrets set TELEGRAM_BOT_TOKEN=... TELEGRAM_CHAT_ID=... \
//          TELEGRAM_WEBHOOK_SECRET=... SUPABASE_URL=... SUPABASE_SERVICE_KEY=...
//      TELEGRAM_WEBHOOK_SECRET is een zelfverzonnen random string, gebruikt
//      om te verifieren dat de request echt van Telegram komt.
//   3. Vertel Telegram waar hij updates naartoe moet sturen:
//        curl "https://api.telegram.org/bot<TOKEN>/setWebhook" \
//          -d "url=https://<project-ref>.supabase.co/functions/v1/telegram-webhook" \
//          -d "secret_token=<TELEGRAM_WEBHOOK_SECRET>"
//   4. Test door in Telegram te reageren op een nudge-bericht met ✅.

// deno-lint-ignore-file no-explicit-any

const TELEGRAM_BOT_TOKEN = Deno.env.get("TELEGRAM_BOT_TOKEN")!;
const TELEGRAM_CHAT_ID = Deno.env.get("TELEGRAM_CHAT_ID")!;
const TELEGRAM_WEBHOOK_SECRET = Deno.env.get("TELEGRAM_WEBHOOK_SECRET")!;
const SUPABASE_URL = Deno.env.get("SUPABASE_URL")!;
const SUPABASE_SERVICE_KEY = Deno.env.get("SUPABASE_SERVICE_KEY")!;

const CONFIRM_WOORDEN = ["✅", "gedaan", "klaar", "done"];

const SUPABASE_HEADERS = {
  apikey: SUPABASE_SERVICE_KEY,
  Authorization: `Bearer ${SUPABASE_SERVICE_KEY}`,
  "Content-Type": "application/json",
};

function isConfirmatie(tekst: string | undefined): boolean {
  if (!tekst) return false;
  const laag = tekst.trim().toLowerCase();
  return CONFIRM_WOORDEN.some((w) => laag.includes(w.toLowerCase()));
}

async function alVandaagBevestigd(startLokaleDagUtc: string): Promise<boolean> {
  const url = new URL(`${SUPABASE_URL}/rest/v1/accountability_log`);
  url.searchParams.set("select", "id");
  url.searchParams.set("created_at", `gte.${startLokaleDagUtc}`);
  url.searchParams.set("event_type", "eq.reply_confirmed");
  url.searchParams.set("limit", "1");
  const resp = await fetch(url, { headers: SUPABASE_HEADERS });
  if (!resp.ok) throw new Error(`Supabase select mislukt: ${resp.status}`);
  const rows = await resp.json();
  return rows.length > 0;
}

async function logBevestiging(details: Record<string, unknown>): Promise<void> {
  const resp = await fetch(`${SUPABASE_URL}/rest/v1/accountability_log`, {
    method: "POST",
    headers: SUPABASE_HEADERS,
    body: JSON.stringify({ event_type: "reply_confirmed", details }),
  });
  if (!resp.ok) throw new Error(`Supabase insert mislukt: ${resp.status}`);
}

// Streak = aantal opeenvolgende dagen (terugtellend vanaf vandaag) met een
// reply_confirmed OF goal_reached event.
async function berekenStreak(): Promise<number> {
  const url = new URL(`${SUPABASE_URL}/rest/v1/accountability_log`);
  url.searchParams.set("select", "created_at,event_type");
  url.searchParams.set("event_type", "in.(reply_confirmed,goal_reached)");
  url.searchParams.set("order", "created_at.desc");
  url.searchParams.set("limit", "200");
  const resp = await fetch(url, { headers: SUPABASE_HEADERS });
  if (!resp.ok) throw new Error(`Supabase select mislukt: ${resp.status}`);
  const rows: { created_at: string }[] = await resp.json();

  const dagen = new Set(
    rows.map((r) => new Date(r.created_at).toLocaleDateString("sv-SE", { timeZone: "Europe/Amsterdam" })),
  );

  let streak = 0;
  const cursor = new Date();
  while (true) {
    const dagKey = cursor.toLocaleDateString("sv-SE", { timeZone: "Europe/Amsterdam" });
    if (!dagen.has(dagKey)) break;
    streak += 1;
    cursor.setDate(cursor.getDate() - 1);
  }
  return streak;
}

async function telegramReply(chatId: number, text: string): Promise<void> {
  await fetch(`https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ chat_id: chatId, text }),
  });
}

Deno.serve(async (req: Request) => {
  if (req.method !== "POST") {
    return new Response("Alleen POST", { status: 405 });
  }

  // Alleen requests met het juiste Telegram secret token accepteren.
  const secretHeader = req.headers.get("X-Telegram-Bot-Api-Secret-Token");
  if (secretHeader !== TELEGRAM_WEBHOOK_SECRET) {
    return new Response("Unauthorized", { status: 401 });
  }

  const update: any = await req.json();
  const message = update.message ?? update.edited_message;

  if (!message) {
    // Andere update-types (bv. callback_query) negeren we voorlopig.
    return new Response("ok");
  }

  const chatId = String(message.chat?.id ?? "");
  const tekst = message.text as string | undefined;

  // Alleen reageren op berichten uit jouw eigen chat.
  if (chatId !== TELEGRAM_CHAT_ID) {
    return new Response("ok");
  }

  if (!isConfirmatie(tekst)) {
    return new Response("ok");
  }

  try {
    const startLokaleDagUtc = new Date(
      new Date().toLocaleString("en-US", { timeZone: "Europe/Amsterdam" }),
    );
    startLokaleDagUtc.setHours(0, 0, 0, 0);

    if (await alVandaagBevestigd(startLokaleDagUtc.toISOString())) {
      return new Response("ok"); // vandaag al bevestigd, niets nieuws te loggen
    }

    await logBevestiging({ bericht: tekst });
    const streak = await berekenStreak();
    await telegramReply(message.chat.id, `Genoteerd ✅ Streak: ${streak} ${streak === 1 ? "dag" : "dagen"} op rij.`);
  } catch (err) {
    console.error(err);
    return new Response("error", { status: 500 });
  }

  return new Response("ok");
});
