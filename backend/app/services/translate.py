"""Translation between English and Spanish, on this server, free.

Models: Helsinki-NLP OPUS-MT en→es and es→en (Marian), as quantized ONNX files from Xenova's conversion,
about 110 MB per direction, downloaded once at build time with pinned versions and checked by SHA-256.
They run on the CPU with onnxruntime and sentencepiece. No GPU, no API key, nothing leaves the server.

Used for:
- a Spanish question → English, so the normal search finds the right section in English documents;
- the English answer → Spanish, sentence by sentence (lists keep their bullets);
- business-written text the customer sees (greeting, services, intake questions) → Spanish.

Safety: a translation is only used when every number in the original (prices, minutes, dates) is
still there afterwards; otherwise the caller falls back (the original text with a note).
If the models aren't installed and an AI key is set, the AI translates instead; otherwise nothing is
translated and callers fall back.
"""

import hashlib
import json
import logging
import re
import threading
from collections import OrderedDict
from pathlib import Path

import httpx
import numpy as np

from app.core import config
from app.services import llm

log = logging.getLogger(__name__)

# Pinned model files: (repository, commit, {path: sha256}).
MODELS = {
    ("en", "es"): (
        "Xenova/opus-mt-en-es",
        "4b002a4c7edd54a7ced58877258b87f7efd3f892",
        {
            "onnx/encoder_model_quantized.onnx": "03434edd1147e6c49e22066e9dc5888235e99cc35a6711d1c4ea5b06455d5da9",
            "onnx/decoder_model_merged_quantized.onnx": (
                "58ee5ddd6e22d1693d8722b90c1486afb93700a4376cf28fd74175052ad530ae"
            ),
            "source.spm": "4dd547c24816a335e7b0b2e63376a8f1b3cbfc671eda5ab808dd44fdadaa8791",
            "target.spm": "e236ee6d866b635c0142114f8647f39831f9d92534aa2aad75c942f6a78ad0e3",
            "vocab.json": "b074b4cca0036ade5a39ea97faabd534e1015482c480fc2cb02c6481983eb163",
        },
    ),
    ("es", "en"): (
        "Xenova/opus-mt-es-en",
        "eadfd7c658a9d8929ac3b8e996b68a68e2c7d480",
        {
            "onnx/encoder_model_quantized.onnx": "c01e70f8455efc350831aa2af7ed187b16829241f0018ba07d1ba643a391bc18",
            "onnx/decoder_model_merged_quantized.onnx": (
                "4cd91ab30240d295ce907b5100826031838c672005e57e524d711122d75605fa"
            ),
            "source.spm": "e236ee6d866b635c0142114f8647f39831f9d92534aa2aad75c942f6a78ad0e3",
            "target.spm": "4dd547c24816a335e7b0b2e63376a8f1b3cbfc671eda5ab808dd44fdadaa8791",
            "vocab.json": "b074b4cca0036ade5a39ea97faabd534e1015482c480fc2cb02c6481983eb163",
        },
    ),
}
MAX_TOKENS = 200  # per sentence; longer sentences are cut into pieces first
EOS, PAD = 0, 65000


def _dir(src: str, tgt: str) -> Path:
    return Path(config.MODELS_DIR) / "translate" / f"opus-mt-{src}-{tgt}"


def download() -> None:
    """Fetch and check the model files (build time). Safe to run again."""
    for (src, tgt), (repo, rev, files) in MODELS.items():
        for path, sha in files.items():
            dest = _dir(src, tgt) / path
            if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == sha:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            url = f"https://huggingface.co/{repo}/resolve/{rev}/{path}"
            data = httpx.get(url, follow_redirects=True, timeout=300).raise_for_status().content
            if hashlib.sha256(data).hexdigest() != sha:
                raise RuntimeError(f"Checksum mismatch for {repo}/{path}")
            dest.write_bytes(data)
            print(f"downloaded {repo}/{path} ({len(data) // 1_000_000} MB)")


def installed() -> bool:
    return config.TRANSLATION != "off" and all(
        (_dir(s, t) / p).exists() for (s, t), (_, _, files) in MODELS.items() for p in files
    )


def available() -> bool:
    """Can this server translate (its own models, or an AI key)?"""
    return config.TRANSLATION != "off" and (installed() or llm.is_enabled())


