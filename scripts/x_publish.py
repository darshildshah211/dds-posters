"""Publish due X (Twitter) posts from x/queue/*.json using X's official API v2.

Run by GitHub Actions every 15 minutes. Uses only the Python standard library.
Login = OAuth 2.0 (X no longer offers OAuth 1.0a keys to new apps). GitHub secrets:
  X_CLIENT_ID, X_CLIENT_SECRET   - from the app in console.x.com
  X_REFRESH_TOKEN                - from running scripts/x_auth.py once on your computer
  GH_PAT                         - fine-grained GitHub token (this repo, Secrets: read & write)
X rotates the refresh token on every use, so each run saves the new one back into
the X_REFRESH_TOKEN secret with the GitHub CLI.

Queue file (x/queue/<name>.json):
  {"publish_at": "2026-12-18T08:15:00+05:30",   # when to publish (ISO, with offset)
   "max_late_hours": 3,                           # skip instead of posting if later than this
   "approved": true,                              # REQUIRED - set only after Darshil says "approved"
   "text": "single post text ..."}                # or:
   "thread": ["post 1", "post 2", ...]            # posted as a reply chain
   "image": "x/media/2026-12-18-sip.png",         # optional infographic (PNG/JPG, < 5 MB), or
   "video": "x/media/2026-12-18-x.mp4",           # optional short MP4 (H.264, < 15 MB)
   "alt": "short description for screen readers"  # media attaches to the first post

Files without "approved": true are never posted.
After posting, the file moves to x/queue/done/ (with the post ids added).
Too-late files move to x/queue/skipped/.
Exit code 2 = login rejected (GitHub then emails the owner).
"""
import base64
import datetime as dt
import glob
import json
import os
import subprocess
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


