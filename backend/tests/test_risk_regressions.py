"""M3 correction regressions: negation, renewal/notice separation, dispute
context, cross-reference evidence ownership, and distinct multi-category
evidence.

These tests are written against the approved M1/M2 behaviour: a negative
obligation is never an affirmative finding, a notice window is never a renewal
duration, a bare "venue" mention is not a dispute-resolution procedure, a
cross-reference must cite the target clause's original source block, and
separate category findings require genuinely distinct evidence.
"""
from dataclasses import dataclass, field

import pytest

from app.risk_engine import (
    EvidenceDraft,
    FindingDraft,
    RiskEngineError,
    _distinct_evidence_findings,
    evaluate_clause_analysis,
)


@dataclass
class FakeBlock:
    id: int
    text: str
    extraction_id: int = 1
    page_number: int | None = 1


@dataclass
class FakeSpan:
    id: int
    span_order: int
    start_char: int
    end_char: int
    source_block: FakeBlock


@dataclass
class FakeClause:
    id: int
    text: str
    clause_number: str | None = None
    segment_type: str = "clause"
    uncertain: bool = False
    analysis_id: int = 7
    source_spans: list = field(default_factory=list)


def clause_from_text(
    clause_id,
    text,
    *,
    block_id=None,
    clause_number=None,
    uncertain=False,
    analysis_id=7,
    extraction_id=1,
    block_text=None,
    span_start=0,
):
    source = text if block_text is None else block_text
    block = FakeBlock(
        id=block_id or (100 + clause_id),
        text=source,
        extraction_id=extraction_id,
    )
    span = FakeSpan(
        id=1000 + clause_id,
        span_order=0,
        start_char=span_start,
        end_char=span_start + len(text),
        source_block=block,
    )
    return FakeClause(
        id=clause_id,
        text=text,
        clause_number=clause_number,
        uncertain=uncertain,
        analysis_id=analysis_id,
        source_spans=[span],
    )


def run(clauses, extraction_id=1, analysis_id=7):
    return evaluate_clause_analysis(
        clauses,
        clause_analysis_id=analysis_id,
        source_extraction_id=extraction_id,
    )


def by_rule(result):
    return {finding.rule_id: finding for finding in result.findings}


# ---------------------------------------------------------------- A. INDEM-01
@pytest.mark.parametrize(
    "text",
    [
        "Supplier shall not indemnify Customer against third-party claims.",
        "Supplier is not required to defend Customer.",
        "Supplier shall have no obligation to indemnify Customer for third-party claims.",
        "In no event shall Supplier indemnify Customer against third-party claims.",
    ],
)
def test_indem_negative_obligation_is_not_an_affirmative_finding(text):
    result = run([clause_from_text(1, text)])
    assert "RISK-INDEM-01" not in by_rule(result)


def test_indem_positive_affirmative_duty_with_evidence():
    text = "Supplier shall indemnify and defend Customer against third-party claims."
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-INDEM-01"]
    assert finding.category == "indemnification"
    assert finding.confidence == "strong"
    assert "indemnity_duty" in finding.matched_conditions
    assert "covered_claims_stated" in finding.matched_conditions
    assert finding.evidence
    for evidence in finding.evidence:
        assert evidence.excerpt == text[evidence.start_char:evidence.end_char]
    assert any("indemnify" in evidence.excerpt for evidence in finding.evidence)


# ---------------------------------------------------------------- B. WARR-01
@pytest.mark.parametrize(
    "text",
    [
        "Supplier does not warrant that the services will be uninterrupted.",
        "No warranty is made regarding uninterrupted availability.",
        "Supplier makes no warranty that the services will conform to the specifications.",
        "Supplier disclaims any warranty that the services will be uninterrupted.",
    ],
)
def test_warr_negative_or_disclaimed_warranty_is_not_affirmative(text):
    result = run([clause_from_text(1, text)])
    assert "RISK-WARR-01" not in by_rule(result)


def test_warr_positive_express_warranty():
    text = "Supplier warrants that the services will conform to the specifications."
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-WARR-01"]
    assert finding.category == "warranties_remedies"
    assert finding.confidence == "strong"
    assert "express_assurance" in finding.matched_conditions
    assert finding.evidence
    for evidence in finding.evidence:
        assert evidence.excerpt == text[evidence.start_char:evidence.end_char]
    assert any("warrants" in evidence.excerpt for evidence in finding.evidence)