class _Marian:
    """One direction of OPUS-MT: sentencepiece in, ONNX encoder + decoder (with cache), greedy search."""

    def __init__(self, src: str, tgt: str):
        import onnxruntime as ort
        import sentencepiece as spm

        d = _dir(src, tgt)
        so = ort.SessionOptions()
        so.intra_op_num_threads = config.TRANSLATION_THREADS
        so.inter_op_num_threads = 1
        # No memory arena: about 300 MB per direction instead of about 570 MB, for a little speed.
        so.enable_cpu_mem_arena = False
        so.enable_mem_pattern = False
        cpu = ["CPUExecutionProvider"]
        self.enc = ort.InferenceSession(str(d / "onnx/encoder_model_quantized.onnx"), so, providers=cpu)
        self.dec = ort.InferenceSession(str(d / "onnx/decoder_model_merged_quantized.onnx"), so, providers=cpu)
        self.sp_src = spm.SentencePieceProcessor(model_file=str(d / "source.spm"))
        self.sp_tgt = spm.SentencePieceProcessor(model_file=str(d / "target.spm"))
        self.vocab = json.loads((d / "vocab.json").read_text())
        self.inv = {v: k for k, v in self.vocab.items()}
        self.unk = self.vocab.get("<unk>", 1)
        self.past = [i.name for i in self.dec.get_inputs() if i.name.startswith("past_key_values")]
        self.out_names = [o.name for o in self.dec.get_outputs()]

    def _ids(self, text: str) -> list[int]:
        ids = [self.vocab.get(p, self.unk) for p in self.sp_src.encode(text, out_type=str)]
        return ids[:MAX_TOKENS] + [EOS]

    def run(self, texts: list[str]) -> list[str]:
        """Translate several short texts at once (one batch)."""
        rows = [self._ids(t) for t in texts]
        width = max(len(r) for r in rows)
        ids = np.full((len(rows), width), PAD, dtype=np.int64)
        mask = np.zeros_like(ids)
        for i, r in enumerate(rows):
            ids[i, : len(r)], mask[i, : len(r)] = r, 1
        hidden = self.enc.run(None, {"input_ids": ids, "attention_mask": mask})[0]
        n = len(rows)
        past = {name: np.zeros((n, 8, 0, 64), dtype=np.float32) for name in self.past}
        last = np.full((n, 1), PAD, dtype=np.int64)
        out: list[list[int]] = [[] for _ in range(n)]
        finished = np.zeros(n, dtype=bool)
        limit = min(int(width * 2.5) + 10, 3 * MAX_TOKENS)
        for step in range(limit):
            res = self.dec.run(
                None,
                {
                    "encoder_attention_mask": mask,
                    "input_ids": last,
                    "encoder_hidden_states": hidden,
                    "use_cache_branch": np.array([step > 0]),
                    **past,
                },
            )
            logits = res[0][:, -1, :]
            logits[:, PAD] = -np.inf
            nxt = logits.argmax(axis=1)
            for i, tok in enumerate(nxt):
                if not finished[i]:
                    if tok == EOS:
                        finished[i] = True
                    else:
                        out[i].append(int(tok))
            if finished.all():
                break
            new = {}
            for name, value in zip(self.out_names[1:], res[1:], strict=True):
                key = name.replace("present", "past_key_values")
                # the cross-attention cache is only produced on the first step
                new[key] = past[key] if (".encoder." in key and step > 0) else value
            past = new
            last = nxt.reshape(-1, 1).astype(np.int64)
        return [self.sp_tgt.decode_pieces([self.inv.get(t, "") for t in o]).strip() for o in out]


_models: dict[tuple[str, str], _Marian] = {}
_load_lock = threading.Lock()
_run_lock = threading.Lock()  # two CPU cores: one translation at a time keeps answers quick for everyone
_memo: OrderedDict[str, str] = OrderedDict()


def _model(src: str, tgt: str) -> _Marian:
    with _load_lock:
        if (src, tgt) not in _models:
            _models[(src, tgt)] = _Marian(src, tgt)
        return _models[(src, tgt)]


# ---------------- Splitting text into pieces the model handles well ----------------
_BULLET = re.compile(r"^(\s*(?:[-•*]|\d+[.)])\s+)")
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÑ¿¡0-9\"'(])")


def _pieces(text: str) -> list[tuple[str, str, str]]:
    """(prefix, sentence, suffix) for each sentence; prefix keeps bullets, suffix keeps line breaks."""
    parts = []
    lines = text.split("\n")
    for li, line in enumerate(lines):
        end = "\n" if li < len(lines) - 1 else ""
        if not line.strip():
            parts.append(("", "", end))
            continue
        m = _BULLET.match(line)
        prefix = m.group(1) if m else ""
        sentences = _SENT.split(line[len(prefix) :].strip())
        for si, s in enumerate(sentences):
            last = si == len(sentences) - 1
            parts.append((prefix if si == 0 else "", s, end if last else " "))
    return parts


# ---------------- Numbers must survive ----------------
_NUM = re.compile(r"\d[\d,.:]*\d|\d")


def _digits(text: str) -> list[str]:
    return [re.sub(r"[^\d]", "", n).lstrip("0") or "0" for n in _NUM.findall(text)]


