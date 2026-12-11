"""Deterministic Phase 4 risk rule engine (M1 catalog risk-rules/1.0).

Local, explainable rules only: no LLM or external provider. The engine reads a
completed clause analysis (clauses + ContractClauseSourceSpan rows) and returns
finding drafts whose evidence offsets always address the ORIGINAL
ContractExtractionBlock.text through the clause spans -- never normalized text
and never joined clause text. Provisional severity is a review priority from
the M1 catalog, never a legal-impact rating. Weak matches and findings whose
essential cross-reference cannot be resolved are suppressed, never returned.
"""
import hashlib
import re
from dataclasses import dataclass, field

RISK_TAXONOMY_VERSION = "risk-taxonomy/1.0"
RISK_RULESET_VERSION = "risk-rules/1.0"

UNCERTAINTY_CODES = frozenset(
    {
        "AMBIGUOUS_PARTY_REFERENCE",
        "AMBIGUOUS_SCOPE_OR_TRIGGER",
        "AMBIGUOUS_NEGATION_OR_EXCEPTION",
        "AMBIGUOUS_CROSS_REFERENCE",
        "AMBIGUOUS_COMBINED_PROVISION",
        "INCOMPLETE_OR_LOW_QUALITY_SOURCE",
        "CONFLICTING_PROVISIONS",
        "RULE_BOUNDARY_UNCLEAR",
    }
)

_RULE_VERSION = "1.0"


@dataclass(frozen=True)
class EvidenceDraft:
    source_clause_id: int | None  # None iff fragment is in the finding's own clause
    source_extraction_id: int
    source_block_id: int
    start_char: int
    end_char: int
    excerpt: str
    condition_code: str
    page_number: int | None


@dataclass(frozen=True)
class FindingDraft:
    clause_id: int
    clause_analysis_id: int
    rule_id: str
    rule_version: str
    category: str
    explanation: str
    matched_conditions: tuple[str, ...]
    provisional_severity: str
    confidence: str  # strong | moderate (weak never reaches a draft)
    uncertainty_codes: tuple[str, ...]
    evidence: tuple[EvidenceDraft, ...]
    fingerprint: str


@dataclass(frozen=True)
class EngineResult:
    findings: tuple[FindingDraft, ...]
    suppressed_weak: int = 0
    suppressed_essential: int = 0


class RiskEngineError(ValueError):
    """Raised when source provenance cannot safely support any finding."""


# --------------------------------------------------------------------------- #
# Internal candidate plumbing
# --------------------------------------------------------------------------- #
@dataclass
class _Spec:
    """One evidence requirement: a clause-text range on an effective clause."""

    start: int
    end: int
    condition: str
    clause: object  # effective clause object (own clause or cross-reference target)


@dataclass
class _Candidate:
    conditions: list[str] = field(default_factory=list)
    specs: list[_Spec] = field(default_factory=list)
    confidence: str = "strong"  # strong | moderate | weak
    uncertainties: set[str] = field(default_factory=set)
    suppress: bool = False  # essential unresolved reference / unmappable evidence


@dataclass
class _Context:
    clause: object
    clauses: list
    by_number: dict[str, list]
    defined_terms: set[str]  # lower-cased terms defined in OTHER clauses
    clause_analysis_id: int
    extraction_id: int
    analysis_id: int | None = None


_ROLE_RE = re.compile(
    r"\b(each party|either party|neither party|both parties|the parties|"
    r"customer|supplier|provider|recipient|licensor|licensee|contractor|client|vendor|party|parties)\b",
    re.IGNORECASE,
)
_SECTION_REF_RE = re.compile(r"\b(?:section|article)\s+(\d+(?:\.\d+)*|[IVXivx]+)\b", re.IGNORECASE)
_VAGUE_REF_RE = re.compile(
    r"\b(?:as (?:provided|set forth|described|stated) (?:above|below|herein)|"
    r"the foregoing|provided above|set forth above|therein)\b",
    re.IGNORECASE,
)
_DEFINED_RE = re.compile(
    r'["\u201c]([^"\u201d]{2,60})["\u201d]\s+(?:means|shall mean|has the meaning)|'
    r"\b([A-Z][A-Za-z0-9 ]{1,40}?)\s+(?:means|shall mean|has the meaning)\b"
)
_NEGATION_RE = re.compile(
    r"(?:\b(?:shall|will|must|is|are|was|were|does|do|did|has|have|had)\s+not\b|"
    r"\bnot\s+(?:required|obligated|obliged|permitted)\b|"
    r"\b(?:has|have|shall\s+have|will\s+have)\s+no\s+"
    r"(?:obligation|duty|liability|responsibility|warranty)\b|"
    r"\b(?:under|with)\s+no\s+(?:obligation|duty)\b|"
    r"\bin\s+no\s+event\b|\bunder\s+no\s+circumstances\b|\bno\s+event\b|"
    r"\bno\s+(?:obligation|duty|warranty|indemnity|liability|party)\b|"
    r"\bnothing\b[^.!?;]{0,60}\b(?:shall|will|must|requires?|obligates?)\b|"
    r"\bneither\s+(?:party|of\s+the\s+parties)\b|"
    r"\bnor\s+shall\b|\bnever\b|\bn't\b|"
    r"\bwithout\s+(?:any\s+)?(?:obligation|duty|warranty)\b)",
    re.IGNORECASE,
)
_DISCLAIMER_RE = re.compile(
    r"\b(?:disclaim\w*|exclud(?:e|es|ed|ing)|as\s+is|"
    r"without\s+warrant\w*|no\s+warrant\w*)\b",
    re.IGNORECASE,
)
_OBLIGATION_BOUNDARY_RE = re.compile(
    r"[.!?;\n]|\b(?:but|however|nevertheless|nonetheless)\b",
    re.IGNORECASE,
)
_GOVERNING_LAW_HEDGE_RE = re.compile(
    r"\b(?:may|might|could|would|should|purportedly|allegedly|arguably)\b"
    r"[^.!?;]{0,32}$",
    re.IGNORECASE,
)


