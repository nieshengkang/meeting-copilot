"""Per-generation provenance for summaries. No KB text, QA text or proof is persisted."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from app.core.errors import AppError, ErrorCode
from app.storage.explain_repo import CitationRecord, MeetingQARecord, SegmentRecord

EvidenceRow = SegmentRecord | MeetingQARecord
SummaryEvidenceFn = Callable[[EvidenceRow], Sequence[CitationRecord]]
NO_EVIDENCE = "无可核对的历史 PRD 出处"
REVIEW = "此项出处待核对"
SOURCE_INSTRUCTIONS = (
    "普通纪要内容可归纳。仅引用历史出处时，逐字摘取对应发言中完整连续的一条陈述，"
    "单独写成一行列表，句末紧跟其【S数字】来源标记，勿直接写文件名、章节、📎或段内编号。"
    "每句只用该句紧随的整组标记，顺序不变，不得跨句借用、拆分或拼接标记。"
)

_REF = re.compile(r"\[#([1-9][0-9]*)\]")
_TOKEN = re.compile(r"【S[1-9][0-9]*】")
# Only the renderer may turn verified markers into document attributions.
# Also recognise prose/Markdown references outside the PRD changes section.
_SOURCE_LIKE = re.compile(
    r"📎|›|[【\[［]\s*(?:[#＃]|[Ss]\s*[0-9])"
    r"|(?:见|参阅|查阅|引自|引用|根据|依据|出处|来源|参照|详见|参考|附件|附录)\s*[:：]?\s*[*_\x60]*\s*[《「【\[]"
    r"|[\w-]\.(?:md|docx?|pdf|xlsx?|txt|csv)(?![a-z0-9])"
    r"|(?:出处|来源|出自|引自|源自|参见|详见|参照|依据|根据|见)\s*(?:于|见|为|是|请见|参见|详见)?\s*(?=[《「【\[])"
    r"|(?:出处|来源|出自|引自|源自|参见|详见|参照|依据|根据)\s*"
    r"(?:[:：=]|为|是|[《「【\[]|[^\s()（）。，；]{0,80}(?:PRD|文档|手册|规则表|\.(?:md|docx?|pdf|xlsx?|txt|csv)))"
    r"|(?:《[^》\n]{1,160}》|PRD|\.(?:md|docx?|pdf|xlsx?|txt|csv))[\s*_\x60,，:：]*"
    r"(?:§|第.{1,16}?[章节条页]|[Vv]?\d+\.\d+)"
    r"|\[[^\]\n]+\]\([^)\n]*\.(?:md|docx?|pdf|xlsx?|txt|csv)(?:[?#][^)\n]*)?\)",
    re.IGNORECASE,
)
# A title alone can be the object of a task ("请修订《退款细则》").
# Check for an attribution on either side, including a title used as a label.
_TITLE = r"《[^《》\n]+》"
_TITLE_ATTRIBUTION = re.compile(
    rf"(?:据|按(?:照)?|依(?:照)?|援引|参阅|查阅|引自|引用|出处|来源|参照|参考|见|附件|附录):?[^。!?;《》]{{0,24}}{_TITLE}"
    rf"|{_TITLE}(?:\([^()]*\)|[Vv]\d+(?:\.\d+)*)?(?:中|里|内|上)?,?(?:已|曾|有)?"
    r"(?::|规定|写着|写明|要求|载明|指出|说明|明确|约定|记载|提到|提及|显示|载有)"
)
_TITLE_LABEL = re.compile(rf"^(?:\[[ xX]\]\s*)?{_TITLE}\s+\S")
# Free-form source claims are never authority, including bare titles with
# no file extension. Keep ordinary tasks like “请更新 PRD” summarizable.
_DOCUMENT = (
    r"(?:PRD|需求(?:说明书|规格书|规格说明书|文档|书|说明|规范)?|"
    r"说明书|文档|文件|方案|流程|手册|规范|规章|制度|条款|规则表?|合同|政策|章程|知识库|设计书)"
)
_PAST = r"(?:历史|以往|原有|先前|既有|此前|之前|原版?|旧版?|上版|前版|往期|早期|现行|上次|上一版|老版?)"
_ATTRIBUTION = re.compile(
    rf"{_PAST}(?:的)?{_DOCUMENT}"
    rf"|(?:援引|参阅|查阅|引自|引用|按(?:照)?|据|依(?:据|照)?|根据|来源|参照|详见|参考|参见|出处|出自|见)"
    rf"[^。，；!?]{{0,60}}{_DOCUMENT}"
    r"|第[零〇一二三四五六七八九十百千万\d.]{1,16}[章节条页款](?!发言|记录|议题|建议|消息)"
    rf"|(?:(?<!本次)(?<!本轮)(?<!这次){_DOCUMENT}|{_PAST}|既往版本|前一版|旧版本)[^。，；!?]{{0,20}}"
    r"(?:写明|规定|约定|记载|载明|指出|表明|显示|要求|提出|提到|明确|定下|限制|约束|原定|说过|第.{1,16}?[章节条页]|§|:)"
    r"|(?:(?<![a-z0-9])PRD(?![a-z0-9])|说明书|手册|章程|规章|文档|制度)"
    r"(?!(?:并|和|及|后|更新|评审|编写|整理|草案|的编写|的更新|的评审|[。!?,;]|$))",
    re.IGNORECASE,
)


# Check English word boundaries before compacting Chinese text. A template
# identifier (prd_review) and a request to update a PRD are not attributions.
_EN_SOURCE = r"(?<![a-z0-9_])(?:PRD|(?:product\s+)?requirements?\s+document)(?![a-z0-9_])"
_EN_ATTRIBUTION = re.compile(
    r"(?<![a-z0-9_])(?:according\s+to|as\s+(?:stated|specified|defined|documented)\s+in|per|based\s+on|see|from|source)\b"
    rf"[^.。!?;；]{{0,48}}{_EN_SOURCE}"
    rf"|{_EN_SOURCE}[^.。!?;；]{{0,48}}(?:[:：]|(?<![a-z0-9_])"
    r"(?:states?|stated|says?|said|requires?|required|allows?|allowed|specif(?:y|ies|ied)|"
    r"defines?|defined|mandates?|mandated|sets?|stipulates?|provides?|confirms?|prohibits?|"
    r"permits?|exempts?|indicates?|mentions?|lists?|rules?\s+out|section|clause)(?![a-z0-9_]))",
    re.IGNORECASE,
)


_LIST = re.compile(r"^(?:[-+*•]|\d+[.)、])\s+")
_EMPTY = re.compile(r"(?:无|暂无|(?:本次会议)?(?:暂无|无)(?:新增)?(?:需求)?变更(?:点)?|无可核对的历史 PRD 出处)[。.]?")


def _unstyled(plain: str) -> str:
    return re.sub(r"[*_\x60~\u200b-\u200f\u2060\ufeff]+", "", _LIST.sub("", plain, count=1))


def _has_source_claim(line: str, *, explicit_only: bool = False) -> bool:
    # Normalization is for recognition only. Never use it to validate the
    # verbatim quote, its marker group or the original Map output.
    plain = unicodedata.normalize("NFKC", line)
    if _SOURCE_LIKE.search(plain):
        return True
    unstyled = _unstyled(plain)
    compact = "".join(unstyled.split())
    if _TITLE_ATTRIBUTION.search(compact) or _TITLE_LABEL.match(unstyled.strip()):
        return True
    return not explicit_only and bool(_EN_ATTRIBUTION.search(plain) or _ATTRIBUTION.search(compact))


def _introduces_claims(lines: Sequence[str], index: int, headings: Sequence[str]) -> bool:
    """Removing an attribution-only introduction would orphan the following claims."""
    if "《" not in lines[index]:
        return False
    compact = "".join(_unstyled(unicodedata.normalize("NFKC", lines[index])).split())
    if not (_TITLE_ATTRIBUTION.fullmatch(compact.rstrip(":,"))
            or (_has_source_claim(compact, explicit_only=True)
                and re.search(r"(?:[:,]|如下|规定|写着|写明|指出|载明|见下文)$", compact))):
        return False
    for i in range(index + 1, len(lines)):
        if lines[i].strip():
            return lines[i] not in headings
    return False


def _reject(reason: str) -> None:
    raise AppError(
        code=ErrorCode.PROVIDER_UNREACHABLE,
        status_code=502,
        message="纪要出处无法安全核对，本次生成已停止",
        details={"stage": "summary_evidence", "reason": reason},
    )


def _verified(
    row: EvidenceRow, meeting_id: str, check: SummaryEvidenceFn | None
) -> tuple[CitationRecord, ...]:
    """Require both authenticated provenance and explicit, unambiguous original numbers."""
    if check is None or row.meeting_id != meeting_id or row.status != "done":
        return ()
    if isinstance(row, SegmentRecord):
        exp = row.explanation
        if (not exp or exp.meeting_id != meeting_id or exp.segment_id != row.segment_id
                or exp.verbosity == "concise" or exp.error_message):
            return ()
        text, candidates = exp.relation_md, exp.citations
    else:
        text, candidates = row.answer_md, row.citations
        if (row.provider == "local_rule" or row.error_message or "待核对" in text or "文档口径存在冲突" in text
                or "知识库中未找到相关内容" in text):
            return ()
    ids = {str(c.citation_index) for c in candidates}
    refs = set(_REF.findall(text))
    if (not refs or not refs <= ids or len(ids) != len(candidates)
            or any(type(c.citation_index) is not int or c.citation_index <= 0 for c in candidates)
            or "[#" in _REF.sub("", text)):
        return ()
    checked = tuple(check(row))
    if (len(checked) != len(refs) or {str(c.citation_index) for c in checked} != refs
            or any(c not in candidates or not (c.kb_id and c.doc_id and c.chunk_id and c.doc_name)
                   for c in checked)):
        return ()
    return checked


def _label(citation: CitationRecord) -> str:
    def plain(value: str) -> str:
        # Metadata is untrusted Markdown, never another source or list item.
        flat = escape_source_tokens(" ".join(value.split())).replace("📎", "")
        return re.sub(r"([\\\[\]<>*\x60])", r"\\\1", flat)

    version = f"（{plain(citation.version)}）" if citation.version else ""
    return f"📎 {plain(citation.doc_name)}{version} › {plain(citation.heading_path) or '正文'}"


@dataclass(frozen=True)
class Source:
    label: str
    claim: str
    utterance_index: int
    end: int


_SENTENCE = re.compile(r"[^。；;！？!?\n]+[。；;！？!?]*")
_REF_GROUP = re.compile(r"(?:\s*\[#[1-9][0-9]*\])+$")
_VALUE = r"\d+(?:\.\d+)?(?:分钟|小时|工作日|天|日|周|个月|月|年|次|元|%|％)"
_NUMERIC_COPULA = re.compile(r"(?<=[期额率限数格])为(?=\d)")
_OLD_VALUE = re.compile(rf"(.{{4,}}?)(?:为|是|[:：])?({_VALUE})")
_CHANGE = re.compile(rf"(.{{4,}}?)(延长|缩短|上调|下调|增加|减少|调整)(?:(?:至|到|为)({_VALUE}))?")
_SCHEDULE = re.compile(
    r"(.*?)(?:每|按(?:自然)?)([年月周日])((?:\d{1,2}月)?(?:\d{1,2}日)?)(?:统一)?([\u4e00-\u9fff]{2,})"
)


def _corresponds(statement: str, history: str, citations: Sequence[CitationRecord]) -> bool:
    """Recognise only complete statements or an unambiguous change to the same metric."""
    # Use the same narrow numeric copula equivalence as the T2 verifier.
    # Keep the original transcript for the final exact quotation check.
    if _NUMERIC_COPULA.sub("", statement) == _NUMERIC_COPULA.sub("", history):
        return True
    old = _OLD_VALUE.fullmatch(history)
    change = _CHANGE.fullmatch(statement)
    if old and change and old[1] == change[1]:
        return not change[3] or re.sub(r"^[\d.]+", "", change[3]) == re.sub(r"^[\d.]+", "", old[2])
    # A schedule can omit its subject, e.g. "原规则每月1日统一结算".
    # Require the full operation and period in both texts. A document title
    # may disambiguate an omitted subject, never supply an operation or value.
    previous = _SCHEDULE.fullmatch(history.removeprefix("原规则").replace(" ", ""))
    current = _SCHEDULE.fullmatch(statement)
    if (not previous or not current or previous[1]
            or previous[2] != current[2] or previous[4] != current[4]
            or (current[3] and current[3] != previous[3])):
        return False
    # Strip only a standalone issue identifier, never a qualifying word.
    topic = re.sub(r"^[A-Za-z][A-Za-z0-9_-]*-\d+\s+", "", current[1])
    return len(topic) >= 2 and all(c.doc_name.startswith(topic) for c in citations)


def _direction_conflict(statement: str, history: str) -> bool:
    """Called only after subject, unit and the unique source binding match."""
    old = _OLD_VALUE.fullmatch(history)
    change = _CHANGE.fullmatch(statement)
    if not old or not change or not change[3] or change[2] == "调整":
        return False
    before, after = (Decimal(re.sub(r"[^\d.]", "", value)) for value in (old[2], change[3]))
    return after <= before if change[2] in ("延长", "上调", "增加") else after >= before


def _statement_bindings(
    relation: str, checked: Sequence[CitationRecord], utterances: Sequence[str],
) -> list[tuple[int, int, str, tuple[CitationRecord, ...], bool]]:
    """Map each original citation group to exactly one complete transcript statement."""
    by_index = {str(c.citation_index): c for c in checked}
    sentences = [
        (i, match.end(), match[0].strip().rstrip("。.;；"))
        for i, text in enumerate(utterances) for match in _SENTENCE.finditer(text)
    ]
    groups: dict[tuple[int, int, str], list[tuple[tuple[CitationRecord, ...], bool]]] = {}
    # Do not infer source order from the candidate list. A terminal group is
    # indivisible. Inline numbered clauses retain their own explicit groups.
    # In the checked answer an attribution-only suffix belongs to the
    # immediately preceding sentence, never to the next transcript item.
    relation = re.sub(
        r"[。；;！!\n]\s*(?:(?:参见|详见|来源|依据|参考|出自|见上|见)[:：]?\s*)?(?=\[#[1-9]\d*\])",
        "", relation,
    )
    for raw in re.split(r"[。；;！!\n]|(?<=\])\s*[，,]", relation):
        unit = _LIST.sub("", raw.strip(), count=1)
        refs = _REF_GROUP.search(unit)
        if not refs or not refs.start() or _REF.search(unit[:refs.start()]):
            continue
        history = unit[:refs.start()].strip()
        citations = tuple(by_index[index] for index in _REF.findall(refs[0]))
        label, separator, rest = history.replace("：", ":", 1).partition(":")
        if separator and label and all(c.version == label for c in citations):
            history = rest.strip()
        matches = [s for s in sentences if _corresponds(s[2], history, citations)]
        if len(matches) == 1 and len(set(c.citation_index for c in citations)) == len(citations):
            groups.setdefault(matches[0], []).append((citations, _direction_conflict(matches[0][2], history)))
    return [(*s, *groups[s][0]) for s in sentences if len(groups.get(s, ())) == 1]


class SummaryEvidence:
    """Only the composition root may attest a stored row. No callback means no evidence."""

    def __init__(self, meeting_id: str, check: SummaryEvidenceFn | None) -> None:
        self.meeting_id = meeting_id
        self.check = check
        self.sources: dict[str, Source] = {}
        self._next = 1
        self._used: list[tuple[EvidenceRow, tuple[CitationRecord, ...]]] = []

    def attach(self, seg: SegmentRecord, utterances: Sequence[str]) -> dict[str, Source]:
        # A manual override may retain the original utterance ID while replacing
        # its text. Do not lend that explanation's sources to a different utterance.
        if isinstance(utterances, str):
            utterances = [utterances]
        raw = escape_source_tokens(seg.raw_text).strip()
        if not raw or not utterances or any(not u.strip() for u in utterances):
            return {}
        # Segments join consecutive utterances directly. Merged segments and
        # multi-speaker turns may add newlines and leading [speaker]： labels.
        if raw != "".join(utterances) and (
            len(utterances) == 1 or "".join(
                re.sub(r"^\[[^\[\]\r\n]+\]：", "", line) for line in raw.splitlines()
            ) != "".join("".join(u.splitlines()) for u in utterances)
        ):
            return {}
        checked = _verified(seg, self.meeting_id, self.check)
        if not checked or not seg.explanation:
            return {}
        added: dict[str, Source] = {}
        for index, end, claim, citations, conflict in _statement_bindings(
            seg.explanation.relation_md, checked, utterances
        ):
            tokens = "".join(f"【S{i}】" for i in range(self._next, self._next + len(citations)))
            self._next += len(citations)
            # Preserve the exact speech but never render a source badge as
            # endorsement of a change in the wrong direction.
            label = ("（发言原话，变更方向与历史数值不符，待核对）" if conflict
                     else "".join(f"（{_label(c)}）" for c in citations))
            self.sources[tokens] = added[tokens] = Source(label, claim, index, end)
        if added:
            self._used.append((seg, checked))
        return added

    def answered(self, qa: MeetingQARecord) -> bool:
        checked = _verified(qa, self.meeting_id, self.check)
        if not checked:
            return False
        self._used.append((qa, checked))
        return True

    def verify_current(self, *, segment_ids: set[str] | None = None) -> None:
        # Awaiting a model can span a KB switch, deletion, overwrite or invalidated proof.
        for row, expected in self._used:
            if segment_ids is not None and (
                not isinstance(row, SegmentRecord) or row.segment_id not in segment_ids
            ):
                continue
            if _verified(row, self.meeting_id, self.check) != expected:
                _reject("source_changed")


def escape_source_tokens(text: str) -> str:
    """Reserve the summary namespace even if a speaker quotes a source marker."""
    return _TOKEN.sub("（原文标记）", text)


def check_statements(
    text: str,
    sources: dict[str, Source],
    *,
    headings: Sequence[str] = (),
    changes_heading: str | None = None,
    mapped: set[str] | None = None,
) -> tuple[str, set[str]]:
    """Map retains exact statement-marker pairs. Reduce may only reproduce those pairs.

    Input to Reduce validation has already passed the existing heading/structure checks.
    Treat compound or multiline Markdown touching a protected statement as inseparable.
    """
    lines = text.splitlines()
    is_map = not headings
    accepted: set[str] = set()
    out: list[str] = []
    in_changes = False
    block_start = 0
    if any(lines.count(h) != 1 for h in headings):
        _reject("ambiguous_heading")
    for i, raw in enumerate(lines):
        if raw in headings:
            in_changes = raw == changes_heading
            out.append(raw)
            if in_changes and not sources:
                out.append(f"- {NO_EVIDENCE}")
            continue
        if in_changes and not sources:
            continue
        line = raw.strip()
        before = lines[i - 1] if i else ""
        after = lines[i + 1] if i + 1 < len(lines) else ""
        if not before.strip() or before in headings or _LIST.match(line):
            block_start = i
        # A Markdown soft break can split the title or attribution itself.
        # Inspect each multiline item once, without borrowing adjacent bullets.
        if (line and i > block_start and (not after.strip() or after in headings or _LIST.match(after))
                and _has_source_claim(" ".join(lines[block_start:i + 1]), explicit_only=True)):
            _reject("ambiguous_statement")
        if not line or (not in_changes and not _has_source_claim(line)):
            out.append(raw)
            continue
        # A line break in the middle of a claim must not leave its uncited half behind.
        if (raw != raw.lstrip() or line.startswith(("#", ">", "|", "~~~", "```"))
                or _introduces_claims(lines, i, headings)
                or "<!--" in line or "-->" in line or "|" in line
                or (not _LIST.match(line) and before.strip() and before not in headings)
                or (after.strip() and after not in headings and not _LIST.match(after))):
            _reject("ambiguous_statement")

        body = _LIST.sub("", line, count=1).strip()
        if in_changes and _EMPTY.fullmatch(body):
            out.append(raw)
            continue
        marks = "".join(_TOKEN.findall(body))
        source = sources.get(marks)
        claim = _TOKEN.sub("", body).strip().rstrip("。.;；")
        # Broad prose cues select claims for review. Only the exact attested
        # utterance can pass it. Never allow nested, model-authored markers.
        if (not source or not claim or _has_source_claim(claim, explicit_only=True)
                or source.claim != claim
                or not body.rstrip("。.;；").rstrip().endswith(marks)
                or (mapped is not None and body not in mapped)):
            out.append(f"- {REVIEW}")
            continue
        accepted.add(body)
        out.append(raw if is_map else raw.replace(marks, source.label))
    return "\n".join(out).strip() + "\n", accepted
