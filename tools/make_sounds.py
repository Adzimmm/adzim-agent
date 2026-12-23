#!/usr/bin/env python3
"""Makes the Agent's three sounds, brain/sounds/{done,failed,question}.wav, and their .attribution files.

Our own work: every sample is computed here (sine partials with a soft start and a ringing end), nothing is sampled or
taken from anywhere, and the same script always writes the same bytes. Run it with no arguments."""
import math, struct, wave
from pathlib import Path

RATE = 44100
PEAK = 0.22      # of full scale: quiet, and far from clipping
OUT = Path(__file__).resolve().parent.parent / "brain" / "sounds"

# each note: when it starts (s), how high it is (Hz), how long it rings (s), how loud it is beside the others
SOUNDS = {
    "done": ("two bell notes going up: the work is finished", 0.75, [(0.00, 659.26, 0.30, 0.8), (0.13, 987.77, 0.55, 1.0)]),
    "failed": ("two low, soft notes going down: something went wrong", 0.80, [(0.00, 311.13, 0.30, 1.0), (0.18, 233.08, 0.55, 1.0)]),
    "question": ("three light notes, the last one left hanging: the Agent asks something", 0.80,
                 [(0.00, 587.33, 0.20, 0.8), (0.11, 587.33, 0.20, 0.7), (0.24, 880.00, 0.50, 1.0)]),
}
PARTIALS = [(1, 1.0, 1.0), (2, 0.28, 0.6), (3, 0.10, 0.4)]   # the multiple, its level, how long it rings beside the first


def note(t, hz, ring):
    """one note `t` seconds after it starts"""
    if t < 0: return 0.0
    start = 0.5 - 0.5 * math.cos(math.pi * min(t / 0.012, 1.0))   # no click
    return start * sum(level * math.exp(-5.0 * t / (ring * life)) * math.sin(2 * math.pi * hz * k * t) for k, level, life in PARTIALS)


def samples(length, notes):
    n = round(length * RATE)
    s = [sum(loud * note(i / RATE - at, hz, ring) for at, hz, ring, loud in notes) for i in range(n)]
    fade = round(0.06 * RATE)
    s = [v * min(1.0, (n - 1 - i) / fade) for i, v in enumerate(s)]
    top = max(abs(v) for v in s)
    return [round(v / top * PEAK * 32767) for v in s]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (what, length, notes) in SOUNDS.items():
        pcm = samples(length, notes)
        with wave.open(str(OUT / f"{name}.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
            w.writeframes(struct.pack(f"<{len(pcm)}h", *pcm))
        (OUT / f"{name}.wav.attribution").write_text(
            f"asset:        {name}.wav\n"
            f"title:        The Agent's \"{name}\" sound: {what}\n"
            "author:       Adzim (AI Suite), made with Claude Code\n"
            "source:       Original work: computed by tools/make_sounds.py in this repository; no recording or sample was used\n"
            "license:      MIT OR Apache-2.0\n"
            "added:        2026-12-23\n", encoding="utf-8", newline="\n")
        print(name, len(pcm) / RATE, "s")


if __name__ == "__main__":
    main()