def test_warr_negative_statement_does_not_hide_later_affirmative_warranty():
    text = (
        "Supplier does not warrant uninterrupted service. "
        "Supplier warrants that the services conform to Exhibit A."
    )
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-WARR-01"]
    second_start = text.index("Supplier warrants")
    assert finding.confidence == "strong"
    assert "express_assurance" in finding.matched_conditions
    assert finding.evidence
    assert all(evidence.start_char >= second_start for evidence in finding.evidence)
    assert any("warrants" in evidence.excerpt for evidence in finding.evidence)


def test_warr_affirmative_warranty_survives_later_unrelated_disclaimer():
    text = (
        "Supplier warrants that the services conform to Exhibit A. "
        "Supplier disclaims all other warranties."
    )
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-WARR-01"]
    assert "express_assurance" in finding.matched_conditions
    assert any("warrants" in evidence.excerpt for evidence in finding.evidence)
    assert all("disclaims" not in evidence.excerpt for evidence in finding.evidence)


def test_warr_multiple_statements_select_the_affirmative_warranty():
    text = (
        "Supplier does not warrant uninterrupted service. "
        "Supplier warrants that the services conform to Exhibit A. "
        "Supplier does not warrant that the deliverables will be error-free."
    )
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-WARR-01"]
    second_start = text.index("Supplier warrants")
    third_start = text.index("Supplier does not warrant that the deliverables")
    assert finding.evidence
    assert all(
        second_start <= evidence.start_char
        and evidence.end_char <= third_start
        for evidence in finding.evidence
    )


# ---------------------------------------------------------------- C. TERM-01
def test_term_notice_window_is_not_renewal_duration():
    text = (
        "This agreement automatically renews unless either party gives "
        "30 days' written notice."
    )
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-TERM-01"]
    assert "renewal_mechanism" in finding.matched_conditions
    assert "notice_or_trigger_stated" in finding.matched_conditions
    # The 30 days are a notice window, not the renewal period.
    assert "renewal_period_stated" not in finding.matched_conditions
    assert all(evidence.condition_code != "renewal_period" for evidence in finding.evidence)
    notice = [
        evidence
        for evidence in finding.evidence
        if evidence.condition_code == "notice_or_trigger"
    ]
    assert notice
    assert any("30 days" in evidence.excerpt for evidence in notice)
    # Missing renewal duration is represented, not invented or silently strong.
    assert finding.confidence == "moderate"
    assert "AMBIGUOUS_SCOPE_OR_TRIGGER" in finding.uncertainty_codes


def test_term_explicit_renewal_period_and_notice_are_extracted_separately():
    text = (
        "This Agreement automatically renews for successive one-year terms "
        "unless either party gives 60 days' written notice before expiration."
    )
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-TERM-01"]
    assert finding.confidence == "strong"
    assert "renewal_period_stated" in finding.matched_conditions
    assert "notice_or_trigger_stated" in finding.matched_conditions

    period_evidence = [
        evidence
        for evidence in finding.evidence
        if evidence.condition_code == "renewal_period"
    ]
    notice_evidence = [
        evidence
        for evidence in finding.evidence
        if evidence.condition_code == "notice_or_trigger"
    ]
    assert period_evidence
    assert notice_evidence
    assert any("one-year" in evidence.excerpt for evidence in period_evidence)
    assert all("60 days" not in evidence.excerpt for evidence in period_evidence)
    assert any("60 days" in evidence.excerpt for evidence in notice_evidence)
    assert all("one-year" not in evidence.excerpt for evidence in notice_evidence)


