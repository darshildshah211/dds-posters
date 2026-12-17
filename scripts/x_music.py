"""Generate an original, royalty-free background track (calm, corporate lo-fi) as a WAV.

    python3 scripts/x_music.py OUT.wav [SECONDS] [SEED]

Everything is synthesised here (numpy only), so there are no copyright or licence issues.
96 BPM, chords Am - F - C - G, soft pad, pluck arpeggio, light kick and hat, gentle fades.
"""
import sys
import wave

import numpy as np

SR = 44100


def note(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def env(n, a=0.01, r=0.3):
    e = np.ones(n)
    na, nr = int(a * SR), int(r * SR)
    if na:
        e[:na] = np.linspace(0, 1, na)
    if nr and nr < n:
        e[-nr:] *= np.linspace(1, 0, nr)
    return e


def lowpass(x, cutoff):
    # one-pole low-pass, applied twice for a softer slope
    a = np.exp(-2 * np.pi * cutoff / SR)
    for _ in range(2):
        y = np.empty_like(x)
        acc = 0.0
        for i, v in enumerate(x):
            acc = (1 - a) * v + a * acc
            y[i] = acc
        x = y
    return x


def render(seconds=10.0, seed=7):
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    out = np.zeros(n)
    beat = 60 / 96
    bar = 4 * beat
    chords = [[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]]  # Am F C G
    t_bar = np.arange(int(bar * SR)) / SR
    pad_bar = []
    for ch in chords:
        w = np.zeros_like(t_bar)
        for m in ch:
            f = note(m)
            w += 0.5 * np.sin(2 * np.pi * f * t_bar) + 0.18 * np.sin(2 * np.pi * 2 * f * t_bar)
            w += 0.12 * np.sin(2 * np.pi * (f * 1.003) * t_bar)  # slight detune for warmth
        pad_bar.append(w * env(len(w), 0.35, 0.45))
    i = 0
    k = 0
    while i < n:
        seg = pad_bar[k % 4]
        m = min(len(seg), n - i)
        out[i:i + m] += 0.10 * seg[:m]
        # pluck arpeggio, 8th notes
        ch = chords[k % 4]
        arp = [ch[0] + 12, ch[1] + 12, ch[2] + 12, ch[1] + 12] * 2
        for j, mnote in enumerate(arp):
            s = i + int(j * beat / 2 * SR)
            ln = int(0.45 * SR)
            if s >= n:
                break
            tt = np.arange(min(ln, n - s)) / SR
            f = note(mnote)
            pl = (np.sin(2 * np.pi * f * tt) + 0.3 * np.sin(2 * np.pi * 2 * f * tt)) * np.exp(-tt * 7)
            out[s:s + len(tt)] += 0.07 * pl
        # drums
        for b in range(4):
            s = i + int(b * beat * SR)
            if s >= n:
                break
            if b in (0, 2):
                ln = min(int(0.25 * SR), n - s)
                tt = np.arange(ln) / SR
                f = 50 + 70 * np.exp(-tt * 30)
                out[s:s + ln] += 0.22 * np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tt * 14)
            for h in (0, 0.5):
                hs = s + int(h * beat * SR)
                ln = min(int(0.05 * SR), n - hs)
                if ln > 0:
                    out[hs:hs + ln] += 0.025 * rng.standard_normal(ln) * np.exp(-np.arange(ln) / SR * 80)
        # bass, root note per bar
        ln = min(int(bar * SR), n - i)
        tt = np.arange(ln) / SR
        out[i:i + ln] += 0.12 * np.sin(2 * np.pi * note(chords[k % 4][0] - 24) * tt) * env(ln, 0.02, 0.3)
        i += int(bar * SR)
        k += 1
    out = lowpass(out, 5000)
    fade_in, fade_out = int(0.6 * SR), int(1.2 * SR)
    out[:fade_in] *= np.linspace(0, 1, fade_in)
    out[-fade_out:] *= np.linspace(1, 0, fade_out)
    out /= max(1e-9, np.abs(out).max())
    out *= 0.5  # leave headroom; it is a background bed
    st = np.stack([out, np.roll(out, int(0.012 * SR)) * 0.96], axis=1)  # gentle stereo width
    return (st * 32767).astype(np.int16)


def main():
    path = sys.argv[1]
    secs = float(sys.argv[2]) if len(sys.argv) > 2 else 10.0
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 7
    data = render(secs, seed)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())


if __name__ == "__main__":
    main()
