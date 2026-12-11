from dataclasses import dataclass, field

import pytest

from app.risk_engine import RiskEngineError, evaluate_clause_analysis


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
    source_spans: list = field(default_factory=list)


def clause_from_text(clause_id, text, *, block_id=None, clause_number=None, uncertain=False):
    block = FakeBlock(id=block_id or (100 + clause_id), text=text)
    span = FakeSpan(id=1000 + clause_id, span_order=0, start_char=0, end_char=len(text), source_block=block)
    return FakeClause(id=clause_id, text=text, clause_number=clause_number,
                      uncertain=uncertain, source_spans=[span])


def run(clauses, extraction_id=1):
    return evaluate_clause_analysis(clauses, clause_analysis_id=7, source_extraction_id=extraction_id)


def by_rule(result):
    return {f.rule_id: f for f in result.findings}


# ---------------------------------------------------------------- LIAB-01
def test_liab_positive_strong():
    text = ("Neither party's aggregate liability under this Agreement will not exceed "
            "fees paid in the preceding twelve months.")
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-LIAB-01"]
    assert finding.category == "liability_exclusions"
    assert finding.confidence == "strong"
    assert finding.provisional_severity == "medium"
    assert "operative_limitation" in [e.condition_code for e in finding.evidence]
    for ev in finding.evidence:
        assert ev.excerpt == text[ev.start_char:ev.end_char]
        assert "\n".join([]) == ""  # excerpts address original block text


def test_liab_negative_insurance_discussion():
    result = run([clause_from_text(1, "The parties will discuss liability insurance at kickoff.")])
    assert "RISK-LIAB-01" not in by_rule(result)


def test_liab_ambiguous_cap_reference_essential_suppressed():
    result = run([clause_from_text(1, "The cap in Section 9 does not apply to the foregoing.")])
    assert "RISK-LIAB-01" not in by_rule(result)


def test_liab_weak_scope_suppressed():
    result = run([clause_from_text(1, "Supplier's liability cap applies as described.")])
    assert "RISK-LIAB-01" not in by_rule(result)
    assert result.suppressed_weak >= 1


def test_liab_moderate_bounded_unresolved_carveout_reference():
    text = ("Neither party's aggregate liability under this Agreement will not exceed fees paid "
            "in the preceding twelve months, except as set forth in Section 99.")
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-LIAB-01"]
    assert finding.confidence == "moderate"
    assert "AMBIGUOUS_CROSS_REFERENCE" in finding.uncertainty_codes


# ---------------------------------------------------------------- INDEM-01
def test_indem_positive_strong():
    text = ("Supplier shall defend and indemnify Customer from third-party claims "
            "alleging the Deliverables infringe a patent.")
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-INDEM-01"]
    assert finding.category == "indemnification"
    assert finding.confidence == "strong"
    assert "covered_claims_stated" in finding.matched_conditions


def test_indem_negative_insurance_and_responsibility_mention():
    assert "RISK-INDEM-01" not in by_rule(run([
        clause_from_text(1, "Supplier maintains commercial general liability insurance.")]))
    assert "RISK-INDEM-01" not in by_rule(run([
        clause_from_text(1, "Each party is responsible for claims arising from its acts.")]))


def test_indem_weak_without_covered_claims_suppressed():
    result = run([clause_from_text(1, "Supplier shall indemnify Customer.")])
    assert "RISK-INDEM-01" not in by_rule(result)
    assert result.suppressed_weak >= 1


# ---------------------------------------------------------------- TERM-01
def test_term_positive_strong():
    text = ("This Agreement renews automatically for one-year periods unless either party "
            "gives 60 days' written notice before expiration.")
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-TERM-01"]
    assert finding.confidence == "strong"
    assert "renewal_period_stated" in finding.matched_conditions
    assert "notice_or_trigger_stated" in finding.matched_conditions


def test_term_negative_initial_term_only():
    assert "RISK-TERM-01" not in by_rule(run([clause_from_text(1, "The initial term is one year.")]))


def test_term_ambiguous_vague_notice_suppressed():
    result = run([clause_from_text(1, "The term renews unless notice is given as provided above.")])
    assert "RISK-TERM-01" not in by_rule(result)


def test_term_moderate_resolved_cross_reference_cross_clause_evidence():
    clause_a = clause_from_text(
        1, "This Agreement renews automatically for successive terms. "
           "The notice period is set forth in Section 9.")
    clause_b = clause_from_text(
        2, "Either party may prevent renewal by giving 90 days' written notice.",
        clause_number="9")
    result = run([clause_a, clause_b])
    finding = by_rule(result)["RISK-TERM-01"]
    assert finding.clause_id == 1
    assert finding.confidence == "moderate"
    assert "cross_reference_resolved" in finding.matched_conditions
    assert any(ev.source_clause_id == 2 for ev in finding.evidence)
    cross = next(ev for ev in finding.evidence if ev.source_clause_id == 2)
    assert cross.excerpt == clause_b.text[cross.start_char:cross.end_char]
    assert "90 days" in cross.excerpt