@pytest.mark.parametrize(
    "text",
    [
        (
            "This Agreement automatically renews for successive one-year terms "
            "unless either party gives at least 60 days' written notice."
        ),
        (
            "This Agreement renews for successive one-year terms unless either "
            "party provides notice of non-renewal at least 60 days before the end "
            "of the current term."
        ),
    ],
)
def test_term_common_notice_formulations_remain_separate(text):
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-TERM-01"]
    assert finding.confidence == "strong"
    period_evidence = [
        evidence
        for evidence in finding.evidence
        if evidence.condition_code == "renewal_period"
    ]
    notice_evidence = [
        evidence
        for evidence in finding.evidence
        if evidence.condition_code == "notice_or_trigger"
    ]
    assert any("one-year" in evidence.excerpt for evidence in period_evidence)
    assert any("60 days" in evidence.excerpt for evidence in notice_evidence)


# ---------------------------------------------------------------- D. DISP-01
def test_disp_generic_venue_for_meeting_is_not_dispute_resolution():
    result = run([
        clause_from_text(
            1, "The venue for any future meeting will be selected by the parties."
        )
    ])
    assert "RISK-DISP-01" not in by_rule(result)


def test_disp_exclusive_event_venue_is_not_dispute_resolution():
    result = run([
        clause_from_text(1, "The exclusive venue for the annual conference shall be Boston.")
    ])
    assert "RISK-DISP-01" not in by_rule(result)


@pytest.mark.parametrize(
    "text",
    [
        "The venue for the annual meeting will be selected by the parties.",
        "The signing venue is the Supplier's headquarters.",
        "The venue for the product launch will be announced later.",
        "The courts of law in Example County are independent of the parties.",
    ],
)
def test_disp_non_legal_venue_boundary_is_rejected(text):
    result = run([clause_from_text(1, text)])
    assert "RISK-DISP-01" not in by_rule(result)


def test_disp_positive_arbitration_procedure():
    text = "Any dispute arising under this agreement shall be resolved by arbitration."
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-DISP-01"]
    assert finding.category == "dispute_resolution_governing_law"
    assert "dispute_procedure_stated" in finding.matched_conditions
    for evidence in finding.evidence:
        assert evidence.excerpt == text[evidence.start_char:evidence.end_char]


@pytest.mark.parametrize(
    ("text", "expected_excerpt"),
    [
        (
            "The venue for legal proceedings arising out of this Agreement "
            "shall be Example City.",
            "legal proceedings",
        ),
        (
            "The parties submit to the exclusive jurisdiction of the courts "
            "of Example County.",
            "exclusive jurisdiction",
        ),
        (
            "The arbitration venue shall be Example City.",
            "arbitration venue",
        ),
        (
            "The venue for litigation shall be the courts of Example County.",
            "litigation",
        ),
    ],
)
def test_disp_legal_venue_categories_are_findings(text, expected_excerpt):
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-DISP-01"]
    assert "dispute_procedure_stated" in finding.matched_conditions
    assert any(expected_excerpt in evidence.excerpt for evidence in finding.evidence)


def test_disp_negated_governing_law_is_not_a_finding():
    text = "This agreement is not governed by the laws of California."
    result = run([clause_from_text(1, text)])
    assert "RISK-DISP-01" not in by_rule(result)


def test_disp_affirmative_governing_law_is_a_finding():
    text = "This Agreement is governed by the laws of California."
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-DISP-01"]
    assert "governing_law_selection" in finding.matched_conditions
    assert any(
        evidence.condition_code == "governing_law_selection"
        and "governed by" in evidence.excerpt
        for evidence in finding.evidence
    )


@pytest.mark.parametrize(
    "text",
    [
        (
            "No party is required to mediate. "
            "This Agreement is governed by the laws of California."
        ),
        (
            "The parties are not required to mediate, but this Agreement "
            "is governed by the laws of California."
        ),
    ],
)
def test_disp_affirmative_governing_law_survives_unrelated_negation(text):
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-DISP-01"]
    assert "governing_law_selection" in finding.matched_conditions


def test_disp_affirmative_governing_law_after_negated_selection_is_a_finding():
    text = (
        "This Agreement is not governed by the laws of California, "
        "but is governed by the laws of New York."
    )
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-DISP-01"]
    governing = [
        evidence
        for evidence in finding.evidence
        if evidence.condition_code == "governing_law_selection"
    ]
    assert governing
    assert all(
        evidence.start_char >= text.index("but is governed")
        for evidence in governing
    )