def _obligation_prefix(text: str, verb_start: int, window: int = 96) -> str:
    """Text immediately governing ``verb_start`` within its own obligation.

    Sentence terminators and contrastive conjunctions bound the prefix so a
    negative in an earlier statement ("does not warrant X. Supplier warrants Y")
    or an unrelated contrastive clause ("not required to mediate, but is
    governed by ...") cannot erase a later affirmative obligation.
    """
    prefix = text[max(0, verb_start - window) : verb_start]
    boundaries = list(_OBLIGATION_BOUNDARY_RE.finditer(prefix))
    if boundaries:
        prefix = prefix[boundaries[-1].end() :]
    return prefix


def _negated_or_disclaimed(text: str, verb_start: int, window: int = 96) -> bool:
    """Conservative local check: negation/disclaimer in the same obligation."""
    prefix = _obligation_prefix(text, verb_start, window)
    return bool(_NEGATION_RE.search(prefix) or _DISCLAIMER_RE.search(prefix))


def _sentences(text: str) -> list[tuple[int, int]]:
    """Half-open sentence ranges (terminator excluded from sentence body)."""
    ranges: list[tuple[int, int]] = []
    start = 0
    for match in re.finditer(r"[.!?;]", text):
        end = match.start()
        seg_start = start
        while seg_start < end and text[seg_start].isspace():
            seg_start += 1
        if seg_start < end:
            ranges.append((seg_start, end))
        start = match.end()
    seg_start = start
    while seg_start < len(text) and text[seg_start].isspace():
        seg_start += 1
    if seg_start < len(text):
        ranges.append((seg_start, len(text)))
    return ranges


def _find(pattern: str, text: str, start: int = 0, end: int | None = None):
    return list(re.finditer(pattern, text[start:end], re.IGNORECASE))


def _linked(text: str, a: tuple[int, int], b: tuple[int, int]) -> bool:
    lo, hi = min(a[0], b[0]), max(a[1], b[1])
    return not re.search(r"[.!?;]", text[lo:hi])


def _defined_terms(clauses, excluding_id: int) -> set[str]:
    terms: set[str] = set()
    for clause in clauses:
        if clause.id == excluding_id:
            continue
        for match in _DEFINED_RE.finditer(clause.text):
            term = match.group(1) or match.group(2)
            if term:
                terms.add(" ".join(term.split()).casefold())
    return terms


def _term_defined_elsewhere(term: str | None, ctx: _Context) -> bool:
    if not term:
        return False
    return " ".join(term.split()).casefold() in ctx.defined_terms


def _role_match(text: str):
    return _ROLE_RE.search(text)


def _cross_refs(ctx: _Context, start: int = 0, end: int | None = None):
    """Section/article references with resolution status in this analysis."""
    text = ctx.clause.text
    end = len(text) if end is None else end
    refs = []
    for match in _SECTION_REF_RE.finditer(text, start, end):
        number = match.group(1)
        targets = ctx.by_number.get(number.strip().casefold().lstrip("0") or number, [])
        if not targets:
            targets = [c for n, cs in ctx.by_number.items() if n == number.casefold() for c in cs]
        refs.append(
            {
                "range": (match.start(), match.end()),
                "number": number,
                "targets": list(targets),
                "resolved": len(targets) == 1,
            }
        )
    vague = [
        (m.start(), m.end()) for m in _VAGUE_REF_RE.finditer(text, start, end)
    ]
    return refs, vague


def _spec_for_match(ctx: _Context, match, condition: str, clause=None) -> _Spec:
    return _Spec(match.start(), match.end(), condition, clause or ctx.clause)


def _target_spec(target, pattern, condition: str) -> _Spec | None:
    """Evidence spec in the TARGET clause's own text coordinates (M2 S6).

    ``pattern`` is either a regex string or a callable returning a match/None.
    A missing match returns None so callers can apply uncertainty/suppression
    instead of substituting referring-clause text for target evidence.
    """
    if callable(pattern):
        match = pattern(target.text)
    else:
        match = re.search(pattern, target.text, re.IGNORECASE)
    if not match:
        return None
    return _Spec(match.start(), match.end(), condition, target)


def _assert_clause_owned(ctx: _Context, clause) -> None:
    """Reject cross-reference targets from another analysis (M2 ownership)."""
    if clause is ctx.clause:
        return
    clause_analysis_id = getattr(clause, "analysis_id", None)
    if (
        clause_analysis_id is not None
        and ctx.analysis_id is not None
        and clause_analysis_id != ctx.analysis_id
    ):
        raise RiskEngineError("Cross-reference target belongs to a different clause analysis.")
    if not any(candidate is clause for candidate in ctx.clauses):
        raise RiskEngineError("Cross-reference target is not part of the assessed analysis.")


# --------------------------------------------------------------------------- #
# Span mapping: clause-text range -> original block fragments
# --------------------------------------------------------------------------- #
def _clause_segments(clause) -> list[tuple[int, int, object, object]]:
    """(clause_text_start, clause_text_end, span, block) per span, in join order."""
    spans = sorted(clause.source_spans, key=lambda s: s.span_order)
    if not spans:
        raise RiskEngineError(f"Clause {clause.id} has no source spans.")
    segments = []
    cursor = 0
    for index, span in enumerate(spans):
        block = span.source_block
        if block is None:
            raise RiskEngineError(f"Clause {clause.id} span {span.id} has no source block.")
        if span.start_char < 0 or span.end_char <= span.start_char or span.end_char > len(block.text):
            raise RiskEngineError(f"Clause {clause.id} span {span.id} offsets are invalid.")
        slice_text = block.text[span.start_char : span.end_char]
        segments.append((cursor, cursor + len(slice_text), span, block))
        cursor += len(slice_text)
        if index < len(spans) - 1:
            cursor += 1  # the "\n" join character belongs to no block
    joined = "\n".join(
        span.source_block.text[span.start_char : span.end_char] for span in spans
    )
    if joined != clause.text:
        raise RiskEngineError(f"Clause {clause.id} text does not match its source spans.")
    return segments


