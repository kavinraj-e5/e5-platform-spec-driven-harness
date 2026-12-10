#!/usr/bin/env python3
"""Pre-process a meeting recording: the audio for the transcript, and only the screens worth seeing.

    python3 tools/meeting_video.py extract <video> <out-dir> [--per-minute 10]
    python3 tools/meeting_video.py frames  <out-dir> <mm:ss | hh:mm:ss> [--window 20]

`extract` writes:
    <out>/audio.ogg       16 kHz mono speech, for the transcript (about 10 MB an hour)
    <out>/frames/*.jpg    the DISTINCT screens, named by time: 00-14-30.jpg
    <out>/index.json      [{t, sec, file, change}], change = share of the screen that changed

The model reads the transcript. Images cost tokens only when it asks for the screen at a time
(`frames`), and then it gets the 1-3 distinct screens around that moment.

HOW SIMILAR FRAMES ARE DROPPED
------------------------------
Frames are sampled at --per-minute (default 10, every 6 s), then compared on a small
grayscale copy, in 8x8-pixel blocks. Four rules, each for a thing that changes but is not
new content:
  * noise: a pixel counts as changed only if it moved by more than 20 grey levels (video
    compression flicker stays below that)
  * the mouse pointer, a tooltip or a blinking caret: a group of touching changed blocks
    no bigger than SMALL_CLUSTER (about 96x96 px on a 1080p screen) is ignored. A pointer
    that moved shows up as two such groups, and both are ignored
  * webcam tiles, a clock, a speaker highlight: pixels that change in more than half of all
    frame pairs over the whole call are masked out ("live" regions)
  * camera view, scrolling, animation: a frame is kept only once the screen has SETTLED,
    which means it is the same as the next sample. A talking face never settles.
A frame is kept when it has settled and differs from the last frame kept. Comparing with
the last KEPT frame, not the previous sample, means a slow change still adds up and is kept.

Known limits: a screen shown for less than two samples (under 12 s at the default rate) can
be missed, so raise --per-minute for fast walkthroughs. A one-word edit is ignored, the same
as the pointer is.
"""
from __future__ import annotations
import argparse, json, re, shutil, subprocess, sys, tempfile
from pathlib import Path

import numpy as np
from PIL import Image

ANALYSIS_W = 480        # width of the copy frames are compared on
BLOCK = 8               # comparison block, in analysis pixels (32 px on a 1920 screen)
PIXEL_DELTA = 20        # grey levels: below this a pixel has not changed
BLOCK_FRAC = 0.15       # share of a block's pixels that must change for the block to count
SMALL_CLUSTER = 6       # touching changed blocks up to this size are a pointer or a tooltip
LIVE_FRAC = 0.5         # a pixel changing in more pairs than this is a live region
SAVE_WIDTH = 1024       # saved frames: code at this width is still readable, and an image
                        #   costs about half of a full-size one (measured 2026-11-28)


def ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        sys.exit("ffmpeg not found: run ./e5 setup (it installs imageio-ffmpeg) or install ffmpeg")


def _run(*args) -> subprocess.CompletedProcess:
    return subprocess.run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", *args],
                          capture_output=True, text=True)


def extract_audio(video: Path, out: Path) -> Path | None:
    dst = out / "audio.ogg"
    r = _run("-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libopus", "-b:a", "24k", str(dst))
    if r.returncode:
        dst = out / "audio.wav"
        r = _run("-i", str(video), "-vn", "-ac", "1", "-ar", "16000", str(dst))
    return None if r.returncode else dst


def sample_frames(video: Path, tmp: Path, per_minute: float) -> list[Path]:
    r = _run("-i", str(video), "-an", "-vf", f"fps={per_minute}/60", "-q:v", "3", str(tmp / "%06d.jpg"))
    if r.returncode:
        sys.exit(f"ffmpeg could not read {video}: {r.stderr.strip()[:300]}")
    return sorted(tmp.glob("*.jpg"))


