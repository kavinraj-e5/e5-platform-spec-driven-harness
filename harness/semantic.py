"""Optional embedding tier for search: a small local model on CPU, vectors in the graph file.

    python3 -m harness.semantic build      embed every search row (about ten minutes on 4 cores)

Needs `onnxruntime`, `tokenizers`, `numpy` and the model (BAAI/bge-small-en-v1.5, 130 MB,
fetched once by huggingface_hub). Nothing leaves the machine. When the `vec` table is absent,
search is lexical only. Results are pointers either way: similarity is never a fact.
"""
from __future__ import annotations
import functools, hashlib, os, sys
from .store import Store

MODEL = "BAAI/bge-small-en-v1.5"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
TOKENS = 256


def installed() -> bool:
    """The optional libraries of tools/requirements-search.txt are importable."""
    import importlib.util
    return all(importlib.util.find_spec(m) for m in ("onnxruntime", "tokenizers", "numpy", "huggingface_hub"))


def available(store: Store) -> bool:
    """The vectors exist and so do the libraries that embed a query. Otherwise search stays lexical."""
    return installed() and bool(store.db.execute("select 1 from sqlite_master where name='vec'").fetchone())


@functools.lru_cache(maxsize=1)
def _model():
    import onnxruntime as ort
    from tokenizers import Tokenizer
    from huggingface_hub import hf_hub_download
    tok = Tokenizer.from_file(hf_hub_download(MODEL, "tokenizer.json"))
    tok.enable_truncation(TOKENS)
    tok.enable_padding()
    return tok, ort.InferenceSession(hf_hub_download(MODEL, "onnx/model.onnx"), providers=["CPUExecutionProvider"])


def embed(texts: list[str]):
    import numpy as np
    tok, sess = _model()
    enc = tok.encode_batch(texts)
    ids = np.array([e.ids for e in enc], dtype=np.int64)
    mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
    out = sess.run(None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)})[0][:, 0]
    return (out / np.linalg.norm(out, axis=1, keepdims=True)).astype(np.float32)      # CLS, normalised


def _text(title: str, split: str, body: str) -> str:
    # the split identifiers come first: they are the words a request would use
    return f"{title}\n{split[:400]}\n{body[:1200]}"


def _key(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def build(store: Store, log=print) -> int:
    """Embed the search rows that have no vector yet. Vectors are keyed by the text they were
    made from, so an unchanged row is never embedded twice and a rebuilt index keeps them."""
    import numpy as np
    db = store.db
    db.execute("create table if not exists vec(key text primary key, v blob not null)")
    have = {r[0] for r in db.execute("select key from vec")}
    texts = {_key(t): t for t in (_text(r[0], r[1], r[2]) for r in db.execute("select title, split, body from fts"))}
    todo = sorted((t for k, t in texts.items() if k not in have), key=len)       # similar lengths together
    for i in range(0, len(todo), 32):
        part = todo[i:i + 32]
        with db:
            db.executemany("insert or replace into vec values(?,?)",
                           [(_key(t), v.astype(np.float16).tobytes()) for t, v in zip(part, embed(part))])
        if i % 1600 == 0:
            log(f"  embedded {i}/{len(todo)}")
    with db:
        db.executemany("delete from vec where key=?", [(k,) for k in have - set(texts)])
    return len(todo)


@functools.lru_cache(maxsize=2)
def _matrix(path: str, stamp: float):
    import numpy as np, sqlite3
    db = sqlite3.connect(path)
    vecs = dict(db.execute("select key, v from vec"))
    ids, rows = [], []
    for rowid, title, split, body in db.execute("select rowid, title, split, body from fts"):
        v = vecs.get(_key(_text(title, split, body)))
        if v is not None:
            ids.append(rowid); rows.append(np.frombuffer(v, dtype=np.float16))
    return np.array(ids), np.stack(rows).astype(np.float32)


def rank(store: Store, query: str, kinds, limit: int, lexical: list[dict] | None) -> list[dict]:
    """Nearest rows by cosine; with `lexical`, the two lists fused by reciprocal rank."""
    import numpy as np
    ids, mat = _matrix(str(store.path), os.path.getmtime(store.path))
    sims = mat @ embed([QUERY_PREFIX + query])[0]
    order = np.argsort(-sims)[: limit * (6 if kinds else 3)]
    sem = [int(ids[i]) for i in order]
    score: dict[int, float] = {}
    for lst in ([h["rowid"] for h in lexical] if lexical is not None else []), sem:
        for r, rowid in enumerate(lst):
            score[rowid] = score.get(rowid, 0) + 1 / (60 + r)
    known = {h["rowid"]: h for h in lexical or []}
    out = []
    for rowid in sorted(score, key=score.get, reverse=True):
        h = known.get(rowid)
        if not h:
            r = store.db.execute("select rowid, kind, component, repo, at, ref, title, substr(body,1,200) snip from fts "
                                 "where rowid=?", (rowid,)).fetchone()
            h = dict(zip(("rowid", "kind", "component", "repo", "at", "ref", "title", "snip"), r))
        if kinds and h["kind"] not in kinds:
            continue
        out.append({**h, "score": -score[rowid]})
        if len(out) >= limit:
            break
    return out


if __name__ == "__main__":
    from . import repo as R
    if sys.argv[1:] == ["build"]:
        print(build(Store(R.DB)), "rows embedded")
