"""meeting_video keeps each distinct screen once, and nothing that is only a pointer, a webcam
tile, noise or a camera view. Checked on a synthetic 3-minute recording."""
import json, subprocess, sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("PIL")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import meeting_video as MV

W, H = 1280, 720


def _ffmpeg():
    try:
        return MV.ffmpeg()
    except SystemExit:
        pytest.skip("no ffmpeg (run ./e5 setup)")


def _slide(seed, extra_line=False):
    rng = np.random.default_rng(seed)
    img = np.full((H, W, 3), 245, np.uint8)
    img[:70] = (30, 60, 140)                                   # title bar
    for k in range(12):                                         # "text lines"
        y = 110 + k * 45; x0 = 60 + int(rng.integers(0, 60))
        img[y:y + 14, x0:x0 + int(rng.integers(300, 1000))] = 40
    if extra_line:                                              # someone types a new line
        img[660:676, 60:560] = 40
    return img


def _recording(path: Path):
    rng = np.random.default_rng(0)
    slides = {"A": _slide(1), "B": _slide(2), "B+": _slide(2, extra_line=True)}
    frames = []
    for sec in range(180):                                      # 1 frame per second
        if sec < 30:                                            # camera only: a moving face
            img = np.full((H, W, 3), 90, np.uint8)
            cx = 540 + (sec * 37) % 200; img[200:520, cx - 140:cx + 140] = 150 + (sec * 23) % 90
        else:
            img = slides["A" if sec < 90 else "B" if sec < 150 else "B+"].copy()
            px, py = 100 + sec * 6 % 1000, 150 + sec * 11 % 450  # the mouse pointer wanders
            img[py:py + 20, px:px + 13] = 0
        img[560:700, 1060:1260] = rng.integers(0, 255, (140, 200, 3), dtype=np.uint8)  # webcam tile
        noise = rng.integers(-6, 7, img.shape)                  # compression flicker
        frames.append(np.clip(img.astype(np.int16) + noise, 0, 255).astype(np.uint8))
    cmd = [_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", "1", "-i", "-",
           "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=16000", "-shortest",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "10", str(path)]
    subprocess.run(cmd, input=b"".join(f.tobytes() for f in frames), check=True)


@pytest.fixture(scope="module")
def extracted(tmp_path_factory):
    d = tmp_path_factory.mktemp("meet")
    _recording(d / "call.mp4")
    summary = MV.extract(d / "call.mp4", d / "out")
    return d / "out", summary


def test_keeps_each_distinct_screen_once(extracted):
    out, summary = extracted
    index = json.loads((out / "index.json").read_text())
    assert summary["sampled"] == 30
    # slide A from 0:30, slide B from 1:30, the typed line from 2:30. No camera frame, and
    # no duplicate for the pointer, the webcam tile or the noise.
    assert [e["t"] for e in index] == ["00:00:30", "00:01:30", "00:02:30"], index
    assert all((out / e["file"]).is_file() for e in index)
    assert summary["audio"] in ("audio.ogg", "audio.wav") and (out / summary["audio"]).stat().st_size > 0


def test_frames_around_a_time(extracted):
    out, _ = extracted
    assert [e["t"] for e in MV.around(out, "1:45")] == ["00:01:30"]          # the screen showing
    assert [e["t"] for e in MV.around(out, "1:20")] == ["00:00:30", "00:01:30"]  # and the one just after
    assert MV.around(out, "0:10") == [] or MV.around(out, "0:10")[0]["t"] == "00:00:30"


def test_meet_ui_and_labels():
    assert MV._is_meet_ui(["Stop presenting", "You arepresenting", "Share just a tab"])
    assert not MV._is_meet_ui(["sample_test.json", "\"changed\": true"])
    assert MV._label(["Meet - Dry Run", "https://element5.atlassian.net/wiki/x", "Edit"]) == "https://element5.atlassian.net/wiki/x"


def test_transcript_text_merges_and_drops_repeats(tmp_path):
    import meeting_transcript as MT
    rows = [(0, 4, "We need a dry run."), (4, 8, "We need a dry run."), (8, 31, "It shows replicas."),
            (31, 40, "Next point.")]
    f = tmp_path / "t.jsonl"
    f.write_text("\n".join(json.dumps({"start": a, "end": b, "text": t}) for a, b, t in rows))
    assert MT.text(f) == "[00:00] We need a dry run. It shows replicas.\n[00:31] Next point.\n"


def test_a_pointer_alone_is_not_a_change():
    a = np.full((270, 480), 200, np.int16)
    b = a.copy(); b[100:105, 50:54] = 0; b[200:205, 300:304] = 0       # pointer, two places
    none = np.zeros(a.shape, bool)
    assert MV.change(a, b, none) == 0
    c = a.copy(); c[100:110, 40:300] = 0                                 # a new line of text
    assert MV.change(a, c, none) > 0