def _evidence_for_range(ctx: _Context, spec: _Spec) -> list[EvidenceDraft]:
    effective = spec.clause
    _assert_clause_owned(ctx, effective)
    segments = _clause_segments(effective)
    drafts: list[EvidenceDraft] = []
    for seg_start, seg_end, span, block in segments:
        lo = max(spec.start, seg_start)
        hi = min(spec.end, seg_end)
        if lo >= hi:
            continue
        start_char = span.start_char + (lo - seg_start)
        end_char = span.start_char + (hi - seg_start)
        if block.extraction_id != ctx.extraction_id:
            raise RiskEngineError("Evidence block belongs to a different extraction.")
        drafts.append(
            EvidenceDraft(
                source_clause_id=None if effective.id == ctx.clause.id else effective.id,
                source_extraction_id=block.extraction_id,
                source_block_id=block.id,
                start_char=start_char,
                end_char=end_char,
                excerpt=block.text[start_char:end_char],
                condition_code=spec.condition,
                page_number=block.page_number,
            )
        )
    return drafts


def _fingerprint(finding_clause_id: int, rule_id: str, category: str,
                 drafts: list[EvidenceDraft], effective_clause_id: int) -> str:
    tuples = sorted(
        (
            str(d.source_clause_id if d.source_clause_id is not None else effective_clause_id),
            str(d.source_block_id),
            str(d.start_char),
            str(d.end_char),
            d.condition_code,
        )
        for d in drafts
    )
    canonical = "|".join([rule_id, _RULE_VERSION, category, str(finding_clause_id)] + [";".join(t) for t in tuples])
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _finalize(ctx: _Context, cand: _Candidate, *, rule_id: str, category: str,
              severity: str, explanation: str) -> FindingDraft | None:
    if cand.suppress:
        return None
    drafts: list[EvidenceDraft] = []
    seen: set[tuple] = set()
    for spec in cand.specs:
        for draft in _evidence_for_range(ctx, spec):
            key = (draft.source_block_id, draft.start_char, draft.end_char, draft.condition_code)
            if key in seen:
                continue
            seen.add(key)
            drafts.append(draft)
    if not drafts:
        return None  # unmappable evidence: never a confirmed finding (M1 S4)
    confidence = cand.confidence
    uncertainties = set(cand.uncertainties)
    if getattr(ctx.clause, "uncertain", False):
        uncertainties.add("INCOMPLETE_OR_LOW_QUALITY_SOURCE")
        if confidence == "strong":
            confidence = "moderate"
    if confidence == "weak":
        return None
    ordered = tuple(sorted(uncertainties & UNCERTAINTY_CODES))
    return FindingDraft(
        clause_id=ctx.clause.id,
        clause_analysis_id=ctx.clause_analysis_id,
        rule_id=rule_id,
        rule_version=_RULE_VERSION,
        category=category,
        explanation=explanation,
        matched_conditions=tuple(dict.fromkeys(cand.conditions)),
        provisional_severity=severity,
        confidence=confidence,
        uncertainty_codes=ordered,
        evidence=tuple(drafts),
        fingerprint=_fingerprint(ctx.clause.id, rule_id, category, drafts, ctx.clause.id),
    )


def _downgrade(cand: _Candidate, code: str) -> None:
    cand.uncertainties.add(code)
    if cand.confidence == "strong":
        cand.confidence = "moderate"


# --------------------------------------------------------------------------- #
# Rules (M1 catalog). Each returns _Candidate | None.
# --------------------------------------------------------------------------- #
def _rule_liab(ctx: _Context) -> _Candidate | None:
    text = ctx.clause.text
    cand = _Candidate()
    cap_re = (
        r"\b(?:shall not exceed|will not exceed|not exceed|does not exceed|capped at|"
        r"maximum (?:aggregate )?liability|aggregate liability[^.!?;]{0,30}(?:shall|will) not exceed|"
        r"in no event[^.!?;]{0,40}liable|not be liable for|no liability for|shall not be liable(?: for)?|"
        r"liability[^.!?;]{0,30}(?:is|shall be) (?:limited|capped))\b"
    )
    damages_re = r"\b(?:consequential|indirect|incidental|punitive|special|exemplary) damages\b|\blost profits\b|\bloss of profits\b"
    scope_re = (
        r"\b(?:aggregate|total|fees (?:paid|payable)|charges paid|amounts paid|under this agreement|"
        r"arising (?:under|from)|per claim|preceding \w+ months|prior \w+ months|\$\s*\d)\b"
    )
    found = False
    for s, e in _sentences(text):
        sent = text[s:e]
        if not re.search(r"\bliabilit\w*\b|\bliable\b", sent, re.IGNORECASE):
            continue
        cap = re.search(cap_re, sent, re.IGNORECASE)
        dmg = re.search(damages_re, sent, re.IGNORECASE)
        if not cap and not dmg:
            continue
        found = True
        hit = cap or dmg
        cand.conditions.append("liability_allocation")
        cand.specs.append(_Spec(s + hit.start(), s + hit.end(), "operative_limitation", ctx.clause))
        if dmg:
            cand.conditions.append("damages_exclusion_stated")
        scope = re.search(scope_re, sent, re.IGNORECASE)
        if scope:
            cand.conditions.append("scope_or_cap_base_stated")
            cand.specs.append(_Spec(s + scope.start(), s + scope.end(), "scope_or_cap_base", ctx.clause))
        if not _role_match(sent) and not _role_match(text):
            _downgrade(cand, "AMBIGUOUS_PARTY_REFERENCE")
        break
    if not found:
        if re.search(r"\bliabilit\w*\b", text, re.IGNORECASE) and re.search(r"\bcap\b", text, re.IGNORECASE):
            weak = _Candidate(confidence="weak")
            weak.uncertainties.add("AMBIGUOUS_SCOPE_OR_TRIGGER")
            return weak
        return None
    if "scope_or_cap_base_stated" not in cand.conditions and "damages_exclusion_stated" not in cand.conditions:
        # Limitation asserted but neither its scope/base nor an excluded class is
        # identifiable: the operative scope is essential and unclear -> Weak.
        cand.confidence = "weak"
        cand.uncertainties.add("AMBIGUOUS_SCOPE_OR_TRIGGER")
        return cand
    refs, vague = _cross_refs(ctx)
    carve = re.search(r"\b(?:except|carve-?out|does not apply|shall not apply|not apply)\b", text, re.IGNORECASE)
    if carve:
        local_refs = [r for r in refs if abs(r["range"][0] - carve.start()) < 120]
        if local_refs:
            ref = local_refs[0]
            if ref["resolved"]:
                target = ref["targets"][0]
                cand.conditions.append("carve_out_stated")
                spec = _target_spec(
                    target,
                    r"\b(?:except|carve-?out|does not apply|shall not apply|not apply)\b[^.!?;]{0,80}",
                    "carve_out_stated",
                )
                if spec is None:
                    # The target exists but does not contain the referenced
                    # carve-out text: never substitute the referring clause.
                    _downgrade(cand, "AMBIGUOUS_CROSS_REFERENCE")
                else:
                    cand.specs.append(spec)
                    if cand.confidence == "strong":
                        cand.confidence = "moderate"
            else:
                _downgrade(cand, "AMBIGUOUS_CROSS_REFERENCE")  # bounded: limitation itself explicit
        elif any(abs(v[0] - carve.start()) < 80 for v in vague):
            _downgrade(cand, "AMBIGUOUS_CROSS_REFERENCE")
    return cand


