"""ONE-TIME X login helper. Run this on YOUR OWN computer (not on GitHub):

    python3 x_auth.py          (Mac)
    python  x_auth.py          (Windows)

It asks for the app's Client ID and Client Secret, opens X in your browser,
you click "Authorize app", and it prints a REFRESH TOKEN.
Paste that token into GitHub -> dds-posters -> Settings -> Secrets and variables
-> Actions -> secret named X_REFRESH_TOKEN. Nothing is sent anywhere else.
Uses only the Python standard library.
"""
import base64
import getpass
import hashlib
import http.server
import json
import secrets
import urllib.parse
import urllib.request
import webbrowser

REDIRECT = "http://127.0.0.1:8765/callback"
SCOPES = "tweet.read tweet.write users.read media.write offline.access"
result = {}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        result.update({k: v[0] for k, v in q.items()})
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write("<h2>Done. You can close this tab and go back to the terminal.</h2>".encode())

    def log_message(self, *a):
        pass


def main():
    client_id = input("Paste the Client ID: ").strip()
    client_secret = getpass.getpass("Paste the Client Secret (hidden as you type): ").strip()
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe(16)
    url = "https://x.com/i/oauth2/authorize?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT,
        "scope": SCOPES, "state": state, "code_challenge": challenge,
        "code_challenge_method": "S256"})

    server = http.server.HTTPServer(("127.0.0.1", 8765), Handler)
    print("\nOpening X in your browser. Click 'Authorize app'.\nIf it doesn't open, copy this link into your browser:\n" + url + "\n")
    webbrowser.open(url)
    while "code" not in result and "error" not in result:
        server.handle_request()
    if result.get("error") or result.get("state") != state:
        print("Authorization was cancelled or failed:", result.get("error", "state mismatch"))
        return
    body = urllib.parse.urlencode({"grant_type": "authorization_code", "code": result["code"],
                                   "redirect_uri": REDIRECT, "code_verifier": verifier}).encode()
    basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    req = urllib.request.Request("https://api.x.com/2/oauth2/token", data=body, headers={
        "Authorization": "Basic " + basic, "Content-Type": "application/x-www-form-urlencoded"})
    try:
        tok = json.load(urllib.request.urlopen(req, timeout=30))
    except urllib.error.HTTPError as e:
        print("X refused the login:", e.read().decode(errors="replace")[:300])
        return
    print("\nSUCCESS. Copy the line below into the GitHub secret X_REFRESH_TOKEN:\n")
    print(tok["refresh_token"])
    print("\nThen close this window. Don't share this token with anyone.")


if __name__ == "__main__":
    main()
