"""Subtitles from the voiceover: `output/<id>/<id>.srt`, and the captions a video
burns in when its format is listed in `subtitles.burn_in`.

Each voiceover line (its written `text`, not the `spoken` form) is cut into captions
of at most `subtitles.max_chars` characters, at a sentence or clause end where one is
near, else between words. A line's time (from audio/<id>/timing.json) is shared out
over its captions by their length in characters.
"""

from __future__ import annotations

import math
import re

DEFAULTS = {
    "max_chars": 84,        # one caption: two lines of about 42 characters
    "max_chars_vertical": 56,  # burned into a vertical video: two lines of about 28
    "line_chars": 42,       # SRT line length
    "burn_in": ["vertical"],
}

_BREAK_AFTER = re.compile(r"[.!?;:,]$")


def settings(config: dict) -> dict:
    return {**DEFAULTS, **(config.get("subtitles") or {})}


def burn_in(config: dict, fmt: str) -> bool:
    return fmt in (settings(config)["burn_in"] or [])


def max_chars(config: dict, fmt: str = "landscape") -> int:
    st = settings(config)
    return int(st["max_chars_vertical"] if fmt == "vertical" else st["max_chars"])


def split_text(text: str, max_chars: int) -> list[str]:
    """Cut one line of text into the fewest captions of at most `max_chars` (a single
    longer word stays whole), of about equal length, preferring to cut after
    punctuation, so no caption is left with one stray word."""
    words = text.split()
    if len(" ".join(words)) <= max_chars:
        return [" ".join(words)] if words else []
    n = min(len(words), math.ceil(len(" ".join(words)) / max_chars))
    while True:
        parts = _balanced(words, n, max_chars)
        if all(len(p) <= max_chars or " " not in p for p in parts) or n >= len(words):
            return parts
        n += 1


def _balanced(words: list[str], n: int, max_chars: int) -> list[str]:
    parts: list[str] = []
    rest = words
    for left in range(n, 1, -1):
        target = len(" ".join(rest)) / left
        best_k, best_cost = 1, None
        for k in range(1, len(rest) - left + 2):
            head = " ".join(rest[:k])
            if len(head) > max_chars and k > 1:
                break
            cost = abs(len(head) - target) - (max_chars * 0.15 if _BREAK_AFTER.search(rest[k - 1]) else 0)
            if best_cost is None or cost < best_cost:
                best_k, best_cost = k, cost
        parts.append(" ".join(rest[:best_k]))
        rest = rest[best_k:]
    if rest:
        parts.append(" ".join(rest))
    return parts


def cues(doc: dict, timing: dict, max_chars: int = DEFAULTS["max_chars"]) -> list[tuple[float, float, str]]:
    """(start s, end s, text) for every caption, in order."""
    out: list[tuple[float, float, str]] = []
    for scene, tscene in zip(doc["scenes"], timing["scenes"]):
        tlines = tscene.get("lines")
        if not tlines or len(tlines) != len(scene["voiceover"]):
            # No per-line times: share the scene's time out by the lines' length.
            sizes = [max(1, len(v["text"])) for v in scene["voiceover"]]
            t, tlines = float(tscene["start_s"]), []
            for size in sizes:
                d = float(tscene["duration_s"]) * size / sum(sizes)
                tlines.append({"start_s": t, "duration_s": d})
                t += d
        for line, tline in zip(scene["voiceover"], tlines):
            parts = split_text(line["text"], max_chars)
            if not parts:
                continue
            start = float(tline["start_s"])
            dur = float(tline["duration_s"])
            total = sum(len(p) for p in parts)
            t = start
            for k, part in enumerate(parts):
                end = start + dur if k == len(parts) - 1 else t + dur * len(part) / total
                out.append((round(t, 3), round(end, 3), part))
                t = end
    return out


def wrap(text: str, line_chars: int) -> list[str]:
    """Two balanced lines when the caption is longer than one line."""
    if len(text) <= line_chars:
        return [text]
    words = text.split()
    best, best_cost = [text], None
    for k in range(1, len(words)):
        a, b = " ".join(words[:k]), " ".join(words[k:])
        cost = max(len(a), len(b))
        if best_cost is None or cost < best_cost:
            best, best_cost = [a, b], cost
    return best


def _stamp(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def srt(items: list[tuple[float, float, str]], line_chars: int = DEFAULTS["line_chars"]) -> str:
    blocks = []
    for n, (a, b, text) in enumerate(items, 1):
        blocks.append(f"{n}\n{_stamp(a)} --> {_stamp(b)}\n" + "\n".join(wrap(text, line_chars)))
    return "\n\n".join(blocks) + "\n"


def caption_props(items: list[tuple[float, float, str]], fps: int, total_frames: int) -> list[dict]:
    """Captions for the Remotion props: frames from the start of the video."""
    out = []
    for a, b, text in items:
        start = int(a * fps + 0.5)
        end = min(total_frames, int(b * fps + 0.5))
        if end > start:
            out.append({"from": start, "durationInFrames": end - start, "text": text})
    return out