def _rule_indem(ctx: _Context) -> _Candidate | None:
    text = ctx.clause.text
    duty_re = (
        r"\b(?:shall|will|must|agrees to|hereby agrees to|undertakes to)\b"
        r"[^.!?;]{0,60}?\b(defend and indemnify|indemnify and defend|"
        r"indemnify and hold harmless|defend|indemnify|hold harmless|reimburse)\b"
    )
    covered_re = r"\b(?:claims?|loss(?:es)?|damages|liabilities|third[- ]party)\b"
    for s, e in _sentences(text):
        sent = text[s:e]
        for duty in re.finditer(duty_re, sent, re.IGNORECASE):
            if _negated_or_disclaimed(sent, duty.start(1)):
                # "shall not indemnify" is not an affirmative indemnity duty.
                continue
            covered = re.search(covered_re, sent, re.IGNORECASE)
            role = _role_match(sent)
            if not covered:
                return _Candidate(
                    confidence="weak", uncertainties={"AMBIGUOUS_SCOPE_OR_TRIGGER"}
                )
            if not role:
                # Bearer/beneficiary unresolved: essential -> Weak (suppressed, M1).
                return _Candidate(
                    confidence="weak", uncertainties={"AMBIGUOUS_PARTY_REFERENCE"}
                )
            cand = _Candidate()
            cand.conditions += ["indemnity_duty", "covered_claims_stated"]
            cand.specs.append(
                _Spec(s + duty.start(1), s + duty.end(1), "indemnity_duty", ctx.clause)
            )
            cand.specs.append(
                _Spec(s + covered.start(), s + covered.end(), "covered_claims", ctx.clause)
            )
            if _term_defined_elsewhere(role.group(0), ctx):
                _downgrade(cand, "AMBIGUOUS_PARTY_REFERENCE")
            refs, vague = _cross_refs(ctx)
            if refs and not any(r["resolved"] for r in refs):
                # Procedure detail only; duty itself explicit.
                _downgrade(cand, "AMBIGUOUS_CROSS_REFERENCE")
            return cand
    if re.search(r"\bindemnif\w*\b|\bhold harmless\b", text, re.IGNORECASE):
        return _Candidate(confidence="weak", uncertainties={"AMBIGUOUS_SCOPE_OR_TRIGGER"})
    return None


_RENEWAL_UNIT = (
    r"(?:(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d+)"
    r"[- ]?(?:year|month|day)s?|"
    r"\d+\s*(?:years?|months?|days?))"
)
_RENEWAL_PERIOD_RES = (
    re.compile(
        r"\brenew(?:s|ed|ing)?(?:\s+automatically)?\s+for\s+"
        + r"(?:(?:a|an)\s+)?(?:(?:successive|additional|further|another)\s+)?"
        + r"(?:" + _RENEWAL_UNIT + r")"
        + r"(?:\s+(?:terms?|periods?))?"
        + r"|"
        + r"\brenew(?:s|ed|ing)?(?:\s+automatically)?\s+for\s+"
        + r"(?:successive|additional|further|another)\s+(?:terms?|periods?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\brenewal\s+(?:period|term)\s+"
        + r"(?:(?:of|is|shall\s+be|will\s+be)\s+)?"
        + r"(?:(?:a|an)\s+)?(?:(?:successive|additional|further|another)\s+)?"
        + r"(?:" + _RENEWAL_UNIT + r")"
        + r"(?:\s+(?:terms?|periods?))?",
        re.IGNORECASE,
    ),
)
_NOTICE_RE = re.compile(
    r"(?:\b(?:give|gives|giving|provide|provides|provided|deliver|delivers|delivered|"
    r"with|upon)\s+)?"
    r"(?:(?:at\s+least|not\s+less\s+than)\s+)?"
    r"\b\d+\s*(?:days?|months?|years?)(?:['\u2019]s?)?\s*"
    r"(?:(?:prior|advance)\s+)?(?:written\s+)?notice\b"
    r"|"
    r"\b\d+\s*(?:days?|months?|years?)\s+(?:before|prior\s+to)\s+"
    r"(?:the\s+)?(?:expiration|end\s+of\s+(?:the\s+)?(?:(?:then[- ])?current\s+)?"
    r"(?:term|renewal\s+term))\b"
    r"|"
    r"\bnotice\b[^.!?;]{0,40}?\b\d+\s*(?:days?|months?|years?)\b"
    r"|"
    r"\b(?:may\s+terminate|terminate\s+upon|elects?\s+not\s+to\s+renew)\b",
    re.IGNORECASE,
)


def _overlaps(first, second) -> bool:
    return first.start() < second.end() and second.start() < first.end()


