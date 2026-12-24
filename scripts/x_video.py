"""Render a 10-second animated infographic (1080x1350, 30 fps, H.264) for an X post.

    python3 scripts/x_video.py SPEC.json OUT.mp4 [--stills DIR] [--no-music]

By default an original background track from scripts/x_music.py is mixed in (royalty-free).

SPEC (all figures must already be verified - this script only draws them):
{
  "kicker":  "TRENDING · 17 DEC 2026",
  "title":   "India-US trade deal: what actually happened",
  "sub":     "Talks 'substantially concluded' on 14 Dec at the G20, Miami",
  "bars": {"title": "US tariff on Indian goods (%)",
           "items": [["Without a deal (proposed)", 25, "USTR"], ...],
           "unit": "%"},
  "stat": {"label": "Nifty 50 on 15 Dec", "value": "25,900.60",
           "note": "Crossed 26,000 intraday, closed -0.12%"},
  "watch":   ["Final tariff schedule", "Legal review of the text"],
  "takeaway": "The deal is announced. The fine print is not.",
  "sources": "Sources: USTR, Commerce Ministry, NSE"
}
Scenes: 0-3 s title, 3-6.3 s animated bars, 6.3-10 s market stat + what to watch (final frame holds ~1.3 s).
Disclaimer footer (ARN) is on every frame.
"""
import json
import math
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ig_gen as g  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

W, H, FPS = 1080, 1350, 30
S1, S2, S3 = 3.0, 3.3, 3.7
M = g.M


