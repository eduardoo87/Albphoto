"""CLIP's text tokenizer (byte-level BPE) in plain Python, so the optional text part of the smart model needs no extra
native dependency. Vocabulary + merges (MIT, from OpenAI CLIP) live in models/clip_bpe/."""
from __future__ import annotations

import functools
import json
import re
import unicodedata
from pathlib import Path

DIR = Path(__file__).parent / "models" / "clip_bpe"
BOS, EOS = 49406, 49407
MAX_LEN = 77
_PAT = re.compile(r"<\|startoftext\|>|<\|endoftext\|>|'s|'t|'re|'ve|'m|'ll|'d|[^\W\d_]+|\d|[^\s\w]+|_", re.IGNORECASE)


@functools.lru_cache(maxsize=1)
def _bytes_to_unicode() -> dict[int, str]:
    bs = list(range(ord("!"), ord("~") + 1)) + list(range(ord("¡"), ord("¬") + 1)) + list(range(ord("®"), ord("ÿ") + 1))
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return dict(zip(bs, (chr(c) for c in cs)))


@functools.lru_cache(maxsize=1)
def _tables():
    vocab = json.loads((DIR / "vocab.json").read_text(encoding="utf-8"))
    merges = [tuple(l.split()) for l in (DIR / "merges.txt").read_text(encoding="utf-8").splitlines()[1:] if l.strip()]
    return vocab, {m: i for i, m in enumerate(merges)}


@functools.lru_cache(maxsize=4096)
def _bpe(token: str) -> tuple[str, ...]:
    _, ranks = _tables()
    word = tuple(token[:-1]) + (token[-1] + "</w>",)
    while len(word) > 1:
        pairs = {(word[i], word[i + 1]) for i in range(len(word) - 1)}
        best = min(pairs, key=lambda p: ranks.get(p, 1 << 30))
        if best not in ranks:
            break
        out, i = [], 0
        while i < len(word):
            if i < len(word) - 1 and (word[i], word[i + 1]) == best:
                out.append(word[i] + word[i + 1])
                i += 2
            else:
                out.append(word[i])
                i += 1
        word = tuple(out)
    return word


def encode(text: str) -> list[int]:
    """[BOS, ...tokens..., EOS], cut to CLIP's 77-token window."""
    vocab, _ = _tables()
    text = re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip().lower()
    b2u = _bytes_to_unicode()
    ids: list[int] = []
    for piece in _PAT.findall(text):
        mapped = "".join(b2u[b] for b in piece.encode("utf-8"))
        ids += [vocab[t] for t in _bpe(mapped) if t in vocab]
    ids = ids[: MAX_LEN - 2]
    return [BOS, *ids, EOS]