def _renewal_period_match(text: str):
    """First renewal duration that is not a notice window."""
    notices = list(_NOTICE_RE.finditer(text))
    for pattern in _RENEWAL_PERIOD_RES:
        for match in pattern.finditer(text):
            if not any(_overlaps(match, notice) for notice in notices):
                return match
    return None


def _notice_match(text: str):
    return _NOTICE_RE.search(text)


def _rule_term(ctx: _Context) -> _Candidate | None:
    text = ctx.clause.text
    renew_re = (
        r"\b(?:automatically\s+renews?|renews?\s+automatically|renews?\s+for|"
        r"renew(?:s|ed)?\s+for\s+(?:successive|additional|a|an|one|two|\d+)|"
        r"successive\s+\w*\s*(?:terms?|periods?)[^.!?;]{0,40}renew|will renew|shall renew)\b"
    )
    renew = re.search(renew_re, text, re.IGNORECASE)
    if not renew:
        if re.search(r"\brenew\w*\b", text, re.IGNORECASE):
            return _Candidate(confidence="weak", uncertainties={"AMBIGUOUS_SCOPE_OR_TRIGGER"})
        return None
    cand = _Candidate()
    conditions = ["renewal_mechanism"]
    cand.specs.append(_Spec(renew.start(), renew.end(), "renewal_mechanism", ctx.clause))
    period = _renewal_period_match(text)
    notice = _notice_match(text)
    refs, vague = _cross_refs(ctx)
    if period:
        cand.specs.append(_Spec(period.start(), period.end(), "renewal_period", ctx.clause))
        conditions.append("renewal_period_stated")
    if notice:
        cand.specs.append(_Spec(notice.start(), notice.end(), "notice_or_trigger", ctx.clause))
        conditions.append("notice_or_trigger_stated")
    if period and notice:
        cand.conditions = conditions
        return cand
    # Missing period or notice: may a resolved cross-reference supply it?
    resolved = [r for r in refs if r["resolved"]]
    if resolved and (period or notice):
        ref = resolved[0]
        target = ref["targets"][0]
        matcher = _notice_match if not notice else _renewal_period_match
        spec = _target_spec(target, matcher, "cross_reference_target")
        if spec is None:
            # The target exists but does not contain the missing essential term.
            # Never substitute the referring clause's citation text.
            out = _Candidate(suppress=True)
            out.uncertainties.add("AMBIGUOUS_CROSS_REFERENCE")
            return out
        cand.specs.append(spec)
        conditions.append("cross_reference_resolved")
        cand.conditions = conditions
        cand.confidence = "moderate"
        return cand
    if not period and not notice:
        return _Candidate(confidence="weak", uncertainties={"AMBIGUOUS_SCOPE_OR_TRIGGER"})
    # One of period/notice present, the other depends on an unresolved or vague
    # reference ("as provided above"): essential -> suppressed (M1 ambiguous).
    if vague or refs:
        out = _Candidate(suppress=True)
        out.uncertainties.add("AMBIGUOUS_CROSS_REFERENCE")
        return out
    # No reference is made: the explicit mechanism and timing term still stand,
    # but the missing duration/trigger is a bounded uncertainty (never invented).
    cand.conditions = conditions
    cand.confidence = "moderate"
    cand.uncertainties.add("AMBIGUOUS_SCOPE_OR_TRIGGER")
    return cand


def _rule_pay(ctx: _Context) -> _Candidate | None:
    text = ctx.clause.text
    duty_re = r"\b(?:shall|will|must)\s+pay\b|\bagrees to pay\b"
    subject_re = r"\b(?:invoices?|fees?|amounts?|charges?)\b"
    timing_re = (
        r"\bwithin\s+\d+\s*days?\b|\bdue\s+(?:within\s+)?\d+\s*days?\b|"
        r"\bnet\s*\d+\b|\b\d+\s*days?\s+(?:of|after|from)\s+(?:receipt|invoice)"
    )
    late_re = (
        r"\b(?:overdue|late|unpaid)[^.!?;]{0,90}?(?:accrue|interest|fee|charge|percent|%)\b|"
        r"\baccrues?\b[^.!?;]{0,40}?\d|\binterest\b[^.!?;]{0,30}?\d"
    )
    cand = _Candidate()
    got = False
    for s, e in _sentences(text):
        sent = text[s:e]
        duty = re.search(duty_re, sent, re.IGNORECASE)
        if not duty:
            continue
        subject = re.search(subject_re, sent, re.IGNORECASE)
        timing = re.search(timing_re, sent, re.IGNORECASE) or re.search(timing_re, text, re.IGNORECASE)
        late = re.search(late_re, sent, re.IGNORECASE) or re.search(late_re, text, re.IGNORECASE)
        if not subject:
            return _Candidate(confidence="weak", uncertainties={"AMBIGUOUS_SCOPE_OR_TRIGGER"})
        if not timing and not late:
            # "due promptly" style: no measurable timing -> Weak (suppressed).
            return _Candidate(confidence="weak", uncertainties={"AMBIGUOUS_SCOPE_OR_TRIGGER"})
        got = True
        cand.conditions.append("pay_obligation_stated")
        cand.specs.append(_Spec(s + duty.start(), s + duty.end(), "pay_obligation", ctx.clause))
        cand.specs.append(_Spec(s + subject.start(), s + subject.end(), "pay_subject", ctx.clause))
        if timing:
            cand.conditions.append("due_timing_stated")
            m_in = re.search(timing_re, sent, re.IGNORECASE)
            if m_in:
                cand.specs.append(_Spec(s + m_in.start(), s + m_in.end(), "due_timing", ctx.clause))
            else:
                m = re.search(timing_re, text, re.IGNORECASE)
                cand.specs.append(_Spec(m.start(), m.end(), "due_timing", ctx.clause))
        if late:
            cand.conditions.append("late_charge_stated")
            m_in = re.search(late_re, sent, re.IGNORECASE)
            if m_in:
                cand.specs.append(_Spec(s + m_in.start(), s + m_in.end(), "late_charge", ctx.clause))
            else:
                m = re.search(late_re, text, re.IGNORECASE)
                cand.specs.append(_Spec(m.start(), m.end(), "late_charge", ctx.clause))
        role = _role_match(sent[: duty.start()]) or _role_match(sent)
        if not role:
            _downgrade(cand, "AMBIGUOUS_PARTY_REFERENCE")  # bounded: duty+timing explicit
        elif _term_defined_elsewhere(role.group(0), ctx):
            _downgrade(cand, "AMBIGUOUS_PARTY_REFERENCE")
        break
    return cand if got else None