def ease(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def base():
    img, d = g.feed_canvas()
    g.footer(d, W, 1200)
    return img


def fade_text(img, xy, text, font, t, fill=g.BLACK):
    """Draw text sliding up 24px and fading in over t in [0,1]."""
    if t <= 0:
        return
    a = ease(t)
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((xy[0], xy[1] + 24 * (1 - a)), text, font=font,
                               fill=fill + (int(255 * a),))
    img.paste(layer, (0, 0), layer)


def lines(d, text, font, width):
    return g.wrap(d, text, font, width)


def scene1(spec, f, n):
    img = base()
    d = ImageDraw.Draw(img)
    t = f / FPS
    fade_text(img, (M, 190), spec["kicker"].upper(), g.MM(26), t / 0.5)
    y = 300
    for i, ln in enumerate(lines(d, spec["title"].upper(), g.SB(74), W - 2 * M)):
        fade_text(img, (M, y), ln, g.SB(74), (t - 0.3 - 0.25 * i) / 0.6)
        y += 88
    y += 30
    if t > 1.2:
        d.rectangle([M, y, M + int((W - 2 * M) * ease((t - 1.2) / 0.6)), y + 6], fill=g.BLACK)
    y += 50
    for i, ln in enumerate(lines(d, spec["sub"], g.SI(40), W - 2 * M)):
        fade_text(img, (M, y), ln, g.SI(40), (t - 1.5 - 0.2 * i) / 0.6)
        y += 54
    return img


def scene2(spec, f, n):
    img = base()
    d = ImageDraw.Draw(img)
    t = f / FPS
    bars = spec["bars"]
    d.text((M, 190), bars["title"].upper(), font=g.MM(26), fill=g.BLACK)
    items = bars["items"]
    vmax = max(v for _, v, _ in items) * 1.15
    top, gap, bh = 290, 60, 150
    for i, (label, val, note) in enumerate(items):
        p = ease((t - 0.3 - 0.35 * i) / 1.1)
        y = top + i * (bh + gap)
        d.text((M, y), label, font=g.SS(34), fill=g.BLACK)
        by = y + 52
        d.rectangle([M, by, W - M, by + 70], outline=g.LIGHT, width=2)
        wfull = (W - 2 * M) * val / vmax
        if p > 0:
            d.rectangle([M, by, M + int(wfull * p), by + 70], fill=g.BLACK)
            shown = val * p
            dec = 0 if float(val).is_integer() else (1 if float(val * 10).is_integer() else 2)
            txt = f"{shown:.{dec}f}" + bars.get("unit", "")
            tx = M + int(wfull * p) + 18
            tw = d.textlength(txt, font=g.SB(46))
            if tx + tw > W - M - 8:  # no room right of the bar: draw inside it, in white
                d.text((M + int(wfull * p) - 18 - tw, by + 8), txt, font=g.SB(46), fill=(255, 255, 255))
            else:
                d.text((tx, by + 8), txt, font=g.SB(46), fill=g.BLACK)
        if p >= 0.98:
            d.text((M, by + 82), note, font=g.MR(20), fill=g.GREY)
    return img


def scene3(spec, f, n):
    img = base()
    d = ImageDraw.Draw(img)
    t = f / FPS
    st = spec["stat"]
    fade_text(img, (M, 190), st["label"].upper(), g.MM(26), t / 0.4)
    fade_text(img, (M, 240), st["value"], g.SB(120), (t - 0.2) / 0.6)
    fade_text(img, (M, 400), st["note"], g.SS(36), (t - 0.5) / 0.6)
    y = 500
    if t > 0.9:
        fade_text(img, (M, y), "WHAT TO WATCH", g.MM(24), (t - 0.9) / 0.4)
    y += 50
    for i, w in enumerate(spec["watch"]):
        fade_text(img, (M, y), "→  " + w, g.SS(38), (t - 1.1 - 0.25 * i) / 0.5)
        y += 60
    y += 30
    p = ease((t - 1.8) / 0.6)
    if p > 0:
        tk = lines(d, spec["takeaway"], g.SS(40), W - 2 * M - 56)
        bh = len(tk) * 54 + 50
        d.rectangle([M, y, M + int((W - 2 * M) * p), y + bh], fill=g.BLACK)
        if p > 0.95:
            yy = y + 25
            for ln in tk:
                d.text((M + 28, yy), ln, font=g.SS(40), fill=g.WHITE)
                yy += 54
        y += bh + 20
    if t > 2.2:
        d.text((M, y), spec.get("sources", ""), font=g.MR(20), fill=g.GREY)
    return img


def render(fn, spec, seconds, out):
    n = int(round(seconds * FPS))
    tmp = out + ".part.mp4"
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-profile:v", "high",
         "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", str(FPS), tmp],
        stdin=subprocess.PIPE)
    for f in range(n):
        proc.stdin.write(fn(spec, f, n).convert("RGB").tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise SystemExit("ffmpeg failed")
    os.replace(tmp, out)


def main():
    spec = json.load(open(sys.argv[1], encoding="utf-8"))
    out = sys.argv[2]
    if "--stills" in sys.argv:
        d = sys.argv[sys.argv.index("--stills") + 1]
        os.makedirs(d, exist_ok=True)
        for name, fn, sec in (("1", scene1, S1), ("2", scene2, S2), ("3", scene3, S3)):
            fn(spec, int(sec * FPS) - 1, 0).save(f"{d}/scene{name}.png")
        return
    work = out + "_parts"
    os.makedirs(work, exist_ok=True)
    parts = []
    for name, fn, sec in (("1", scene1, S1), ("2", scene2, S2), ("3", scene3, S3)):
        p = f"{work}/s{name}.mp4"
        render(fn, spec, sec, p)
        parts.append(p)
    with open(f"{work}/list.txt", "w") as fh:
        fh.writelines(f"file '{os.path.abspath(p)}'\n" for p in parts)
    tmp = out + ".part.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                    "-i", f"{work}/list.txt", "-c", "copy", "-movflags", "+faststart", tmp], check=True)
    if "--no-music" not in sys.argv:
        import wave
        import x_music
        wav = out + ".bed.wav"
        data = x_music.render(S1 + S2 + S3)
        with wave.open(wav, "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(x_music.SR)
            w.writeframes(data.tobytes())
        tmp2 = out + ".music.part.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp, "-i", wav, "-map", "0:v",
                        "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest",
                        "-movflags", "+faststart", tmp2], check=True)
        os.remove(tmp)
        os.remove(wav)
        tmp = tmp2
    os.replace(tmp, out)
    for p in parts:
        os.remove(p)
    os.remove(f"{work}/list.txt")
    os.rmdir(work)


if __name__ == "__main__":
    main()