@pytest.mark.parametrize(
    "text",
    [
        "This Agreement may be governed by the laws of California.",
        (
            "The parties disclaim that this Agreement is governed by "
            "the laws of California."
        ),
    ],
)
def test_disp_ambiguous_or_disclaimed_governing_law_is_not_a_finding(text):
    result = run([clause_from_text(1, text)])
    assert "RISK-DISP-01" not in by_rule(result)


@pytest.mark.parametrize(
    "text",
    [
        (
            "The parties agree that the exclusive venue for any dispute arising "
            "under this Agreement shall be the courts located in Example County."
        ),
        (
            "The venue for the arbitration hearing shall be Example City."
        ),
        (
            "Any legal proceedings arising out of this Agreement shall be brought "
            "exclusively in the courts located in Example County."
        ),
    ],
)
def test_disp_legal_venue_or_court_proceeding_is_a_finding(text):
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-DISP-01"]
    assert "dispute_procedure_stated" in finding.matched_conditions


# ---------------------------------------------------- cross-reference evidence
def test_term_cross_reference_cites_target_clause_original_offsets():
    referring = clause_from_text(
        1,
        "This Agreement automatically renews for successive one-year terms. "
        "The notice period is set forth in Section 9.",
    )
    target_text = "Either party may prevent renewal by giving 90 days' written notice."
    target = clause_from_text(2, target_text, clause_number="9")
    result = run([referring, target])
    finding = by_rule(result)["RISK-TERM-01"]
    assert finding.confidence == "moderate"
    assert "cross_reference_resolved" in finding.matched_conditions

    cross = [
        evidence
        for evidence in finding.evidence
        if evidence.condition_code == "cross_reference_target"
    ]
    assert cross
    target_block = target.source_spans[0].source_block
    for evidence in cross:
        assert evidence.source_clause_id == target.id
        assert evidence.source_block_id == target_block.id
        assert evidence.excerpt == target_block.text[evidence.start_char:evidence.end_char]
        assert "90 days" in evidence.excerpt
    assert all(
        "Section 9" not in evidence.excerpt or evidence.source_clause_id == target.id
        for evidence in finding.evidence
    )


def test_term_unresolved_cross_reference_suppresses_finding():
    referring = clause_from_text(
        1,
        "This Agreement automatically renews for successive one-year terms. "
        "The notice period is set forth in Section 99.",
    )
    result = run([referring])
    assert "RISK-TERM-01" not in by_rule(result)
    assert result.suppressed_essential >= 1


def test_term_resolved_target_without_required_text_is_not_substituted():
    referring = clause_from_text(
        1,
        "This Agreement automatically renews for successive one-year terms. "
        "The notice period is set forth in Section 9.",
    )
    target = clause_from_text(
        2, "The parties will discuss renewal logistics quarterly.", clause_number="9"
    )
    result = run([referring, target])
    findings = [finding for finding in result.findings if finding.rule_id == "RISK-TERM-01"]
    assert findings == []
    assert result.suppressed_essential >= 1


def test_term_cross_reference_invalid_target_offsets_raise():
    referring = clause_from_text(
        1,
        "This Agreement automatically renews for successive one-year terms. "
        "The notice period is set forth in Section 9.",
    )
    target = clause_from_text(
        2, "Either party may prevent renewal by giving 90 days' written notice.",
        clause_number="9",
    )
    target.source_spans[0].end_char = len(target.source_spans[0].source_block.text) + 1
    with pytest.raises(RiskEngineError):
        run([referring, target])


def test_term_cross_reference_from_other_extraction_raises():
    referring = clause_from_text(
        1,
        "This Agreement automatically renews for successive one-year terms. "
        "The notice period is set forth in Section 9.",
    )
    target = clause_from_text(
        2,
        "Either party may prevent renewal by giving 90 days' written notice.",
        clause_number="9",
        extraction_id=2,
    )
    with pytest.raises(RiskEngineError):
        run([referring, target], extraction_id=1)


def test_term_cross_reference_from_other_analysis_raises():
    referring = clause_from_text(
        1,
        "This Agreement automatically renews for successive one-year terms. "
        "The notice period is set forth in Section 9.",
    )
    target = clause_from_text(
        2,
        "Either party may prevent renewal by giving 90 days' written notice.",
        clause_number="9",
        analysis_id=8,
    )
    with pytest.raises(RiskEngineError):
        run([referring, target], analysis_id=7)