def numbers_ok(original: str, translated: str) -> bool:
    """Every number of the original appears in the translation (12-hour times may become 24-hour: 5 PM → 17)."""
    have = set(_digits(translated))
    for m in _NUM.finditer(original):
        d = re.sub(r"[^\d]", "", m.group()).lstrip("0") or "0"
        if d in have:
            continue
        if re.match(r"\s*p\.?\s?m\b", original[m.end() : m.end() + 6], re.I):
            hour = int(re.split(r"[:.]", m.group())[0] or 0)
            if hour <= 12 and any(h.startswith(str(hour % 12 + 12)) for h in have):
                continue
        return False
    return True


_TIME = re.compile(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*([ap])(?:\.\s?m\.|\s?m\b)", re.I)


def times_24h(text: str) -> str:
    """'9 AM to 5:30 PM' → '9:00 to 17:30'. Spanish uses the 24-hour clock, and the model can't misread it."""

    def fix(m: re.Match) -> str:
        hour, minute, half = int(m.group(1)), m.group(2) or "00", m.group(3).lower()
        if hour > 12:
            return m.group(0)
        hour = hour % 12 + (12 if half == "p" else 0)
        return f"{hour}:{minute}"

    return _TIME.sub(fix, text)


# ---------------- Public helpers ----------------
def _cache_key(text: str, src: str, tgt: str) -> str:
    return hashlib.sha256(f"{src}>{tgt}\n{text}".encode()).hexdigest()


def _remember(key: str, value: str) -> None:
    _memo[key] = value
    _memo.move_to_end(key)
    while len(_memo) > 4000:
        _memo.popitem(last=False)


def _llm_translate(text: str, src: str, tgt: str) -> str | None:
    names = {"en": "English", "es": "Spanish"}
    out = llm.generate(
        f"Translate the user's text from {names[src]} to {names[tgt]}. Keep every number, price, time, "
        "name and line break exactly. Reply with the translation only.",
        text,
        max_tokens=800,
    )
    return out.strip() if out else None


def translate(text: str, src: str, tgt: str) -> str | None:
    """Translated text, or None when it can't be done safely (no models, or a number changed)."""
    text = (text or "").strip()
    if not text or src == tgt:
        return text
    if (src, tgt) not in MODELS or config.TRANSLATION == "off":
        return None
    key = _cache_key(text, src, tgt)
    if key in _memo:
        return _memo[key]
    result: str | None = None
    source = times_24h(text) if src == "en" else text
    if installed():
        try:
            parts = _pieces(source)
            todo = [s for _, s, _ in parts if s]
            with _run_lock:
                model = _model(src, tgt)
                done: list[str] = []
                for i in range(0, len(todo), 8):
                    done.extend(model.run(todo[i : i + 8]))
            it = iter(done)
            result = "".join(p + (next(it) if s else "") + e for p, s, e in parts).strip()
        except Exception:  # noqa: BLE001 - a broken model must never break a chat or a call
            log.exception("translation failed")
            result = None
    elif llm.is_enabled():
        result = _llm_translate(source, src, tgt)
    if result is None or not numbers_ok(source, result):
        return None
    _remember(key, result)
    return result


def ai_translate(text: str, src_name: str, tgt_name: str) -> str | None:
    """Any language pair, by the AI (website chat in the customer's own language). None when there's no AI,
    it failed, or a number changed."""
    text = (text or "").strip()
    if not text or src_name == tgt_name:
        return text
    if not llm.is_enabled():
        return None
    key = _cache_key(text, src_name, tgt_name)
    if key in _memo:
        return _memo[key]
    out = llm.generate(
        f"Translate the user's text from {src_name} to {tgt_name}. Keep every number, price, time, name, "
        "web address and line break exactly. Reply with the translation only.",
        text,
        max_tokens=800,
    )
    out = (out or "").strip()
    if not out or not numbers_ok(text, out):
        return None
    _remember(key, out)
    return out


def warm_up() -> None:
    """Load both translators in the background (only when a business has Spanish on)."""
    if not installed():
        return

    def run():
        try:
            for pair in MODELS:
                _model(*pair)
        except Exception:  # noqa: BLE001
            log.exception("loading the translators failed")

    threading.Thread(target=run, daemon=True, name="askowl-translate-load").start()


def warm(texts: list[str]) -> None:
    """Translate in the background so the answers are ready when a customer needs them."""
    if not texts or not installed():
        return

    def run():
        for text in texts:
            translate(text, "en", "es")

    threading.Thread(target=run, daemon=True, name="askowl-translate-warm").start()


def status() -> dict:
    return {"available": available(), "engine": "on-server" if installed() else ("ai" if llm.is_enabled() else "none")}