def small(path: Path) -> np.ndarray:
    im = Image.open(path).convert("L")
    h = max(BLOCK, round(ANALYSIS_W * im.height / im.width / BLOCK) * BLOCK)
    return np.asarray(im.resize((ANALYSIS_W, h), Image.BOX), dtype=np.int16)


def live_mask(frames: list[np.ndarray]) -> np.ndarray:
    """Pixels that change in most frame pairs: webcam tiles, clocks. Grown by 2 px."""
    if len(frames) < 4:
        return np.zeros(frames[0].shape, bool) if frames else np.zeros((1, 1), bool)
    freq = np.mean([np.abs(a - b) > PIXEL_DELTA for a, b in zip(frames, frames[1:])], axis=0)
    m = freq > LIVE_FRAC
    grown = m.copy()
    for dy in (-2, -1, 0, 1, 2):
        for dx in (-2, -1, 0, 1, 2):
            grown |= np.roll(np.roll(m, dy, 0), dx, 1)
    return grown


def change(a: np.ndarray, b: np.ndarray, live: np.ndarray) -> float:
    """Share of the screen's blocks that changed, after dropping noise, live regions and
    pointer-sized groups. 0.0 means the same screen."""
    m = (np.abs(a - b) > PIXEL_DELTA) & ~live
    h, w = m.shape[0] // BLOCK, m.shape[1] // BLOCK
    blocks = m[:h * BLOCK, :w * BLOCK].reshape(h, BLOCK, w, BLOCK).mean(axis=(1, 3)) > BLOCK_FRAC
    seen, kept = np.zeros_like(blocks), 0
    for y, x in zip(*np.nonzero(blocks)):
        if seen[y, x]:
            continue
        stack, size = [(y, x)], 0
        seen[y, x] = True
        while stack:                      # flood-fill one group of touching blocks
            cy, cx = stack.pop(); size += 1
            for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                if 0 <= ny < h and 0 <= nx < w and blocks[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True; stack.append((ny, nx))
        if size > SMALL_CLUSTER:
            kept += size
    return kept / (h * w)


def distinct(frames: list[np.ndarray]) -> list[tuple[int, float]]:
    """(index, change from the last kept frame) for every frame worth keeping."""
    live = live_mask(frames)
    out, last = [], None
    for i, f in enumerate(frames):
        settled = i == len(frames) - 1 or change(f, frames[i + 1], live) == 0
        if not settled:
            continue
        c = 1.0 if last is None else change(frames[last], f, live)
        if c > 0:
            out.append((i, round(c, 3))); last = i
    return out


def content_box(path: Path) -> tuple[int, int, int, int] | None:
    """The shared screen inside a frame: the widest run of non-black columns, then the rows
    with content inside it. Google Meet puts the share on the left and the speaker tile on
    the right, separated by black. None for a black frame."""
    a = np.asarray(Image.open(path).convert("L"))
    def runs(profile):
        on = list(profile > 0.05) + [False]
        out, s = [], None
        for i, v in enumerate(on):
            if v and s is None: s = i
            if not v and s is not None: out.append((s, i)); s = None
        return out
    cols = runs((a > 24).mean(axis=0))
    if not cols:
        return None
    x0, x1 = max(cols, key=lambda r: r[1] - r[0])
    rows = runs((a[:, x0:x1] > 24).mean(axis=1))
    if not rows:
        return None
    return x0, rows[0][0], x1, rows[-1][1]


def common_box(boxes: list, w: int, h: int) -> tuple[int, int, int, int] | None:
    """The layout box most kept frames share (rounded to 8 px), or None if it is nearly the
    whole frame and cropping would save nothing."""
    from collections import Counter
    r = [tuple(8 * round(v / 8) for v in b) for b in boxes if b]
    if not r:
        return None
    box = Counter(r).most_common(1)[0][0]
    x0, y0, x1, y1 = max(0, box[0]), max(0, box[1]), min(w, box[2]), min(h, box[3])
    return None if (x1 - x0) * (y1 - y0) > 0.9 * w * h else (x0, y0, x1, y1)


_OCR = None


def ocr_lines(im: Image.Image) -> list[str] | None:
    """Text on the screen, or None when no OCR engine is installed (it is optional). Used
    only to label a screen and to spot Meet's own screens, never as the screen's content:
    measured on code, OCR drops and garbles lines, and the image at SAVE_WIDTH is accurate
    for about the same number of tokens."""
    global _OCR
    if _OCR is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _OCR = RapidOCR()
        except ImportError:
            _OCR = False
    if not _OCR:
        return None
    res, _ = _OCR(np.asarray(im))
    return [r[1] for r in (res or []) if r[2] > 0.6]


def _squash(t: str) -> str:
    return "".join(ch for ch in t.lower() if ch.isalnum())


def _is_meet_ui(lines: list[str]) -> bool:
    return any("youarepresenting" in _squash(l) for l in lines)


def _label(lines: list[str]) -> str:
    """A few words naming the screen: the address bar if there is one, else the longest of
    the first lines (usually the window or page title)."""
    for l in lines:
        if re.search(r"https?://|\.(net|com|dev|io|ai)/", l):
            return l.strip()[:120]
    head = sorted(lines[:15], key=len, reverse=True)
    return head[0].strip()[:120] if head else ""


def hms(sec: float) -> str:
    s = int(round(sec))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def extract(video: Path, out: Path, per_minute: float = 10) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    fdir = out / "frames"
    if fdir.exists():
        shutil.rmtree(fdir)
    fdir.mkdir()
    audio = extract_audio(video, out)
    step = 60 / per_minute
    with tempfile.TemporaryDirectory() as tmp:
        files = sample_frames(video, Path(tmp), per_minute)
        frames = [small(p) for p in files]
        keep = [(i, c, content_box(files[i])) for i, c in distinct(frames)]
        keep = [k for k in keep if k[2]]                       # a black frame shows nothing
        w, h = Image.open(files[0]).size if files else (0, 0)
        crop = common_box([b for _, _, b in keep], w, h)
        index = []
        for i, c, _ in keep:
            sec = i * step
            name = hms(sec).replace(":", "-") + ".jpg"
            im = Image.open(files[i]).convert("RGB")
            if crop:
                im = im.crop(crop)
            im.thumbnail((SAVE_WIDTH, SAVE_WIDTH))
            text = ocr_lines(im)
            if text is not None and _is_meet_ui(text):
                continue                                   # Meet's own "You are presenting" screen
            im.save(fdir / name, quality=85)
            entry = {"t": hms(sec), "sec": round(sec, 1), "file": f"frames/{name}", "change": c}
            if text is not None:
                entry["label"] = _label(text)
            index.append(entry)
    (out / "index.json").write_text(json.dumps(index, indent=1))
    return {"sampled": len(files), "kept": len(index), "crop": crop, "audio": audio.name if audio else None,
            "minutes": round(len(files) * step / 60, 1)}


def parse_t(t: str) -> float:
    parts = [float(p) for p in t.split(":")]
    sec = 0.0
    for p in parts:
        sec = sec * 60 + p
    return sec


def around(out: Path, t: str, window: float = 20) -> list[dict]:
    """The screen showing at time t (the last kept frame at or before it), plus any new
    screen in the next `window` seconds: people speak a little before or after a click."""
    index = json.loads((out / "index.json").read_text())
    sec = parse_t(t)
    before = [e for e in index if e["sec"] <= sec]
    after = [e for e in index if sec < e["sec"] <= sec + window]
    return (before[-1:] + after)[:3]


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract"); e.add_argument("video"); e.add_argument("out")
    e.add_argument("--per-minute", type=float, default=10)
    f = sub.add_parser("frames"); f.add_argument("out"); f.add_argument("t")
    f.add_argument("--window", type=float, default=20)
    a = ap.parse_args()
    if a.cmd == "extract":
        print(json.dumps(extract(Path(a.video), Path(a.out), a.per_minute), indent=1))
    else:
        for e_ in around(Path(a.out), a.t, a.window):
            print(f"{e_['t']}  {Path(a.out) / e_['file']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
