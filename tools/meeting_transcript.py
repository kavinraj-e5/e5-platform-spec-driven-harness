#!/usr/bin/env python3
"""Meeting audio -> an English transcript in the fewest tokens that keep every word said.

    python3 tools/meeting_transcript.py transcribe <audio> <out.jsonl> [--language ta]
    python3 tools/meeting_transcript.py text <out.jsonl> > transcript.md

`transcribe` runs Whisper large-v3 locally (faster-whisper, CPU). Nothing leaves the machine.
Speech that is not English is TRANSLATED to English in the same pass. Measured 2026-11-28 on
a 61-minute Tamil-English call: smaller models fail on it (`small` invents English, `medium`
returns nothing, `large-v3-turbo` mixes Tamil script into the output), and large-v3 translate
gave clean English at about real time on 4 CPU cores.

`text` writes the transcript the model reads: one `[mm:ss]` per paragraph of about 30 s, and
consecutive repeated lines (a known Whisper failure) dropped. On the same call that is 38%
fewer tokens than one timestamped line per segment, with the same words.
"""
from __future__ import annotations
import argparse, json, sys, time
from pathlib import Path

# Words the platform uses. Whisper spells unfamiliar terms better when it has seen them.
VOCAB = ("dry run, deployment, safe deployment, hard deployment, interface, workflow-ops, "
         "workflow manager, replicas, app status, contract, request, response, error, GraphQL, "
         "JSON, DSS, CDS, fb worker, pause, scale down, shared credential count")
PARAGRAPH_SEC = 30


def transcribe(audio: Path, out: Path, language: str | None = None, model: str = "large-v3") -> dict:
    from faster_whisper import WhisperModel, decode_audio
    t = time.time()
    # Resume: a long call on a small machine can be killed part-way. Keep the lines already
    # written and continue from the last one. (clip_timestamps would turn VAD off, so slice.)
    done = [json.loads(l) for l in out.read_text().splitlines() if l.strip()] if out.exists() else []
    offset = done[-1]["end"] if done else 0.0
    wav = decode_audio(str(audio))[int(offset * 16000):]
    m = WhisperModel(model, device="cpu", compute_type="int8")
    if language is None:
        # transcribe() detects the language from the first 30 s of speech before decoding
        # anything; the segments are a lazy generator, so this costs only the detection
        language = m.transcribe(wav, vad_filter=True)[1].language
    task = "transcribe" if language == "en" else "translate"
    segs, info = m.transcribe(wav, language=language, task=task, vad_filter=True,
                              beam_size=1, initial_prompt=VOCAB)
    n = 0
    with out.open("a") as f:
        for s in segs:
            f.write(json.dumps({"start": round(s.start + offset, 1), "end": round(s.end + offset, 1),
                                "text": s.text.strip()}) + "\n")
            f.flush(); n += 1
    return {"language": language, "task": task, "segments": len(done) + n, "resumed_at": offset,
            "audio_sec": round(info.duration + offset), "wall_sec": round(time.time() - t)}


def _mmss(sec: float) -> str:
    s = int(sec)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"


def text(jsonl: Path) -> str:
    rows = [json.loads(l) for l in jsonl.read_text().splitlines() if l.strip()]
    out, cur, t0, prev = [], [], None, None
    for r in rows:
        if not r["text"] or r["text"] == prev:
            continue
        prev = r["text"]
        if t0 is None:
            t0 = r["start"]
        cur.append(r["text"])
        if r["end"] - t0 >= PARAGRAPH_SEC:
            out.append(f"[{_mmss(t0)}] " + " ".join(cur)); cur, t0 = [], None
    if cur:
        out.append(f"[{_mmss(t0)}] " + " ".join(cur))
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("transcribe"); t.add_argument("audio"); t.add_argument("out")
    t.add_argument("--language"); t.add_argument("--model", default="large-v3")
    x = sub.add_parser("text"); x.add_argument("jsonl")
    a = ap.parse_args()
    if a.cmd == "transcribe":
        print(json.dumps(transcribe(Path(a.audio), Path(a.out), a.language, a.model)))
    else:
        sys.stdout.write(text(Path(a.jsonl)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
