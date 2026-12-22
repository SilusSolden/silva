"""A bigger seeing brain: CLIP, a neural network that knows what pictures and words have in common.

Her other eye models each know a fixed list (80 kinds of objects, 1,000 kinds of things). CLIP compares a picture
with ANY words, so she can tell what you're holding or pointing at out of the ~32,000 kinds of things she knows the
names of (silva/knowledge/items.py), plus everything you've taught her, even in the mirror. It only runs when
something needs a name (you point at it, or hold it up), so it barely uses the processor, and never the graphics card.

Install (about 150 MB, once): say "install your bigger vision brain". The files go in ~/.silva/models/clip/:
  vision_model_quantized.onnx, text_model_quantized.onnx (CLIP ViT-B/32, 8-bit, from Hugging Face: Xenova/clip-vit-base-patch32)
The word list for its tokenizer (clip_bpe.txt.gz, from OpenAI's CLIP, MIT licence) comes with Silva.
The names of things are turned into CLIP's "word fingerprints" once, slowly in the background, and kept in
~/.silva/models/clip/names_*.npy.
"""

from __future__ import annotations

import gzip
import hashlib
import html
import json
import os
import re
import threading
import time
from functools import lru_cache
from pathlib import Path

import numpy as np

HOME = Path(os.environ.get("SILVA_HOME") or (Path.home() / ".silva"))
DIR = HOME / "models" / "clip"
BASE = "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/main/"
FILES = {"vision_model_quantized.onnx": BASE + "onnx/vision_model_quantized.onnx",
         "text_model_quantized.onnx": BASE + "onnx/text_model_quantized.onnx"}
BPE = Path(__file__).with_name("clip_bpe.txt.gz")
STATUS = DIR / "status.json"
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)


def installed() -> bool:
    return all((DIR / name).is_file() and (DIR / name).stat().st_size > 1_000_000 for name in FILES) and BPE.is_file()


def _status(**data) -> None:
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        STATUS.write_text(json.dumps(dict(data, t=time.time())), encoding="utf-8")
    except OSError:
        pass


def status() -> dict:
    try:
        return json.loads(STATUS.read_text(encoding="utf-8"))
    except Exception:
        return {}


def install(progress=None) -> bool:
    """Download the two model files (resumes nothing, retries once). progress(percent) is called as it goes."""
    import urllib.request

    DIR.mkdir(parents=True, exist_ok=True)
    total_done = 0
    sizes = {}
    for name, url in FILES.items():
        target = DIR / name
        if target.is_file() and target.stat().st_size > 1_000_000:
            continue
        tmp = target.with_name(name + ".part")
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Silva"})
                with urllib.request.urlopen(req, timeout=60) as resp, tmp.open("wb") as out:
                    size = int(resp.headers.get("Content-Length") or 0)
                    sizes[name] = size
                    got = 0
                    while True:
                        block = resp.read(1 << 16)
                        if not block:
                            break
                        out.write(block)
                        got += len(block)
                        if progress and size:
                            progress(min(99, int((total_done + got) / max(1, sum(sizes.values()) + (90_000_000 if len(sizes) < 2 else 0)) * 100)))
                os.replace(tmp, target)
                total_done += got
                break
            except Exception as exc:
                _status(state="failed", error=str(exc)[:200])
                if attempt:
                    return False
                time.sleep(3)
    _status(state="installed")
    return installed()


# ------------------------------------------------------------------ CLIP's tokenizer (byte-pair encoding, like OpenAI's)
@lru_cache()
def _bytes_to_unicode() -> dict:
    bs = list(range(ord("!"), ord("~") + 1)) + list(range(ord("¡"), ord("¬") + 1)) + list(range(ord("®"), ord("ÿ") + 1))
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return dict(zip(bs, [chr(c) for c in cs]))


class Tokenizer:
    SOT, EOT = 49406, 49407
    PAT = re.compile(r"<\|startoftext\|>|<\|endoftext\|>|'s|'t|'re|'ve|'m|'ll|'d|[^\W\d_]+|\d|[^\s\w]+", re.IGNORECASE)

    def __init__(self, path: Path = BPE) -> None:
        merges = gzip.open(path).read().decode("utf-8").split("\n")[1:49152 - 256 - 2 + 1]
        merges = [tuple(m.split()) for m in merges]
        vocab = list(_bytes_to_unicode().values())
        vocab = vocab + [v + "</w>" for v in vocab] + ["".join(m) for m in merges] + ["<|startoftext|>", "<|endoftext|>"]
        self.encoder = {v: i for i, v in enumerate(vocab)}
        self.ranks = {m: i for i, m in enumerate(merges)}
        self.cache: dict[str, str] = {}

    def bpe(self, token: str) -> str:
        if token in self.cache:
            return self.cache[token]
        word = tuple(token[:-1]) + (token[-1] + "</w>",)
        while len(word) > 1:
            pairs = {(word[i], word[i + 1]) for i in range(len(word) - 1)}
            best = min(pairs, key=lambda p: self.ranks.get(p, 1e18))
            if best not in self.ranks:
                break
            first, second = best
            out, i = [], 0
            while i < len(word):
                if i < len(word) - 1 and word[i] == first and word[i + 1] == second:
                    out.append(first + second)
                    i += 2
                else:
                    out.append(word[i])
                    i += 1
            word = tuple(out)
        text = " ".join(word)
        self.cache[token] = text
        return text

    def encode(self, text: str) -> list[int]:
        text = re.sub(r"\s+", " ", html.unescape(html.unescape(text))).strip().lower()
        b2u = _bytes_to_unicode()
        ids = [self.SOT]
        for token in self.PAT.findall(text):
            token = "".join(b2u[b] for b in token.encode("utf-8"))
            ids += [self.encoder[t] for t in self.bpe(token).split(" ") if t in self.encoder]
        return (ids + [self.EOT])[:77]


