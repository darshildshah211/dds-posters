"""Publish due X (Twitter) posts from x/queue/*.json using X's official API v2.

Run by GitHub Actions every 15 minutes. Uses only the Python standard library.
Login = OAuth 1.0a user keys stored as GitHub secrets (never in this repo):
  X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_SECRET

Queue file (x/queue/<name>.json):
  {"publish_at": "2026-12-18T08:15:00+05:30",   # when to publish (ISO, with offset)
   "max_late_hours": 3,                           # skip instead of posting if later than this
   "approved": true,                              # REQUIRED - set only after Darshil says "approved"
   "text": "single post text ..."}                # or:
   "thread": ["post 1", "post 2", ...]            # posted as a reply chain

Files without "approved": true are never posted.
After posting, the file moves to x/queue/done/ (with the post ids added).
Too-late files move to x/queue/skipped/.
Exit code 2 = keys rejected (GitHub then emails the owner).
"""
import base64
import datetime as dt
import glob
import hashlib
import hmac
import json
import os
import secrets
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.x.com/2"
QDIR = "x/queue"
LIMIT = int(os.environ.get("X_CHAR_LIMIT", "280"))  # raise only if the account has X Premium
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


class AuthError(Exception):
    pass


def weighted_len(text):
    """X's character count: most Latin text = 1, emoji/CJK etc = 2, any URL = 23."""
    import re
    n = 0
    for url in re.findall(r"https?://\S+", text):
        text = text.replace(url, "", 1)
        n += 23
    for ch in text:
        o = ord(ch)
        light = (o <= 4351 or 8192 <= o <= 8205 or 8208 <= o <= 8223 or 8242 <= o <= 8247)
        n += 1 if light else 2
    return n


def _pct(s):
    return urllib.parse.quote(str(s), safe="~-._")


def oauth_header(method, url, keys):
    p = {
        "oauth_consumer_key": keys["X_API_KEY"],
        "oauth_nonce": secrets.token_hex(16),
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(int(time.time())),
        "oauth_token": keys["X_ACCESS_TOKEN"],
        "oauth_version": "1.0",
    }
    base_url, _, query = url.partition("?")
    all_params = dict(p)
    all_params.update(dict(urllib.parse.parse_qsl(query)))
    param_str = "&".join(f"{_pct(k)}={_pct(v)}" for k, v in sorted(all_params.items()))
    base = "&".join([method.upper(), _pct(base_url), _pct(param_str)])
    key = _pct(keys["X_API_SECRET"]) + "&" + _pct(keys["X_ACCESS_SECRET"])
    p["oauth_signature"] = base64.b64encode(
        hmac.new(key.encode(), base.encode(), hashlib.sha1).digest()).decode()
    return "OAuth " + ", ".join(f'{_pct(k)}="{_pct(v)}"' for k, v in sorted(p.items()))


def call(method, url, keys, body=None):
    h = {"Authorization": oauth_header(method, url, keys)}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace")[:500]
        if e.code in (401, 403):
            raise AuthError(f"HTTP {e.code}: {msg}")
        raise RuntimeError(f"{method} {url} -> HTTP {e.code}: {msg}")


def load_keys():
    names = ["X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET"]
    keys = {n: os.environ.get(n, "") for n in names}
    missing = [n for n, v in keys.items() if not v]
    return keys, missing


def parts_of(item):
    if item.get("thread"):
        return list(item["thread"])
    return [item["text"]]


def validate(item):
    errs = []
    if item.get("approved") is not True:
        errs.append('not approved (needs "approved": true)')
    for i, t in enumerate(parts_of(item), 1):
        n = weighted_len(t)
        if n > LIMIT:
            errs.append(f"post {i} is {n} characters (limit {LIMIT})")
    return errs


def publish(keys, item):
    ids, reply_to = [], None
    for t in parts_of(item):
        body = {"text": t}
        if reply_to:
            body["reply"] = {"in_reply_to_tweet_id": reply_to}
        res = call("POST", API + "/tweets", keys, body)
        reply_to = res["data"]["id"]
        ids.append(reply_to)
    return ids


def main():
    dry = "--dry-run" in sys.argv
    keys, missing = load_keys()

    if "--check" in sys.argv:
        if missing:
            print("Missing GitHub secrets: " + ", ".join(missing))
            return 1
        try:
            me = call("GET", API + "/users/me", keys)["data"]
        except AuthError as e:
            print("X rejected the keys. Regenerate them in the X Developer Console. " + str(e))
            return 2
        print(f"X login works. Connected as: @{me['username']} ({me['name']})")
        return 0

    now = dt.datetime.now(dt.timezone.utc)
    due = []
    for f in sorted(glob.glob(f"{QDIR}/*.json")):
        item = json.load(open(f, encoding="utf-8"))
        when = dt.datetime.fromisoformat(item["publish_at"])
        if when.tzinfo is None:
            when = when.replace(tzinfo=IST)
        if when > now:
            continue
        late = (now - when).total_seconds() / 3600
        if late > float(item.get("max_late_hours", 3)):
            print(f"SKIP (too late by {late:.1f}h): {f}")
            if not dry:
                shutil.move(f, f"{QDIR}/skipped/" + os.path.basename(f))
            continue
        errs = validate(item)
        if errs:
            print(f"HOLD {f}: " + "; ".join(errs))
            continue
        due.append((f, item))

    if not due:
        print("Nothing due.")
        return 0

    if dry:
        for f, item in due:
            for i, t in enumerate(parts_of(item), 1):
                print(f"WOULD POST {f} [{i}] ({weighted_len(t)} chars)\n{t}\n")
        return 0

    if missing:
        print("Missing GitHub secrets: " + ", ".join(missing))
        return 1

    rc = 0
    for f, item in due:
        try:
            ids = publish(keys, item)
        except AuthError as e:
            print("X rejected the keys while posting: " + str(e))
            return 2
        except Exception as e:
            print(f"FAILED {f}: {e}")
            rc = 1
            continue
        item["posted_ids"] = ids
        item["posted_at"] = now.isoformat()
        json.dump(item, open(f, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
        shutil.move(f, f"{QDIR}/done/" + os.path.basename(f))
        print(f"POSTED {f} -> https://x.com/i/status/{ids[0]}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
