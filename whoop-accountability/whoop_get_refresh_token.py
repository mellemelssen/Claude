"""
Eenmalige setup: haal je eerste Whoop refresh token op.

Dit draai je EEN KEER lokaal op je eigen laptop, niet in GitHub Actions.
Daarna zet je de refresh token als GitHub secret en heb je dit script
niet meer nodig (tenzij de refresh token ooit verloopt of wordt ingetrokken).

Vereisten vooraf:
1. Maak een app aan op https://developer.whoop.com (Dashboard > Create App).
2. Zet als Redirect URI: http://localhost:8000/callback
3. Noteer je Client ID en Client Secret.
4. Vul die hieronder in, of zet ze als environment variables
   WHOOP_CLIENT_ID en WHOOP_CLIENT_SECRET voordat je dit script draait.

Gebruik:
    pip install requests
    python whoop_get_refresh_token.py
Volg de link die verschijnt, log in bij Whoop, keur de app goed.
Je browser wordt teruggestuurd naar localhost, dit script vangt dat op
en print je refresh token.
"""

import os
import urllib.parse
import http.server
import webbrowser
import requests

CLIENT_ID = os.environ.get("WHOOP_CLIENT_ID", "PLAATS_HIER_JE_CLIENT_ID")
CLIENT_SECRET = os.environ.get("WHOOP_CLIENT_SECRET", "PLAATS_HIER_JE_CLIENT_SECRET")
REDIRECT_URI = "http://localhost:8000/callback"
SCOPES = "offline read:cycles read:recovery read:workout"

AUTH_URL = "https://api.prod.whoop.com/oauth/oauth2/auth"
TOKEN_URL = "https://api.prod.whoop.com/oauth/oauth2/token"

ontvangen_code = {}


class CallbackHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        query = urllib.parse.urlparse(self.path).query
        params = urllib.parse.parse_qs(query)
        if "code" in params:
            ontvangen_code["code"] = params["code"][0]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Gelukt, je mag dit tabblad sluiten en terug naar de terminal.")
        else:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b"Geen code ontvangen.")

    def log_message(self, format, *args):
        pass  # stille server, geen ruis in de terminal


def main():
    if CLIENT_ID.startswith("PLAATS_HIER") or CLIENT_SECRET.startswith("PLAATS_HIER"):
        print("Vul eerst je WHOOP_CLIENT_ID en WHOOP_CLIENT_SECRET in (bovenaan dit bestand of als env var).")
        return

    state = "whoop-accountability-setup"
    auth_query = urllib.parse.urlencode({
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPES,
        "state": state,
    })
    auth_link = f"{AUTH_URL}?{auth_query}"

    print("Open deze link in je browser (of hij opent vanzelf):")
    print(auth_link)
    webbrowser.open(auth_link)

    server = http.server.HTTPServer(("localhost", 8000), CallbackHandler)
    print("Wachten op de callback op http://localhost:8000/callback ...")
    while "code" not in ontvangen_code:
        server.handle_request()

    code = ontvangen_code["code"]

    token_resp = requests.post(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "redirect_uri": REDIRECT_URI,
            "scope": SCOPES,
        },
        timeout=30,
    )
    token_resp.raise_for_status()
    data = token_resp.json()

    print("\nGelukt. Dit zijn je tokens:\n")
    print(f"WHOOP_ACCESS_TOKEN  (verloopt snel, hoef je nergens op te slaan): {data['access_token']}")
    print(f"WHOOP_REFRESH_TOKEN (deze moet je als GitHub secret zetten):     {data['refresh_token']}")


if __name__ == "__main__":
    main()