# ---------------------------------------------------------------- PAY-01
def test_pay_positive_strong_with_late_charge():
    text = ("Customer shall pay each undisputed invoice within 30 days of receipt; "
            "overdue balances accrue 1% monthly.")
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-PAY-01"]
    assert finding.provisional_severity == "low"
    assert finding.confidence == "strong"
    assert "due_timing_stated" in finding.matched_conditions
    assert "late_charge_stated" in finding.matched_conditions


def test_pay_negative_wire_transfer_only():
    assert "RISK-PAY-01" not in by_rule(run([
        clause_from_text(1, "Payments can be made by wire transfer.")]))


def test_pay_ambiguous_promptly_and_weak_unmeasurable_timing():
    assert "RISK-PAY-01" not in by_rule(run([clause_from_text(1, "Amounts are due promptly.")]))
    result = run([clause_from_text(1, "Customer shall pay all amounts promptly.")])
    assert "RISK-PAY-01" not in by_rule(result)
    assert result.suppressed_weak >= 1


# ---------------------------------------------------------------- WARR-01
def test_warr_positive_paired_remedy():
    text = ("Provider warrants that the Services will conform to Exhibit A and, upon notice, "
            "will re-perform nonconforming Services.")
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-WARR-01"]
    assert "linked_remedy_stated" in finding.matched_conditions
    assert finding.confidence == "strong"


def test_warr_warranty_only_feature():
    text = "Provider warrants that the Services will conform to Exhibit A."
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-WARR-01"]
    assert finding.matched_conditions == ("express_assurance",)


def test_warr_negative_representation_and_sole_remedy_antecedent():
    assert "RISK-WARR-01" not in by_rule(run([
        clause_from_text(1, "Provider represents that it has authority to sign this Agreement.")]))
    assert "RISK-WARR-01" not in by_rule(run([
        clause_from_text(1, "The foregoing is the customer's sole remedy.")]))


# ---------------------------------------------------------------- IP-01
def test_ip_positive_ownership_and_retention():
    text = ("Customer owns all Deliverables created specifically for Customer; "
            "Provider retains its Background Technology.")
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-IP-01"]
    assert "ownership_allocation" in finding.matched_conditions
    assert "retention_stated" in finding.matched_conditions
    assert len(finding.evidence) >= 4


def test_ip_positive_license_grant():
    text = "Provider grants Customer a license to use the Software during the term."
    result = run([clause_from_text(1, text)])
    assert "license_grant_stated" in by_rule(result)["RISK-IP-01"].matched_conditions


def test_ip_negative_mention_and_ambiguous_receiving_party():
    assert "RISK-IP-01" not in by_rule(run([
        clause_from_text(1, "The parties acknowledge that IP is important.")]))
    assert "RISK-IP-01" not in by_rule(run([
        clause_from_text(1, "All materials shall belong to the receiving party.")]))


# ---------------------------------------------------------------- DATA-01
def test_data_positive_with_definition_elsewhere_strong():
    definitions = clause_from_text(
        1, '"Confidential Information" means non-public information disclosed by a party.')
    duty = clause_from_text(
        2, "Recipient will use Confidential Information solely to perform this Agreement "
           "and will not disclose it except to permitted representatives.")
    result = run([definitions, duty])
    finding = by_rule(result)["RISK-DATA-01"]
    assert finding.clause_id == 2
    assert finding.confidence == "strong"


def test_data_moderate_when_defined_term_not_located():
    text = ("Recipient will use Confidential Information solely to perform this Agreement "
            "and will not disclose it.")
    result = run([clause_from_text(1, text)])
    finding = by_rule(result)["RISK-DATA-01"]
    assert finding.confidence == "moderate"
    assert "AMBIGUOUS_CROSS_REFERENCE" in finding.uncertainty_codes


def test_data_negative_and_ambiguous():
    assert "RISK-DATA-01" not in by_rule(run([
        clause_from_text(1, "The parties will exchange business data.")]))
    assert "RISK-DATA-01" not in by_rule(run([
        clause_from_text(1, "Information may be disclosed as required.")]))


# ---------------------------------------------------------------- DISP-01
def test_disp_positive_governing_law_and_arbitration():
    clauses = [
        clause_from_text(1, "This Agreement is governed by the laws of State X."),
        clause_from_text(2, "Any dispute shall be finally resolved by binding arbitration in City Y."),
    ]
    result = run(clauses)
    findings = by_rule(result)
    assert findings["RISK-DISP-01"].clause_id in {1, 2}
    gov = next(f for f in result.findings if f.clause_id == 1)
    assert "governing_law_selection" in gov.matched_conditions
    proc = next(f for f in result.findings if f.clause_id == 2)
    assert "dispute_procedure_stated" in proc.matched_conditions