def _rule_warr(ctx: _Context) -> _Candidate | None:
    text = ctx.clause.text
    assurance_re = r"\b(?:warrants|warrant that|warranted|guarantees|guarantee that|will conform|shall conform|conforms? to)\b"
    remedy_re = r"\b(?:repair|replace|replacement|re-perform|reperform|re-performed|refund|correct)\b[^.!?;]{0,40}?\b(?:nonconforming|defect\w*|services|products)?\b|\bwill (?:repair|replace|rebuild|refund)\b|\bshall (?:repair|replace|refund)\b"
    remedy_simple = r"\b(?:repair|replacement|re-perform|reperform|refund)\b"
    subject_re = r"\b(?:services|deliverables|products|work|specification|exhibit|materials)\b"
    assurance = None
    for candidate in re.finditer(assurance_re, text, re.IGNORECASE):
        if _negated_or_disclaimed(text, candidate.start()):
            continue
        assurance = candidate
        break
    if not assurance:
        return None
    if not re.search(subject_re, text, re.IGNORECASE):
        return _Candidate(confidence="weak", uncertainties={"AMBIGUOUS_SCOPE_OR_TRIGGER"})
    cand = _Candidate()
    cand.conditions.append("express_assurance")
    cand.specs.append(_Spec(assurance.start(), assurance.end(), "express_assurance", ctx.clause))
    remedy = re.search(remedy_re, text, re.IGNORECASE) or re.search(remedy_simple, text, re.IGNORECASE)
    linked = False
    if remedy and remedy.group(0).strip().lower() not in {"replacement"}:
        rng = (assurance.start(), assurance.end())
        if _linked(text, rng, (remedy.start(), remedy.end())) or re.search(
            r"\b(?:and|upon notice|will|shall)\b[^.!?;]{0,30}$", text[assurance.end() : remedy.start()], re.IGNORECASE
        ):
            linked = True
    if linked and remedy:
        cand.conditions.append("linked_remedy_stated")
        cand.specs.append(_Spec(remedy.start(), remedy.end(), "linked_remedy", ctx.clause))
    role = _role_match(text[: assurance.start()] + text[assurance.end() : assurance.end() + 80])
    if not role:
        _downgrade(cand, "AMBIGUOUS_PARTY_REFERENCE")
    elif _term_defined_elsewhere(role.group(0), ctx):
        _downgrade(cand, "AMBIGUOUS_PARTY_REFERENCE")
    refs, _ = _cross_refs(ctx)
    if refs and not any(r["resolved"] for r in refs) and linked:
        _downgrade(cand, "AMBIGUOUS_CROSS_REFERENCE")
    return cand


def _rule_ip(ctx: _Context) -> _Candidate | None:
    text = ctx.clause.text
    specific_subject = r"\b(?:deliverables|work product|intellectual property|background technology|pre-existing|inventions?|software)\b|\bIP\b"
    generic_subject = r"\b(?:materials|works|content)\b"
    verbs = [
        (r"\bhereby assigns\b|\bshall assign\b|\bwill assign\b|\bassigns\b", "assignment_stated"),
        (r"\bgrants?\b[^.!?;]{0,50}?\blicen[cs]e\b|\bgranted\b[^.!?;]{0,30}?\blicen[cs]e\b|\blicen[cs]e to use\b", "license_grant_stated"),
        (r"\bowns\b|\bshall own\b|\bwill own\b|\bis the owner of\b", "ownership_allocation"),
        (r"\bretains?\b", "retention_stated"),
        (r"\bbelongs? to\b", "ownership_allocation"),
    ]
    vague_owner_re = r"\breceiving party\b|\bthe other party\b"
    cand = _Candidate()
    found = False
    owners_by_subject: dict[str, set[str]] = {}
    for s, e in _sentences(text):
        sent = text[s:e]
        spec_m = re.search(specific_subject, sent, re.IGNORECASE)
        gen_m = re.search(generic_subject, sent, re.IGNORECASE)
        subject = spec_m or gen_m
        if not subject:
            continue
        for pattern, condition in verbs:
            vm = re.search(pattern, sent, re.IGNORECASE)
            if not vm:
                continue
            if condition == "license_grant_stated" and not re.search(r"\bgrant", sent, re.IGNORECASE):
                continue
            role = _role_match(sent)
            vague = re.search(vague_owner_re, sent, re.IGNORECASE)
            if vague and not spec_m:
                # M1 ambiguous: "All materials shall belong to the receiving party."
                return _Candidate(confidence="weak", uncertainties={"AMBIGUOUS_PARTY_REFERENCE", "AMBIGUOUS_SCOPE_OR_TRIGGER"})
            if not role and condition != "retention_stated":
                continue
            if not spec_m and not role:
                continue
            found = True
            cand.conditions.append(condition)
            cand.conditions.append("subject_identified")
            cand.specs.append(_Spec(s + vm.start(), s + vm.end(), condition, ctx.clause))
            cand.specs.append(_Spec(s + subject.start(), s + subject.end(), "subject_identified", ctx.clause))
            if role and condition in {"ownership_allocation", "assignment_stated"}:
                owners_by_subject.setdefault(subject.group(0).casefold(), set()).add(role.group(0).casefold())
            if role and _term_defined_elsewhere(role.group(0), ctx):
                _downgrade(cand, "AMBIGUOUS_PARTY_REFERENCE")
            break
    if not found:
        if re.search(r"\blicen[cs]e\b|\bintellectual property\b|\bowns?\b", text, re.IGNORECASE):
            return _Candidate(confidence="weak", uncertainties={"AMBIGUOUS_SCOPE_OR_TRIGGER"})
        return None
    if any(len(owners) > 1 for owners in owners_by_subject.values()):
        _downgrade(cand, "CONFLICTING_PROVISIONS")
    cand.conditions = list(dict.fromkeys(cand.conditions))
    return cand