def test_disp_cross_reference_resolves_to_target_clause():
    referring = clause_from_text(
        1,
        "Any dispute arising under this agreement shall be resolved by arbitration "
        "as set forth in Section 12.",
    )
    target_text = "The arbitration shall be conducted in Example City."
    target = clause_from_text(2, target_text, clause_number="12")
    result = run([referring, target])
    finding = next(
        candidate
        for candidate in result.findings
        if candidate.rule_id == "RISK-DISP-01" and candidate.clause_id == 1
    )
    assert "cross_reference_resolved" in finding.matched_conditions
    cross = [
        evidence
        for evidence in finding.evidence
        if evidence.condition_code == "cross_reference_target"
    ]
    assert cross
    target_block = target.source_spans[0].source_block
    for evidence in cross:
        assert evidence.source_clause_id == target.id
        assert evidence.excerpt == target_block.text[evidence.start_char:evidence.end_char]
        assert "arbitration" in evidence.excerpt.lower()


def test_disp_resolved_target_without_procedure_does_not_cite_referring_text():
    referring = clause_from_text(
        1,
        "Any dispute arising under this agreement shall be resolved by arbitration "
        "as set forth in Section 12.",
    )
    target = clause_from_text(2, "The parties will meet quarterly.", clause_number="12")
    result = run([referring, target])
    finding = by_rule(result)["RISK-DISP-01"]
    assert "cross_reference_resolved" not in finding.matched_conditions
    assert "AMBIGUOUS_CROSS_REFERENCE" in finding.uncertainty_codes
    assert all(
        evidence.condition_code != "cross_reference_target"
        for evidence in finding.evidence
    )


# ------------------------------------------------------ multi-category evidence
def _finding(rule_id, spans, *, condition="condition"):
    evidence = tuple(
        EvidenceDraft(
            source_clause_id=None,
            source_extraction_id=1,
            source_block_id=block_id,
            start_char=start,
            end_char=end,
            excerpt="",
            condition_code=condition,
            page_number=1,
        )
        for block_id, start, end in spans
    )
    return FindingDraft(
        clause_id=1,
        clause_analysis_id=7,
        rule_id=rule_id,
        rule_version="1.0",
        category="test_category",
        explanation="test",
        matched_conditions=(condition,),
        provisional_severity="low",
        confidence="strong",
        uncertainty_codes=(),
        evidence=evidence,
        fingerprint=rule_id,
    )


def test_identical_evidence_sets_are_not_distinct_multi_category_evidence():
    first = _finding("RISK-INDEM-01", [(1, 0, 10)], condition="duty")
    second = _finding("RISK-LIAB-01", [(1, 0, 10)], condition="cap")
    kept = _distinct_evidence_findings([first, second])
    assert [finding.rule_id for finding in kept] == ["RISK-INDEM-01"]


def test_overlapping_subset_evidence_is_not_distinct():
    broad = _finding("RISK-INDEM-01", [(1, 0, 10), (1, 5, 15)])
    contained = _finding("RISK-LIAB-01", [(1, 0, 10)])
    kept = _distinct_evidence_findings([broad, contained])
    assert [finding.rule_id for finding in kept] == ["RISK-INDEM-01"]


def test_partial_overlap_with_unique_fragments_remains_distinct():
    first = _finding("RISK-INDEM-01", [(1, 0, 10), (1, 20, 30)])
    second = _finding("RISK-LIAB-01", [(1, 0, 10), (1, 40, 50)])
    kept = _distinct_evidence_findings([first, second])
    assert {finding.rule_id for finding in kept} == {"RISK-INDEM-01", "RISK-LIAB-01"}


def test_genuinely_disjoint_evidence_sets_stay_distinct():
    first = _finding("RISK-INDEM-01", [(1, 0, 10)])
    second = _finding("RISK-LIAB-01", [(1, 20, 30)])
    kept = _distinct_evidence_findings([first, second])
    assert {finding.rule_id for finding in kept} == {"RISK-INDEM-01", "RISK-LIAB-01"}
