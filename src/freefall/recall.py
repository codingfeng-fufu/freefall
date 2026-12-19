"""Optional, bounded recall of statements from earlier user messages in one topic."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from pathlib import Path

from .redact import redact

MAX_NOTES = 96
MAX_CHARS = 240
PRIVATE = re.compile(
    r"密码|口令|验证码|密钥|私钥|令牌|银行卡|身份证|password|api[_ -]?key|bearer|secret|token|"
    r"(?:sk-|gh[pousr]_)\S+|://\S+|[a-z0-9_+/=-]{32,}",
    re.I,
)
STATEMENT = re.compile(
    r"确定|决定|约定|选用|使用|采用|定于|定在|设为|默认|改为|截止|定为|代号|偏好|喜欢|习惯|"
    r"负责|要求|计划|保存到|存放|部署|预算|需要|必须|我的|我们|以后|希望|"
    r"\b(?:i|we|our|my|the)\b.*\b(?:is|are|use|prefer|chose|decided|will|need|uses)\b",
    re.I,
)
QUESTION = re.compile(
    r"[?？]|(?:吗|呢|么)[。！!]*$|^(?:帮我|能否|怎么|如何|能不能|是否|请问|what |how |when |why )", re.I
)
CONCEPTS = (
    re.compile(r"代号|别名|项目名|工程名|取.{0,4}名字|起.{0,4}名字|code.?name", re.I),
    re.compile(r"例会|开会|周会|会议|meeting|standup", re.I),
    re.compile(r"截止|交付|交期|到期|最晚|期限|deadline|due date", re.I),
    re.compile(r"数据库|数据存储|后端存储|存储引擎|postgres|mysql|sqlite|database", re.I),
)


def _private(text: str) -> bool:
    return bool(PRIVATE.search(text)) or redact(text) != text


def _terms(text: str) -> set[str]:
    words = set(re.findall(r"[a-z0-9_]{2,}", text.casefold()))
    for run in re.findall(r"[\u3400-\u9fff]+", text):
        words.update(run[i : i + 2] for i in range(len(run) - 1))
    return words.difference(
        {
            "我们",
            "什么",
            "这个",
            "那个",
            "之前",
            "怎么",
            "可以",
            "需要",
            "如何",
            "the",
            "and",
            "our",
            "what",
            "when",
            "how",
            "which",
            "are",
            "is",
            "do",
            "we",
            "my",
        }
    )


# A high score for the shared attribute ("database", "budget") is not
# evidence that the user asked about the same system or purchase.
_ATTRIBUTES = (
    re.compile(r"数据库|\bdatabase\b", re.I),
    re.compile(r"预算|\bbudget\b", re.I),
)
_SUBJECT_LABEL = re.compile(
    r"团队|部门|小组|(?:管理)?系统|服务(?!器|商)|"
    r"\b(?:team|department|group|(?:management\s+)?(?:system|service)s?)\b",
    re.I,
)
_FILLER = re.compile(
    r"我们|这个|这次|哪个|哪种|什么|多少|请问|项目|单台|每月|每年|选用|采用|使用|作为|默认|"
    r"后端存储|后台存储|业务|[的是用]|"
    r"\b(?:our|my|the|what|which|does|do|is|we|use|uses|for|an|monthly|annual|project)\b",
    re.I,
)


def _subject(text: str, attribute: re.Match[str]) -> set[str]:
    prefix = text[: attribute.start()]
    # In English a question may put the subject after the field name.
    suffix = re.match(r"\s+(?:does|for|of)\s+([^?.,]+)", text[attribute.end() :], re.I)
    if suffix:
        prefix = suffix[1]
    subject = _FILLER.sub(" ", prefix)
    # Remove shared labels before forming bigrams, or 订单管理系统 and
    # 库存管理系统 match on 管理. Keep bare labels and short IDs such as B.
    if _SUBJECT_LABEL.search(subject):
        name = _SUBJECT_LABEL.sub(" ", subject).strip()
        if name:
            return _terms(name) or {name.casefold()}
    return _terms(subject)


def _requested_subjects(question: str) -> list[tuple[re.Pattern[str], set[str]]]:
    subjects = []
    for attribute in _ATTRIBUTES:
        if (match := attribute.search(question)) and (terms := _subject(question, match)):
            subjects.append((attribute, terms))
    return subjects


def _matches_subjects(note: str, subjects: list[tuple[re.Pattern[str], set[str]]]) -> bool:
    for attribute, terms in subjects:
        match = attribute.search(note)
        if terms.isdisjoint(_subject(note, match) if match else _terms(note)):
            return False
    return True


def _normalize(text: str) -> str:
    return re.sub(r"[\s的，。:：=]", "", text.casefold())


def field_name(note: str) -> str:
    # A later explicit assignment to the same field supersedes the old value.
    if QUESTION.search(note):
        return ""
    match = re.match(r"^(.{2,48}?)(?:改为|改成|设为|定为|是|=|：|\s+is\s+)", note, re.I)
    return _normalize(match[1]) if match else ""


class Recall:
    def __init__(self):
        self.enabled = False
        self.notes: list[str] = []

    def restore(self, data: dict) -> None:
        if not isinstance(data, dict):
            raise ValueError("Invalid recall settings")
        enabled, notes = data.get("enabled", False), data.get("notes", [])
        if type(enabled) is not bool or not isinstance(notes, list) or len(notes) > MAX_NOTES:
            raise ValueError("Invalid recall settings")
        if not all(isinstance(n, str) and n.isprintable() and 1 <= len(n) <= MAX_CHARS for n in notes):
            raise ValueError("Invalid earlier notes")
        self.enabled, self.notes = enabled, list(notes)

    def supersede(self, name: str) -> None:
        key = _normalize(name)
        if key:
            self.notes = [note for note in self.notes if key not in _normalize(note)]

    def forget_field(self, prompt: str) -> None:
        # A pause prevents learning a replacement. It must not resurrect the obsolete value.
        if self.notes and (field := field_name(prompt)):
            self.notes = [old for old in self.notes if field_name(old) != field]

    def retire(self, prompt: str, pins: dict[str, str]) -> None:
        if not self.enabled or prompt.lstrip().startswith("/") or _private(prompt):
            return
        for sentence in re.split(r"(?<=[。！？!?；;])|\n", prompt):
            note = " ".join(sentence.split())
            if not 4 <= len(note) <= MAX_CHARS or QUESTION.search(note) or not STATEMENT.search(note):
                continue
            if any(_normalize(name) in _normalize(note) for name in pins):
                continue
            field = field_name(note)
            self.notes = [old for old in self.notes if old != note and not (field and field_name(old) == field)]
            self.notes.append(note)
            del self.notes[:-MAX_NOTES]

    def select(self, question: str, scores: Scorer | None = None) -> list[tuple[int, str]]:
        if not self.enabled or not self.notes or len(question.strip()) < 2 or _private(question):
            return []
        words = _terms(question)
        subjects = _requested_subjects(question)
        concepts = [p for p in CONCEPTS if p.search(question)]
        similarities = scores(question, self.notes) if scores else [0.0] * len(self.notes)
        ranked = []
        for index, (note, cosine) in enumerate(zip(self.notes, similarities, strict=True), 1):
            if _private(note) or not _matches_subjects(note, subjects):
                continue
            common = words & _terms(note)
            shared = any(p.search(note) for p in concepts)
            overlap = len(common) / max(1, len(words))
            literal = len(question) >= 3 and question.casefold() in note.casefold()
            score = cosine + min(0.10, overlap * 0.2) + (0.23 if shared else 0)
            if literal or (shared and (not cosine or cosine >= 0.40)) or (common and overlap >= 0.32) or score >= 0.54:
                ranked.append((score, index, note))
        if not ranked:
            return []
        ranked.sort(reverse=True)
        # Ignore weaker semantic neighbors even if there is space in the prompt.
        floor = ranked[0][0] - 0.055
        return [(idx, note) for score, idx, note in ranked[:3] if score >= floor]


Scorer = Callable[[str, list[str]], list[float]]


def local_scorer(folder: Path, warn: Callable[[str], None]) -> Scorer:
    """Load a local BGE encoder lazily. Keep at most one topic of vectors in RAM."""
    encoder = None
    vectors = {}
    failed = False

    def score(question: str, notes: list[str]) -> list[float]:
        nonlocal encoder, failed
        if not failed:
            try:
                if encoder is None:
                    encoder = _encoder(folder)
                keys = [hashlib.sha256(note.encode()).digest() for note in notes]
                for old in set(vectors).difference(keys):
                    del vectors[old]
                for key, note in zip(keys, notes, strict=True):
                    if key not in vectors:
                        vectors[key] = encoder(note)
                query = encoder(question)
                return [float(query @ vectors[key]) for key in keys]
            except Exception:
                failed = True
                vectors.clear()
                warn("Local encoder unavailable. Using keyword recall.")
        return [0.0] * len(notes)

    return score


def _encoder(folder: Path):
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=256)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    net = ort.InferenceSession(str(folder / "model_quantized.onnx"), options, providers=["CPUExecutionProvider"])

    def embed(text: str):
        encoded = tokenizer.encode(text)
        values = {
            "input_ids": encoded.ids,
            "attention_mask": encoded.attention_mask,
            "token_type_ids": encoded.type_ids,
        }
        inputs = {arg.name: np.asarray([values[arg.name]], dtype=np.int64) for arg in net.get_inputs()}
        vector = net.run(None, inputs)[0][0, 0]
        return vector / max(float(np.linalg.norm(vector)), 1e-8)

    return embed
