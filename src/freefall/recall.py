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
_CHANGE = r"改[为成到至用]|调整[到为至]|设为|定[为在于]|选用|采用"
STATEMENT = re.compile(
    rf"{_CHANGE}|确定|决定|约定|使用|默认|截止|代号|偏好|喜欢|习惯|"
    r"负责|要求|计划|保存到|存放|部署|预算|支出上限|地点是|需要|必须|我的|我们|以后|希望|"
    r"\b(?:i|we|our|my|the)\b.*\b(?:is|are|use|prefer|chose|decided|will|need|uses)\b",
    re.I,
)
QUESTION = re.compile(
    r"[?？]|(?:吗|呢|么)[。！!]*$|^(?:帮我|能否|怎么|如何|能不能|是否|请问|what |how |when |why )", re.I
)
# A transcript may omit the question mark. "预算是多少" asks for a
# value and must neither invalidate "预算是430元" nor become a saved fact.
_FIELD_QUESTION = re.compile(
    r"^(?:哪(?:一?个|些)|谁的|(?:which|whose)\s+).{0,48}(?:数据库|\bdatabase\b)|"
    r"[:：]\s*(?:what(?: time| day| date)?|when|where|who|which|how much|how many)[.!]*$|"
    rf"(?:{_CHANGE}|是|为|在|有|用|[:：]|=)\s*"
    r"(?:谁|多少(?:钱|元)?|几点(?:钟)?|几号|(?:周|星期|礼拜)几|哪(?:里|儿|一?[天个种家款位])?|什么时候)"
    r"[啊呀呢吗]?[。.!！]*$",
    re.I,
)
_ENGINE = r"(?:postgres(?:ql)?|mysql|sqlite|mongodb|mariadb)"
_DATABASE = re.compile(rf"数据库|数据存储|后端存储|存储引擎|{_ENGINE}|database", re.I)
# Only a named database and a standalone engine (optionally versioned)
# describe a replacement. A service may use several tools at once.
_DATABASE_CHOICE = re.compile(
    rf"(.{{0,48}}?(?:数据库|\bdatabase))(?:\s*(?:使用|是)\s*|\s+(?:uses|is)\s+)"
    rf"{_ENGINE}(?:\s+v?\d+(?:\.\d+)*)?[。.!！]?",
    re.I,
)
_BUDGET = re.compile(r"预算|支出上限|最多能花|\b(?:budget|spending (?:limit|cap))\b", re.I)
CONCEPTS = (
    re.compile(r"代号|别名|项目名|工程名|取.{0,4}名字|起.{0,4}名字|code.?name", re.I),
    re.compile(r"例会|开会|周会|会议|meeting|standup", re.I),
    re.compile(r"截止|交付|交期|到期|最晚|期限|deadline|due date", re.I),
    _DATABASE,
    _BUDGET,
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
_ATTRIBUTES = (re.compile(r"数据库|\bdatabase\b", re.I), _BUDGET)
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
        # A statement such as "spending limit for project A is 200" names project A.
        prefix = re.split(r"\s+is\s+", suffix[1], maxsplit=1, flags=re.I)[0]
    # Keep "project A's budget" identifiable as project A before tokenization.
    subject = _FILLER.sub(" ", re.sub(r"(?<=\w)['’]s\s*$", "", prefix, flags=re.I))
    # "project" and 项目 are filler. Keep a one-character project ID
    # before tokenization drops it, but leave 本项目 and "a project" generic.
    if "项目" in prefix or re.search(r"\bproject\s+\w\b", prefix, re.I):
        name = subject.strip(" ,，")
        if len(name) == 1 and name.isalnum() and name not in "本该此这那":
            return {name.casefold()}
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
        if match := attribute.search(question):
            subjects.append((attribute, _subject(question, match)))
    return subjects


def _matches_subjects(note: str, subjects: list[tuple[re.Pattern[str], set[str]]]) -> bool:
    for attribute, terms in subjects:
        match = attribute.search(note)
        if match is None:
            # "Our SQLite budget" is a budget, even though it names a database.
            # "We use SQLite" can answer a database question without a subject.
            if _BUDGET.search(note):
                return False
            database = _DATABASE.search(note)
            if (database and attribute is _BUDGET) or (not database and not terms):
                return False
        if terms and terms.isdisjoint(_subject(note, match) if match else _terms(note)):
            return False
    return True


_PERSONAL = re.compile(r"\bmy\b|我的", re.I)
_SHARED = re.compile(r"\bour\b|我们的", re.I)
_OWNER_VERB = re.compile(r"\b(i|we)\s+(?:use|prefer|moved|rescheduled)\b|^(我(?:们)?)(?:使用|用|偏好|喜欢)", re.I)


def _owner(text: str) -> str | None:
    """Only distinguish the user's own facts from explicitly shared ones."""
    personal = _PERSONAL.search(text)
    shared = _SHARED.search(text)
    if personal and shared:
        return None  # A comparison can need both facts.
    if personal:
        return "my"
    if shared:
        return "our"
    # "Which database do we use?" and "I moved the meeting to Friday."
    if match := _OWNER_VERB.search(text):
        return "my" if (match[1] or match[2]).lower() in {"i", "我"} else "our"
    return None


def _note_owner(note: str) -> str | None:
    # In "My meeting is at our office", the office does not own the meeting.
    assignment = _ASSIGNMENT.match(note)
    return _owner(assignment[1] if assignment else note)


def _normalize(text: str) -> str:
    return re.sub(r"[\s的，。:：=]", "", text.casefold())


# Keep the original wording for display. Strip a punctuated lead-in when
# identifying the field so "更正：预算..." replaces the budget.
_CORRECTION_PREFIX = r"(?:更正(?:一下)?|不对|correction|actually)\s*[:：,，]"
_CORRECTION = re.compile(rf"^{_CORRECTION_PREFIX}\s*", re.I)
_TENTATIVE = re.compile(
    r"^(?:如果|假如|假设|要是|能否|是否|要不要|请问|请帮我|帮我|请将|请把|"
    r"(?:if|suppose|should|would|could|can|is|did|do|does|has|have|please)\b)|"
    rf"的话|(?:不|没|别|未|想|考虑|打算|可能|建议|计划|准备)(?:要|再)?(?:{_CHANGE})|"
    rf"(?:{_CHANGE})\s*[。.!！]*$",
    re.I,
)
_ASSIGNMENT = re.compile(rf"^(.{{2,48}}?)(?:{_CHANGE}|(?<=地点)在|是|=|：|\s+is\s+)\s*\S", re.I)
_CHINESE_FIELD = r"(?:例会|周会|会议)(?:时间)?|(?:交付)?截止(?:日期|时间)?|代号|负责人|预算|支出上限"
_ENGLISH_FIELD = r"\b(?:meeting|standup|deadline|due date|code[ -]?name|owner|budget|spending (?:limit|cap))"
# A short label can introduce a new value without a verb. A colon in
# a clock time, URL or model ID on its own is not a field separator.
_COLON_FIELD = re.compile(
    r"^((?!which\b|whose\b|where\b|who\b|请|我想知道)[\w -]{0,40}?"
    rf"(?:数据库|地点|{_CHINESE_FIELD}|\b(?:database|location)|{_ENGLISH_FIELD}))"
    r"\s*[:：]\s*[^\s。.!！]",
    re.I,
)
_RESCHEDULE = re.compile(r"^(we|i)\s+(?:moved|rescheduled)\s+(?:the\s+)?(.{2,48}?)\s+to\s+\S", re.I)


def _tentative(note: str) -> bool:
    return bool(QUESTION.search(note) or _FIELD_QUESTION.search(note) or _TENTATIVE.search(note))


def _field_label(note: str) -> str:
    """Match a named field conservatively, without guessing from the value."""
    note = _CORRECTION.sub("", note.strip()).rstrip("。.!！")
    if _tentative(note):
        return ""
    if moved := _RESCHEDULE.match(note):
        owner = "our" if moved[1].lower() == "we" else "my"
        subject = moved[2].casefold()
        if not subject.startswith(("my ", "our ", "your ", "their ")):
            subject = f"{owner} {subject}"
        return subject
    if match := _COLON_FIELD.match(note) or _ASSIGNMENT.match(note) or _DATABASE_CHOICE.fullmatch(note):
        return match[1]
    return ""


_PIN_PREFIX = re.compile(r"^(?:(?:my|our|the)\s+|我们的?|我的)", re.I)
_USES = re.compile(r"^(.{2,48}?)(?:\s+uses\s+|使用)\s*\S", re.I)


# A shared field such as "deadline" is useful for ranking, but cannot
# establish that the note is about the project named in the question.
_NAMED_FIELD = re.compile(
    r"(.{0,48}?)(?:的|['’]s)?\s*"
    rf"({_CHINESE_FIELD}|{_ENGLISH_FIELD})"
    r"(?:\s+(?:of|for)\s+(.{1,48}))?",
    re.I,
)
_QUESTION_START = re.compile(
    r"^(?:(?:请问|我想知道|提醒我一下)[，,]?\s*|(?:when|what|who)(?: is| was|['’]s)\s+|what (?:time|day) is\s+|"
    r"do you remember\s+|(?:can you |please )?(?:remind me (?:of|about)|tell me about)\s+)",
    re.I,
)
_QUESTION_END = re.compile(
    r"(?:是|在|定在|定于|改到)?(?:谁|什么|几点(?:钟)?|几号|哪一?天开?|什么时候开?|(?:星期|周|礼拜)几|多少|呢)$"
)


def _field_key(label: str) -> str:
    """Use the same field spelling for corrections, pin removal and lookup."""
    label = label.strip()
    # Use the lookup grammar for "our deadline for project A" as well as
    # "our project A deadline". Keep the owner and any extra qualifiers.
    if re.search(r"\s(?:of|for)\s", label, re.I):
        match = _NAMED_FIELD.fullmatch(label)
        if match and match[3] and match[1].strip().lower() in {"", "my", "our", "the"}:
            subject = re.sub(r"^the\s+", "", match[3], flags=re.I)
            label = f"{match[1]} {subject} {match[2]}".strip()
    # Lookup already accepts "project A's deadline" and "project A deadline".
    # Drop only the possessive before the field, never one inside a name.
    if ("'" in label or "’" in label) and (match := _NAMED_FIELD.fullmatch(label)) and not match[3]:
        label = f"{match[1]} {match[2]}"
    label = re.sub(r"\bdue\s+date$", "deadline", label, flags=re.I)
    label = re.sub(r"\bcode-name$", "codename", label, flags=re.I)
    label = re.sub(r"\bspending\s+cap$", "spending limit", label, flags=re.I)
    label = re.sub(r"交付截止日期$", "截止日期", label)
    label = re.sub(r"(例会|周会|会议)时间$", r"\1", label)
    return _normalize(label)


def field_name(note: str) -> str:
    # "我们选用 ..." names an owner but no field. Two unrelated choices
    # made by the same person must not overwrite each other.
    return _field_key(_field_label(note).removeprefix("我们"))


def _named_field(text: str) -> tuple[str, str] | None:
    match = _NAMED_FIELD.fullmatch(_PIN_PREFIX.sub("", text))
    if not match:
        return None
    subject = _PIN_PREFIX.sub("", match[3]) if match[3] else match[1]
    field = _field_key(match[2])
    if field in {"截止日期", "截止时间"}:
        field = "截止"
    elif _BUDGET.fullmatch(match[2]):
        field = "budget"
    elif field == "standup":
        field = "meeting"
    subject = re.sub(r"(?:团队|\bteam)$", "", subject.strip(), flags=re.I).strip() or subject
    return field, _normalize(subject)


def _requested_field(question: str) -> tuple[str, str] | None:
    text = _QUESTION_START.sub("", question.strip().rstrip("?？.。!！"))
    text = re.sub(r"^(?:(?:the|my|our) )?(?:next |last |上次|下次)", "", text, flags=re.I)
    field = _named_field(_QUESTION_END.sub("", text))
    if not field or field[1] in {"", "项目", "本项目", "project"}:
        return None
    if field[0] == "budget" and not _SUBJECT_LABEL.search(text):
        return None  # Preserve implicit and generic budgets handled by _matches_subjects.
    if re.search(r"\b(?:and|or|vs|compare|where)\b|和|与|、|比较", text, re.I):
        return None  # A comparison can name more than one subject.
    return field


# A bare location and a meeting location are distinct fields. Compare
# complete qualifiers so that even shared words like "team" cannot join them.
_LOCATION = re.compile(
    r"(?:请问[，,]?\s*)?(.{0,48}?)地点(?:(?:定在|定于|是|在)?哪[里儿]?|是什么|呢)?"
    r"|(?:(?:(?:what|where)(?: is| was|['’]s)|do you remember)\s+)?"
    r"(.{0,48}?)\blocation(?:\s+(?:of|for)\s+(.{1,48}))?",
    re.I,
)


def _location_scope(text: str) -> str | None:
    """Empty means the general location. None leaves ordinary questions alone."""
    match = _LOCATION.fullmatch(text.strip().rstrip("?？.。!！"))
    if not match:
        return None
    subject = match[3] or match[2] or match[1] or ""
    if re.search(r"地点|\blocation\b", subject, re.I):
        return None  # A comparison can ask for several locations.
    return _normalize(_PIN_PREFIX.sub("", subject.lstrip()))


def _matches_location(note: str, requested: str) -> bool:
    label = _field_label(note)
    scope = _location_scope(label)
    if scope is not None:
        return scope == requested
    # "Our meeting is in Vienna" can supply a meeting location. A bare
    # subject match like "Our meeting is Monday" cannot.
    return bool(
        requested
        and _normalize(_PIN_PREFIX.sub("", label)) == requested
        and re.search(r"\bis\s+(?:in|at)\s+(?!\d{1,2}(?::\d\d)?\s*(?:[ap]m)?[.!]?$)\S", note, re.I)
    )


def _matches_pin(note: str, keys: set[str]) -> bool:
    """Compare complete labels, so a pin for age cannot erase storage."""
    if not keys:
        return False
    label = _field_label(note)
    if not label and (match := _USES.match(_CORRECTION.sub("", note))):
        label = match[1]
    return _field_key(label) in keys or _field_key(_PIN_PREFIX.sub("", label)) in keys


# Split English periods only before a new statement or question. Keep
# decimals, versions and abbreviations such as "Dr. Li" and "e.g. the" intact.
_PERIOD_SPACE = r"(?<=\.)(?<!\be\.g\.)(?<!\bi\.e\.)[ \t]+"
_ENGLISH_BOUNDARY = re.compile(
    _PERIOD_SPACE + r"(?=(?:our|my|the|we|i|what|which|when|where|how|why|is|do|does|can|should|could|would)[ \t])",
    re.I,
)
_BEFORE_CORRECTION = re.compile(rf"{_PERIOD_SPACE}(?={_CORRECTION_PREFIX})", re.I)


def _v4_sentences(prompt: str):
    for sentence in re.split(r"(?<=[。！？!?；;])|\n", prompt):
        for part in _ENGLISH_BOUNDARY.split(sentence):
            if part.strip():
                yield " ".join(part.split())


def _sentences(prompt: str):
    for part in _v4_sentences(prompt):
        yield from _BEFORE_CORRECTION.split(part)


# Most turns have a single flag. Removing a pin can exclude just one
# sentence from a turn without editing what the user sees in /history.
RecallFlag = bool | tuple[bool, ...]


def needs_split_flags(prompt: str, flag: RecallFlag) -> bool:
    """Only a per-sentence mask spanning a new boundary needs the newer profile format."""
    return isinstance(flag, tuple) and len(flag) != sum(1 for _ in _v4_sentences(prompt))


def restore_flag(prompt: str, value: object, *, legacy: bool = False) -> RecallFlag:
    if type(value) is bool:
        return value
    if not isinstance(value, list) or any(type(flag) is not bool for flag in value):
        raise ValueError("Invalid sentence recall flags")
    if legacy:
        # One stored decision applied to the entire old sentence, including
        # any correction now split from it. Keep exclusions on every part.
        pairs = zip(_v4_sentences(prompt), value, strict=True)
        return tuple(flag for part, flag in pairs for _ in _BEFORE_CORRECTION.split(part))
    if len(value) != sum(1 for _ in _sentences(prompt)):
        raise ValueError("Invalid sentence recall flags")
    return tuple(value)


def exclude_pin(prompt: str, allowed: RecallFlag, name: str) -> RecallFlag:
    key = _field_key(name)
    if not key:
        return allowed
    keys = {key}
    return _exclude_sentences(prompt, allowed, lambda sentence: _matches_pin(sentence, keys))


def exclude_fields(prompt: str, allowed: RecallFlag, fields: set[str]) -> RecallFlag:
    return _exclude_sentences(prompt, allowed, lambda sentence: field_name(sentence) in fields)


def _exclude_sentences(prompt: str, allowed: RecallFlag, matches: Callable[[str], bool]) -> RecallFlag:
    if not allowed:
        return False
    flags = tuple(
        (not isinstance(allowed, tuple) or allowed[i]) and not matches(sentence)
        for i, sentence in enumerate(_sentences(prompt))
    )
    if all(flags):
        return True
    return flags if any(flags) else False


def assigned_fields(prompt: str) -> set[str]:
    return {field for sentence in _sentences(prompt) if (field := field_name(sentence))}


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
        seen = set()
        kept = []
        # Older profiles could store two facts in one note. Split before
        # keeping the newest per field, so changing one leaves the other intact.
        statements = [part for note in notes for part in _sentences(note)]
        for note in reversed(statements):
            # Earlier versions could store questions or a proposal after "Actually,".
            statement = _CORRECTION.sub("", note)
            if _FIELD_QUESTION.search(note) or (statement != note and _tentative(statement)):
                continue
            key = field_name(note)
            if key and key in seen:
                continue
            kept.append(note)
            seen.add(key)
            if len(kept) == MAX_NOTES:
                break
        self.enabled, self.notes = enabled, list(reversed(kept))

    def supersede(self, *names: str) -> None:
        keys = {_field_key(name) for name in names} - {""}
        if keys:
            self.notes = [note for note in self.notes if not _matches_pin(note, keys)]

    def forget_field(self, prompt: str) -> None:
        # A pause prevents learning a replacement, but still invalidates the old value.
        if self.notes and (fields := assigned_fields(prompt)):
            self.notes = [n for n in self.notes if field_name(n) not in fields]

    def retire(
        self, prompt: str, pins: dict[str, str], *, newer: set[str] | None = None, allowed: RecallFlag = True
    ) -> None:
        if not allowed or not self.enabled or prompt.lstrip().startswith("/") or _private(prompt):
            return
        keys = {_field_key(name) for name in pins} - {""}
        for i, note in enumerate(_sentences(prompt)):
            if isinstance(allowed, tuple) and not allowed[i]:
                continue
            statement = _CORRECTION.sub("", note)
            if not 4 <= len(note) <= MAX_CHARS or _tentative(statement):
                continue
            if not (
                STATEMENT.search(statement)
                or _RESCHEDULE.match(statement)
                or _DATABASE_CHOICE.fullmatch(statement)
                or _COLON_FIELD.match(statement)
            ):
                continue
            if _matches_pin(note, keys):
                continue
            field = field_name(note)
            if field and newer and field in newer:
                continue
            self.notes = [old for old in self.notes if old != note and not (field and field_name(old) == field)]
            self.notes.append(note)
            del self.notes[:-MAX_NOTES]

    def select(self, question: str, scores: Scorer | None = None) -> list[tuple[int, str]]:
        if not self.enabled or not self.notes or len(question.strip()) < 2 or _private(question):
            return []
        replacing = assigned_fields(question)
        words = _terms(question)
        subjects = _requested_subjects(question)
        location = _location_scope(question)
        requested = _requested_field(question) if location is None else None
        owner = _owner(question)
        concepts = [p for p in CONCEPTS if p.search(question)]
        similarities = scores(question, self.notes) if scores else [0.0] * len(self.notes)
        ranked = []
        for index, (note, cosine) in enumerate(zip(self.notes, similarities, strict=True), 1):
            if replacing and field_name(note) in replacing:
                continue
            statement = _CORRECTION.sub("", note)
            if requested and _named_field(_field_label(statement)) != requested:
                continue
            if owner and _note_owner(statement) not in (None, owner):
                continue
            if _private(note) or not _matches_subjects(statement, subjects):
                continue
            if location is not None and not _matches_location(note, location):
                continue
            common = words & _terms(note)
            shared = location is not None or any(p.search(note) for p in concepts)
            # After a purge, a high cosine alone can put a database note
            # in the place of a missing meeting date.
            if concepts and not shared and not common and any(p.search(note) for p in CONCEPTS):
                continue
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