def check_can_save():
    """Make sure GH_PAT can write repo secrets BEFORE using the X refresh token: X cancels the
    old refresh token on use, so a new one that can't be saved would lose the login."""
    if not os.environ.get("GH_TOKEN"):
        raise AuthError("GH_PAT secret missing - cannot save the rotated X login")
    repo = os.environ.get("GITHUB_REPOSITORY", "darshildshah211/dds-posters")
    r = subprocess.run(["gh", "api", f"repos/{repo}/actions/secrets/public-key", "--jq", ".key_id"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise AuthError("GH_PAT does not work (" + (r.stderr.strip().splitlines() or ["?"])[0][:120] +
                        "). Fix GH_PAT first; the X login was NOT used, so it is still valid.")


def refresh_access_token(keys):
    """Swap the stored refresh token for a 2-hour access token, and save the new
    refresh token (X invalidates the old one) back into the GitHub secret."""
    check_can_save()
    body = urllib.parse.urlencode({"grant_type": "refresh_token",
                                   "refresh_token": keys["X_REFRESH_TOKEN"],
                                   "client_id": keys["X_CLIENT_ID"]}).encode()
    basic = base64.b64encode(f"{keys['X_CLIENT_ID']}:{keys['X_CLIENT_SECRET']}".encode()).decode()
    req = urllib.request.Request("https://api.x.com/2/oauth2/token", data=body, headers={
        "Authorization": "Basic " + basic, "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            tok = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise AuthError(f"refresh failed HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")
    print("::add-mask::" + tok["access_token"])
    if tok.get("refresh_token"):
        print("::add-mask::" + tok["refresh_token"])
        save_refresh_token(tok["refresh_token"])
    return tok["access_token"]


def save_refresh_token(token):
    if not os.environ.get("GH_TOKEN"):
        raise RuntimeError("GH_PAT secret missing - cannot save the rotated X refresh token")
    repo = os.environ.get("GITHUB_REPOSITORY", "darshildshah211/dds-posters")
    subprocess.run(["gh", "secret", "set", "X_REFRESH_TOKEN", "--repo", repo, "--body", token],
                   check=True, stdout=subprocess.DEVNULL)


def call(method, url, access_token, body=None):
    h = {"Authorization": "Bearer " + access_token}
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
    names = ["X_CLIENT_ID", "X_CLIENT_SECRET", "X_REFRESH_TOKEN"]
    keys = {n: "".join(os.environ.get(n, "").split()) for n in names}  # drop stray spaces/newlines
    missing = [n for n, v in keys.items() if not v]
    if not os.environ.get("GH_TOKEN"):
        missing.append("GH_PAT")
    return keys, missing


def parts_of(item):
    if item.get("thread"):
        return list(item["thread"])
    return [item["text"]]


def validate(item):
    errs = []
    if item.get("video"):
        if not os.path.isfile(item["video"]):
            errs.append(f"video not found: {item['video']}")
        elif os.path.getsize(item["video"]) > 15 * 1024 * 1024:
            errs.append("video is over 15 MB")
    if item.get("image"):
        if not os.path.isfile(item["image"]):
            errs.append(f"image not found: {item['image']}")
        elif os.path.getsize(item["image"]) > 5 * 1024 * 1024:
            errs.append("image is over 5 MB")
    if item.get("approved") is not True:
        errs.append('not approved (needs "approved": true)')
    for i, t in enumerate(parts_of(item), 1):
        n = weighted_len(t)
        if n > LIMIT:
            errs.append(f"post {i} is {n} characters (limit {LIMIT})")
    return errs


def upload_image(access, path, alt=""):
    """X API v2 media upload (needs the media.write scope). Returns the media id."""
    import mimetypes
    ctype = mimetypes.guess_type(path)[0] or "image/png"
    boundary = "----dds" + os.urandom(8).hex()
    with open(path, "rb") as fh:
        blob = fh.read()
    parts = []
    for name, value in (("media_category", "tweet_image"), ("media_type", ctype)):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="media"; filename="{os.path.basename(path)}"\r\n'
                 f'Content-Type: {ctype}\r\n\r\n'.encode() + blob + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(API + "/media/upload", data=b"".join(parts), method="POST", headers={
        "Authorization": "Bearer " + access,
        "Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            res = json.loads(r.read())
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace")[:500]
        if e.code in (401, 403):
            raise AuthError(f"media upload HTTP {e.code}: {msg}")
        raise RuntimeError(f"media upload HTTP {e.code}: {msg}")
    media_id = res["data"]["id"]
    if alt:
        try:
            call("POST", API + "/media/metadata", access,
                 {"id": media_id, "metadata": {"alt_text": {"text": alt[:1000]}}})
        except Exception as e:  # alt text is nice-to-have; never block the post
            print(f"alt text not set: {e}")
    return media_id


def _multipart(fields, file_field=None, filename=None, blob=None, ctype=None):
    boundary = "----dds" + os.urandom(8).hex()
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
             for k, v in fields]
    if file_field:
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
                     f'Content-Type: {ctype}\r\n\r\n'.encode() + blob + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _raw(method, url, access, data=None, ctype=None, timeout=120):
    h = {"Authorization": "Bearer " + access}
    if ctype:
        h["Content-Type"] = ctype
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace")[:500]
        if e.code in (401, 403):
            raise AuthError(f"{url} HTTP {e.code}: {msg}")
        raise RuntimeError(f"{method} {url} -> HTTP {e.code}: {msg}")


def upload_video(access, path, alt=""):
    """X API v2 chunked upload: initialize -> append -> finalize -> wait for processing."""
    size = os.path.getsize(path)
    init = _raw("POST", API + "/media/upload/initialize", access,
                json.dumps({"media_type": "video/mp4", "total_bytes": size,
                            "media_category": "tweet_video"}).encode(), "application/json")
    media_id = init["data"]["id"]
    chunk = 4 * 1024 * 1024
    with open(path, "rb") as fh:
        idx = 0
        while True:
            blob = fh.read(chunk)
            if not blob:
                break
            body, ct = _multipart([("segment_index", idx)], "media", os.path.basename(path), blob,
                                  "application/octet-stream")
            _raw("POST", f"{API}/media/upload/{media_id}/append", access, body, ct)
            idx += 1
    fin = _raw("POST", f"{API}/media/upload/{media_id}/finalize", access, b"", None)
    info = (fin.get("data") or {}).get("processing_info")
    waited = 0
    while info and info.get("state") in ("pending", "in_progress") and waited < 300:
        wait = int(info.get("check_after_secs", 5))
        time.sleep(wait)
        waited += wait
        st = _raw("GET", f"{API}/media/upload?command=STATUS&media_id={media_id}", access)
        info = (st.get("data") or {}).get("processing_info")
    if info and info.get("state") == "failed":
        raise RuntimeError(f"video processing failed: {info}")
    if alt:
        try:
            call("POST", API + "/media/metadata", access,
                 {"id": media_id, "metadata": {"alt_text": {"text": alt[:1000]}}})
        except Exception as e:
            print(f"alt text not set: {e}")
    return media_id


def publish(access, item):
    ids, reply_to = [], None
    media_id = None
    if item.get("video"):
        media_id = upload_video(access, item["video"], item.get("alt", ""))
    elif item.get("image"):
        media_id = upload_image(access, item["image"], item.get("alt", ""))
    for t in parts_of(item):
        body = {"text": t}
        if media_id and not ids:
            body["media"] = {"media_ids": [media_id]}
        if reply_to:
            body["reply"] = {"in_reply_to_tweet_id": reply_to}
        res = call("POST", API + "/tweets", access, body)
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
        # lengths only (never values) to spot a swapped or mis-pasted secret
        print("Secret lengths: " + ", ".join(f"{n}={len(v)}" for n, v in keys.items()))
        try:
            me = call("GET", API + "/users/me", refresh_access_token(keys))["data"]
        except AuthError as e:
            print("X rejected the login. Check the X secrets (see lengths above) or run the X login again. " + str(e))
            return 2
        print(f"X login works. Connected as: @{me['username']} ({me['name']})")
        return 0

    if "--wait" in sys.argv:
        # GitHub's 15-minute timer is unreliable (it can skip hours), so a push of a queue file
        # starts this job straight away and it waits here until the earliest post is due.
        soonest = None
        for f in glob.glob(f"{QDIR}/*.json"):
            it = json.load(open(f, encoding="utf-8"))
            w = dt.datetime.fromisoformat(it["publish_at"])
            w = w if w.tzinfo else w.replace(tzinfo=IST)
            if it.get("approved") is True and (soonest is None or w < soonest):
                soonest = w
        if soonest:
            secs = (soonest - dt.datetime.now(dt.timezone.utc)).total_seconds()
            if 0 < secs <= 5 * 3600:
                print(f"Waiting {secs/60:.0f} min until {soonest.astimezone(IST):%d %b %H:%M} IST...", flush=True)
                time.sleep(secs + 5)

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
                med = item.get("video") or item.get("image")
                img = f" + {med}" if med and i == 1 else ""
                print(f"WOULD POST {f} [{i}] ({weighted_len(t)} chars){img}\n{t}\n")
        return 0

    if missing:
        print("Missing GitHub secrets: " + ", ".join(missing))
        return 1

    try:
        access = refresh_access_token(keys)
    except AuthError as e:
        print("X login failed - run scripts/x_auth.py again. " + str(e))
        return 2

    rc = 0
    for f, item in due:
        try:
            ids = publish(access, item)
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