# ------------------------------------------------------------------ the model
class Clip:
    def __init__(self) -> None:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1  # one processor thread: slow is fine, it only runs when something needs a name
        opts.inter_op_num_threads = 1
        opts.log_severity_level = 3
        self.vision = ort.InferenceSession(str(DIR / "vision_model_quantized.onnx"), sess_options=opts, providers=["CPUExecutionProvider"])
        self.text = ort.InferenceSession(str(DIR / "text_model_quantized.onnx"), sess_options=opts, providers=["CPUExecutionProvider"])
        self.tok = Tokenizer()
        self.names: list[str] = []
        self.table: np.ndarray | None = None
        self.lock = threading.Lock()

    @staticmethod
    def _pick(outputs, names) -> np.ndarray:
        for want in ("image_embeds", "text_embeds", "embeds"):
            for out, name in zip(outputs, names):
                if want in name:
                    return out
        return next(o for o in outputs if o.ndim == 2)

    def image(self, bgr) -> np.ndarray:
        import cv2

        h, w = bgr.shape[:2]
        k = 224 / min(h, w)
        img = cv2.resize(bgr, (max(224, int(w * k + 0.5)), max(224, int(h * k + 0.5))), interpolation=cv2.INTER_CUBIC)
        y0, x0 = (img.shape[0] - 224) // 2, (img.shape[1] - 224) // 2
        img = cv2.cvtColor(img[y0:y0 + 224, x0:x0 + 224], cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        x = ((img - MEAN) / STD).transpose(2, 0, 1)[None].astype(np.float32)
        feed = {i.name: x for i in self.vision.get_inputs()}
        with self.lock:
            outs = self.vision.run(None, feed)
        emb = self._pick(outs, [o.name for o in self.vision.get_outputs()]).reshape(-1).astype(np.float32)
        return emb / (np.linalg.norm(emb) + 1e-9)

    def words(self, texts: list[str]) -> np.ndarray:
        rows = [self.tok.encode(t) for t in texts]
        n = max(len(r) for r in rows)
        ids = np.full((len(rows), n), Tokenizer.EOT, np.int64)
        mask = np.zeros((len(rows), n), np.int64)
        for i, r in enumerate(rows):
            ids[i, :len(r)] = r
            mask[i, :len(r)] = 1
        feed = {}
        for inp in self.text.get_inputs():
            feed[inp.name] = mask if "mask" in inp.name else ids
        with self.lock:
            outs = self.text.run(None, feed)
        emb = self._pick(outs, [o.name for o in self.text.get_outputs()]).astype(np.float32)
        if emb.ndim == 3:  # no projection output: take the end-of-text token
            emb = emb[np.arange(len(rows)), ids.argmax(axis=1)]
        return emb / (np.linalg.norm(emb, axis=1, keepdims=True) + 1e-9)

    # names
    def load_names(self, names: list[str], *, slow: bool = True) -> None:
        """Word fingerprints for every name (cached on disk; made in small batches with pauses if slow)."""
        key = hashlib.sha1("\n".join(names).encode("utf-8")).hexdigest()[:12]
        cache = DIR / f"names_{key}.npy"
        if cache.is_file():
            table = np.load(cache)
            if len(table) == len(names):
                self.names, self.table = names, table.astype(np.float32)
                return
        parts = []
        for i in range(0, len(names), 32):
            parts.append(self.words([f"a photo of a {n}" for n in names[i:i + 32]]).astype(np.float16))
            _status(state="learning names", done=i + 32, total=len(names))
            if slow:
                time.sleep(0.15)  # gentle: other things (and your games) come first
        table = np.concatenate(parts)
        np.save(cache, table)
        self.names, self.table = names, table.astype(np.float32)
        _status(state="ready", names=len(names))

    def best(self, emb: np.ndarray, k: int = 3, extra: dict[str, np.ndarray] | None = None) -> list[tuple[str, float]]:
        """The k names that fit the picture best, with how sure (0-1, softmax like CLIP does)."""
        names, table = list(self.names), self.table
        if extra:
            names += list(extra)
            add = np.stack(list(extra.values()))
            table = add if table is None else np.concatenate([table, add])
        if table is None or not len(names):
            return []
        sims = table @ emb
        top = np.argsort(sims)[::-1][:max(k, 20)]
        p = np.exp((sims[top] - sims[top].max()) * 100.0)
        p /= p.sum()
        return [(names[i], float(q)) for i, q in zip(top[:k], p[:k])]

    def self_test(self) -> bool:
        """A red picture should be "red", a green one "green": checks the files and the tokenizer work together."""
        red = np.zeros((224, 224, 3), np.uint8)
        red[:] = (30, 30, 220)
        green = red.copy()
        green[:] = (40, 200, 40)
        words = self.words(["a photo of something red", "a photo of something green"])
        ok = float(words[0] @ self.image(red)) > float(words[1] @ self.image(red)) and \
            float(words[1] @ self.image(green)) > float(words[0] @ self.image(green))
        return ok


def everyday_names(limit: int = 6000) -> list[str]:
    """The names CLIP chooses from: the everyday kinds of things first (all 32,000 would take long to learn)."""
    try:
        from silva.knowledge import items

        table = items.kinds()
        everyday = sorted({n for rows in items._BY_WORDS.values() for n in rows})   # ~4,800 everyday things
        return everyday[:limit] if everyday else sorted(table)[:limit]
    except Exception:
        return []
