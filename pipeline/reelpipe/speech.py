"""Speech: transcripts, optional local transcription, and word timing by forced alignment.

A voice line in a plan is a span of a voice source (a long sermon recording or a clip's own
audio) with its exact words. Captions need each word's time, so the pipeline aligns the
known text to the audio with pocketsphinx (``pip install reelpipe[align]``). Without it,
word times are spread across the span by syllable count and flagged as approximate.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from .media import load_audio

CONNECTORS = {"a", "an", "the", "of", "and", "or", "for", "to", "in", "on", "at", "is", "are", "was", "has", "with",
              "by", "as", "but", "so", "it", "be", "that", "this", "from", "into", "will"}


def _ts(s: str) -> float:
    s = s.strip().replace(",", ".")
    parts = [float(p) for p in s.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0.0)
    h, m, sec = parts
    return h * 3600 + m * 60 + sec


def parse_srt(text: str) -> list[dict]:
    segs = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [l for l in block.splitlines() if l.strip()]
        for i, l in enumerate(lines):
            m = re.match(r"\s*([\d:,\.]+)\s*-->\s*([\d:,\.]+)", l)
            if m:
                segs.append({"start": round(_ts(m.group(1)), 3), "end": round(_ts(m.group(2)), 3),
                             "text": " ".join(lines[i + 1:]).strip()})
                break
    return segs


def parse_timestamped_txt(text: str) -> list[dict]:
    """Lines like ``[0:01:23] text`` or ``00:01:23 text``; each runs until the next stamp."""
    segs = []
    for line in text.splitlines():
        m = re.match(r"\s*\[?((?:\d+:)?\d{1,2}:\d{2}(?:[\.,]\d+)?)\]?\s*[-–:]?\s*(.+)", line)
        if m:
            segs.append({"start": round(_ts(m.group(1)), 3), "text": m.group(2).strip()})
    for a, b in zip(segs, segs[1:]):
        a["end"] = b["start"]
    if segs:
        segs[-1]["end"] = segs[-1]["start"] + 30
    return segs


def load_transcript(path: Path) -> list[dict]:
    text = path.read_text(errors="replace")
    if path.suffix.lower() == ".srt" or "-->" in text:
        return parse_srt(text)
    if path.suffix.lower() == ".json":
        import json
        data = json.loads(text)
        return data.get("segments", data)
    return parse_timestamped_txt(text)


def transcribe(audio: Path, model="small") -> list[dict]:
    """Local speech-to-text with faster-whisper (optional dependency)."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as e:
        raise RuntimeError("install reelpipe[transcribe] or supply a transcript (.srt/.txt)") from e
    m = WhisperModel(model, device="cpu", compute_type="int8")
    segs, _ = m.transcribe(str(audio), vad_filter=True)
    return [{"start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip()} for s in segs]


def words_of(text: str) -> list[str]:
    return [w for w in re.sub(r"[^A-Za-z0-9'’\-\s]", " ", text).replace("’", "'").split() if w.strip("-")]


def _norm(w: str) -> str:
    return re.sub(r"[^a-z']", "", w.lower())


def _syllables(w: str) -> int:
    return max(1, len(re.findall(r"[aeiouy]+", w.lower())))


def align(audio: Path, start: float, end: float, text: str) -> tuple[list[dict], bool]:
    """Word timings (absolute seconds in ``audio``) for ``text`` spoken in [start, end].

    Returns (words, exact). ``exact`` is False when the approximate fallback was used.
    """
    words = words_of(text)
    try:
        from pocketsphinx import Decoder
        x = load_audio(audio, 16000, start=start, dur=end - start)
        raw = (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()
        d = Decoder(samprate=16000, bestpath=False)
        d.set_align_text(" ".join(_norm(w) for w in words if _norm(w)))
        d.start_utt(); d.process_raw(raw, full_utt=True); d.end_utt()
        segs = [(re.sub(r"\(\d+\)$", "", s.word), s.start_frame / 100, (s.end_frame + 1) / 100) for s in (d.seg() or [])]
        segs = [s for s in segs if s[0] not in ("<s>", "</s>", "<sil>", "[NOISE]", "(NULL)")]
        out, j = [], 0
        for w in words:
            n = _norm(w)
            while j < len(segs) and segs[j][0] != n:
                j += 1
            if j >= len(segs):
                raise ValueError("alignment incomplete")
            out.append({"w": w, "t": round(start + segs[j][1], 3), "end": round(start + segs[j][2], 3)}); j += 1
        return out, True
    except Exception:
        total = sum(_syllables(w) for w in words) or 1
        t, out = start, []
        span = (end - start) * 0.92
        for w in words:
            d = span * _syllables(w) / total
            out.append({"w": w, "t": round(t, 3), "end": round(t + d, 3)}); t += d
        return out, False


def chunk_words(words: list[dict], emphasis: set[str], max_words=5) -> list[dict]:
    """Group words into caption chunks (break on punctuation, long pauses or ``max_words``)."""
    chunks, cur = [], []
    for i, w in enumerate(words):
        n = _norm(w["w"])
        style = "key" if n in emphasis else ("italic" if n in CONNECTORS else "normal")
        cur.append({**w, "style": style})
        pause = i + 1 < len(words) and words[i + 1]["t"] - w["end"] > 0.45
        full = len(cur) >= max_words and n not in CONNECTORS     # never end a chunk on "of", "the", ...
        if w["w"][-1:] in ".,!?;:" or pause or full or len(cur) >= max_words + 3:
            chunks.append(cur); cur = []
    if cur:
        chunks.append(cur)
    out = []
    for k, ch in enumerate(chunks):
        t0 = ch[0]["t"] - 0.06
        t1 = chunks[k + 1][0]["t"] - 0.06 if k + 1 < len(chunks) else min(ch[-1]["end"], ch[-1]["t"] + 0.7) + 0.6
        out.append({"t0": round(t0, 3), "t1": round(t1, 3), "words": ch})
    return out