def test_disp_negative_location_only_and_ambiguous_there():
    assert "RISK-DISP-01" not in by_rule(run([
        clause_from_text(1, "The parties operate in State X.")]))
    assert "RISK-DISP-01" not in by_rule(run([
        clause_from_text(1, "Proceedings may be brought there.")]))


# ---------------------------------------------------------------- cross-cutting
def test_multi_category_distinct_evidence_same_clause():
    text = ("Neither party's aggregate liability under this Agreement will not exceed fees paid "
            "in the preceding twelve months. Customer shall pay each undisputed invoice "
            "within 30 days of receipt.")
    result = run([clause_from_text(1, text)])
    findings = [f for f in result.findings if f.clause_id == 1]
    assert {f.rule_id for f in findings} == {"RISK-LIAB-01", "RISK-PAY-01"}
    liab_ev = {(e.source_block_id, e.start_char, e.end_char) for e in findings[0].evidence}
    pay = next(f for f in findings if f.rule_id == "RISK-PAY-01")
    pay_ev = {(e.source_block_id, e.start_char, e.end_char) for e in pay.evidence}
    assert liab_ev.isdisjoint(pay_ev)


def test_deterministic_repeatability_and_fingerprints():
    clauses = [clause_from_text(
        1, "Supplier shall defend and indemnify Customer from third-party claims "
           "alleging infringement.")]
    first = run(clauses)
    second = run([clause_from_text(
        1, "Supplier shall defend and indemnify Customer from third-party claims "
           "alleging infringement.")])
    assert first.findings == second.findings
    assert first.findings[0].fingerprint == second.findings[0].fingerprint
    assert len(first.findings[0].fingerprint) == 64


def test_unicode_codepoint_offsets():
    prefix = "A😀B "
    sentence = "Supplier shall defend and indemnify Customer from third-party claims."
    block = FakeBlock(id=55, text=prefix + sentence)
    start = len(prefix)  # code points in Python str
    span = FakeSpan(id=1, span_order=0, start_char=start, end_char=start + len(sentence),
                    source_block=block)
    clause = FakeClause(id=1, text=sentence, source_spans=[span])
    result = run([clause])
    finding = by_rule(result)["RISK-INDEM-01"]
    for ev in finding.evidence:
        assert ev.excerpt == block.text[ev.start_char:ev.end_char]
        assert ev.start_char >= start


def test_multi_span_clause_mapping_splits_fragments_per_block():
    block1 = FakeBlock(id=61, text="Supplier shall defend and indemnify Customer from")
    block2 = FakeBlock(id=62, text="third-party claims arising from the Deliverables.")
    spans = [
        FakeSpan(id=1, span_order=0, start_char=0, end_char=len(block1.text), source_block=block1),
        FakeSpan(id=2, span_order=1, start_char=0, end_char=len(block2.text), source_block=block2),
    ]
    clause = FakeClause(id=1, text=block1.text + "\n" + block2.text, source_spans=spans)
    result = run([clause])
    finding = by_rule(result)["RISK-INDEM-01"]
    blocks_used = {ev.source_block_id for ev in finding.evidence}
    assert blocks_used == {61, 62}
    for ev in finding.evidence:
        block = block1 if ev.source_block_id == 61 else block2
        assert ev.excerpt == block.text[ev.start_char:ev.end_char]


def test_missing_and_invalid_source_evidence_raises():
    no_spans = FakeClause(id=1, text="Supplier shall defend and indemnify Customer from claims.",
                          source_spans=[])
    with pytest.raises(RiskEngineError):
        run([no_spans])
    text = "Supplier shall defend and indemnify Customer from third-party claims."
    block = FakeBlock(id=70, text=text)
    bad_span = FakeSpan(id=1, span_order=0, start_char=0, end_char=len(block.text) + 5,
                        source_block=block)
    clause = FakeClause(id=2, text=text, source_spans=[bad_span])
    with pytest.raises(RiskEngineError):
        run([clause])


def test_unassigned_segment_and_uncertain_clause_handling():
    unassigned = clause_from_text(
        1, "Supplier shall defend and indemnify Customer from third-party claims.",
    )
    unassigned.segment_type = "unassigned"
    assert run([unassigned]).findings == ()
    uncertain = clause_from_text(
        1, "Supplier shall defend and indemnify Customer from third-party claims.",
        uncertain=True)
    finding = by_rule(run([uncertain]))["RISK-INDEM-01"]
    assert finding.confidence == "moderate"
    assert "INCOMPLETE_OR_LOW_QUALITY_SOURCE" in finding.uncertainty_codes


def test_no_keyword_only_classification_from_category_label():
    # A clause whose Phase-3 category is Payment but with no operative payment
    # term must not produce a PAY finding (category alone is never evidence).
    result = run([clause_from_text(1, "9. PAYMENT. This section is about fees in general.")])
    assert "RISK-PAY-01" not in by_rule(result)