def _rule_data(ctx: _Context) -> _Candidate | None:
    text = ctx.clause.text
    protected_re = r"\bconfidential information\b|\bpersonal (?:data|information)\b|\bprotected information\b"
    duty_patterns = [
        r"\b(?:shall|will|must)\b[^.!?;]{0,50}?\bnot disclose\b",
        r"\bnot disclose\b",
        r"\buse solely\b|\bsolely to perform\b|\bonly to perform\b|\buse only\b",
        r"\bwill use\b[^.!?;]{0,60}?\bonly\b",
        r"\bshall protect\b|\bmust protect\b|\breturn\b[^.!?;]{0,40}?\bdelete\b",
        r"\bdisclose\b[^.!?;]{0,40}?\bexcept\b",
    ]
    cand = _Candidate()
    for s, e in _sentences(text):
        sent = text[s:e]
        prot = re.search(protected_re, sent, re.IGNORECASE)
        if not prot:
            continue
        duty = None
        for pattern in duty_patterns:
            duty = re.search(pattern, sent, re.IGNORECASE)
            if duty:
                break
        if not duty:
            continue
        role = _role_match(sent)
        if not role:
            return _Candidate(confidence="weak", uncertainties={"AMBIGUOUS_PARTY_REFERENCE"})
        cand.conditions += ["protected_information_stated", "handling_duty_stated"]
        cand.specs.append(_Spec(s + prot.start(), s + prot.end(), "protected_information", ctx.clause))
        cand.specs.append(_Spec(s + duty.start(), s + duty.end(), "handling_duty", ctx.clause))
        if prot.group(0).strip().lower() == "confidential information" and prot.group(0)[:1].isupper():
            if not _term_defined_elsewhere("Confidential Information", ctx) and not re.search(
                r'["\u201c]confidential information["\u201d]\s+(?:means|shall mean)', text, re.IGNORECASE
            ):
                _downgrade(cand, "AMBIGUOUS_CROSS_REFERENCE")
        return cand
    if re.search(r"\binformation\b[^.!?;]{0,40}?\bdisclosed\b|\bdisclosed as required\b", text, re.IGNORECASE):
        return _Candidate(confidence="weak", uncertainties={"AMBIGUOUS_SCOPE_OR_TRIGGER", "AMBIGUOUS_PARTY_REFERENCE"})
    return None


_PROCEDURE_RE = re.compile(
    r"\bbinding\s+arbitration\b|"
    r"\barbitration\s+(?:in|before|under|shall|will|proceeding|administered|conducted|held)\b|"
    r"\b(?:shall|will)\s+be\s+(?:finally\s+)?resolved\s+by\s+(?:binding\s+)?"
    r"(?:arbitration|mediation|courts?)\b|"
    r"\b(?:arbitration|mediation)\b[^.!?;]{0,50}\b"
    r"(?:administered|conducted|held|seated|commenced)\b|"
    r"\bdisputes?\b[^.!?;]{0,60}\b(?:arbitration|mediation|courts?|litigation)\b|"
    r"\bvenue\b[^.!?;]{0,80}\b"
    r"(?:disputes?|claims?|actions?|proceedings?|litigation|arbitration|courts?)\b|"
    r"\b(?:disputes?|claims?|actions?|proceedings?|litigation|arbitration)\b"
    r"[^.!?;]{0,80}\bvenue\b|"
    r"\b(?:legal\s+)?proceedings?\b[^.!?;]{0,80}\bcourts?\b|"
    r"\bcourts?\b[^.!?;]{0,80}\b(?:legal\s+)?proceedings?\b|"
    r"\b(?:submit(?:s|ted)?|jurisdiction|disputes?|claims?|proceedings?|actions?)\b"
    r"[^.!?;]{0,80}\bcourts?\s+of\b|"
    r"\bwaiv(?:e|es|ed)\b[^.!?;]{0,40}\bjury\s+trial\b|"
    r"\b(?:forum\s+selection|exclusive\s+jurisdiction)\b",
    re.IGNORECASE,
)


def _dispute_procedure_match(text: str):
    return _PROCEDURE_RE.search(text)


def _rule_disp(ctx: _Context) -> _Candidate | None:
    text = ctx.clause.text
    gov_re = (
        r"\bgoverned by\b[^.!?;]{0,60}?\blaws?\s+of\b|"
        r"\bgoverning law\b[^.!?;]{0,40}?\b(?:is|shall be)\b[^.!?;]{0,40}?\blaws?\b"
    )
    cand = _Candidate()
    gov = None
    for candidate in re.finditer(gov_re, text, re.IGNORECASE):
        if _negated_or_disclaimed(text, candidate.start()):
            continue
        if _GOVERNING_LAW_HEDGE_RE.search(
            _obligation_prefix(text, candidate.start())
        ):
            continue
        gov = candidate
        break
    proc = None
    for candidate in _PROCEDURE_RE.finditer(text):
        # The word "venue" alone is not a dispute-resolution context, and a
        # negated procedure ("shall not be resolved by arbitration") is not one.
        if _negated_or_disclaimed(text, candidate.start()):
            continue
        if _NEGATION_RE.search(text[candidate.start() : candidate.end()]):
            continue
        proc = candidate
        break
    if not gov and not proc:
        if re.search(r"\bproceedings?\b[^.!?;]{0,50}?\bthere\b|\bdisputes?\b", text, re.IGNORECASE):
            return _Candidate(confidence="weak", uncertainties={"AMBIGUOUS_SCOPE_OR_TRIGGER"})
        return None
    if gov:
        cand.conditions.append("governing_law_selection")
        cand.specs.append(_Spec(gov.start(), gov.end(), "governing_law_selection", ctx.clause))
    if proc:
        cand.conditions.append("dispute_procedure_stated")
        cand.specs.append(_Spec(proc.start(), proc.end(), "dispute_procedure", ctx.clause))
        refs, _ = _cross_refs(ctx)
        resolved = [r for r in refs if r["resolved"]]
        unresolved = [r for r in refs if not r["resolved"]]
        if resolved and re.search(
            r"\b(?:as set forth in|pursuant to|in accordance with)\b[^.!?;]{0,40}?"
            r"(?:section|article)\b",
            text,
            re.IGNORECASE,
        ):
            ref = resolved[0]
            spec = _target_spec(
                ref["targets"][0], _dispute_procedure_match, "cross_reference_target"
            )
            if spec is None:
                # Target resolved but contains no procedure text: keep the
                # explicit referring duty, flag the unresolved detail, and do
                # not substitute the referring clause's citation text.
                _downgrade(cand, "AMBIGUOUS_CROSS_REFERENCE")
            else:
                cand.specs.append(spec)
                cand.conditions.append("cross_reference_resolved")
                if cand.confidence == "strong":
                    cand.confidence = "moderate"
        elif unresolved:
            _downgrade(cand, "AMBIGUOUS_CROSS_REFERENCE")
    return cand


_RULES = (
    ("RISK-LIAB-01", "liability_exclusions", "medium", _rule_liab,
     "Provision states an express liability cap, limitation, or damages exclusion with stated scope."),
    ("RISK-INDEM-01", "indemnification", "medium", _rule_indem,
     "Provision states an express duty to defend, indemnify, hold harmless, or reimburse for covered claims or losses."),
    ("RISK-TERM-01", "termination_renewal", "medium", _rule_term,
     "Provision states a renewal mechanism with its period and/or notice trigger."),
    ("RISK-PAY-01", "payment_financial_terms", "low", _rule_pay,
     "Provision states an operative payment obligation with explicit due timing or a late-charge term."),
    ("RISK-WARR-01", "warranties_remedies", "low", _rule_warr,
     "Provision states an express warranty or conformity assurance" + " and a linked remedy where stated."),
    ("RISK-IP-01", "intellectual_property", "medium", _rule_ip,
     "Provision states an operative ownership, assignment, retention, or license allocation for identified material."),
    ("RISK-DATA-01", "confidentiality_data_handling", "low", _rule_data,
     "Provision identifies protected information and states a use, disclosure, protection, return, or deletion duty."),
    ("RISK-DISP-01", "dispute_resolution_governing_law", "low", _rule_disp,
     "Provision states an express governing-law selection and/or dispute procedure as written."),
)


def _evidence_identity(finding: FindingDraft) -> frozenset[tuple[int, int, int, int]]:
    """Source-span identity, ignoring condition vocabulary (M1 distinct evidence)."""
    return frozenset(
        (
            evidence.source_clause_id
            if evidence.source_clause_id is not None
            else finding.clause_id,
            evidence.source_block_id,
            evidence.start_char,
            evidence.end_char,
        )
        for evidence in finding.evidence
    )


def _distinct_evidence_findings(findings: list[FindingDraft]) -> list[FindingDraft]:
    """Keep multi-category findings only when their evidence is distinct.

    Identical evidence sets are not distinct (the first deterministic rule
    wins); a proper subset has no unique fragment and is dropped; partial
    overlap is retained only because each finding still contributes at least
    one source span the other does not use.
    """
    identities = [_evidence_identity(finding) for finding in findings]
    kept: list[FindingDraft] = []
    kept_identities: list[frozenset[tuple[int, int, int, int]]] = []
    for index, finding in enumerate(findings):
        identity = identities[index]
        if not identity:
            continue
        if any(identity == seen for seen in kept_identities):
            continue
        if any(identity < other for other_index, other in enumerate(identities) if other_index != index):
            # Proper subset: the finding has no distinct source fragment.
            continue
        kept.append(finding)
        kept_identities.append(identity)
    return kept


def evaluate_clause_analysis(clauses, *, clause_analysis_id: int, source_extraction_id: int) -> EngineResult:
    """Evaluate every clause of one completed analysis. Pure/read-only.

    Raises RiskEngineError if a candidate clause's spans cannot be mapped to
    original block text owned by ``source_extraction_id``.
    """
    clause_list = list(clauses)
    by_number: dict[str, list] = {}
    for clause in clause_list:
        number = (getattr(clause, "clause_number", None) or "").strip().casefold()
        if number:
            by_number.setdefault(number, []).append(clause)
    findings: list[FindingDraft] = []
    suppressed_weak = 0
    suppressed_essential = 0
    for clause in clause_list:
        segment_type = getattr(clause, "segment_type", None)
        if getattr(segment_type, "value", segment_type) == "unassigned":
            continue  # retained unassigned text is not a confirmed clause (Phase 3)
        ctx = _Context(
            clause=clause,
            clauses=clause_list,
            by_number=by_number,
            defined_terms=_defined_terms(clause_list, clause.id),
            clause_analysis_id=clause_analysis_id,
            extraction_id=source_extraction_id,
            analysis_id=getattr(clause, "analysis_id", None) or clause_analysis_id,
        )
        clause_findings: list[FindingDraft] = []
        for rule_id, category, severity, fn, explanation in _RULES:
            cand = fn(ctx)
            if cand is None:
                continue
            if cand.suppress:
                suppressed_essential += 1
                continue
            if cand.confidence == "weak":
                suppressed_weak += 1
                continue
            draft = _finalize(ctx, cand, rule_id=rule_id, category=category,
                              severity=severity, explanation=explanation)
            if draft is None:
                if cand.confidence == "weak":
                    suppressed_weak += 1
                else:
                    suppressed_essential += 1
                continue
            clause_findings.append(draft)
        # Distinct-evidence multi-category rule (M1): one finding per rule is
        # already guaranteed; additionally remove duplicate evidence sets and
        # findings whose evidence is wholly contained in another's.
        clause_findings.sort(key=lambda d: (d.rule_id,))
        findings.extend(_distinct_evidence_findings(clause_findings))
    findings.sort(key=lambda d: (d.clause_id, d.rule_id))
    return EngineResult(
        findings=tuple(findings),
        suppressed_weak=suppressed_weak,
        suppressed_essential=suppressed_essential,
    )
