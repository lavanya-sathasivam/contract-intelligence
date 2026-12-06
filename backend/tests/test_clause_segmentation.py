from types import SimpleNamespace

import pytest

from app.clause_segmentation import (
    ClauseSegmentationError,
    assess_source_coverage,
    identify_clause_segments,
)
from app.models.contract import StructureElementType


def block(block_id: int, index: int, text: str, *, style: str | None = None):
    return SimpleNamespace(
        id=block_id,
        block_index=index,
        page_number=index + 1,
        text=text,
        paragraph_style=style,
    )


def element(block_id: int, text: str, kind: StructureElementType, *, confidence=0.95, uncertain=False, number=None):
    return SimpleNamespace(
        source_block_id=block_id,
        text=text,
        element_type=kind,
        confidence=confidence,
        uncertain=uncertain,
        section_number=number,
    )


def test_numbered_nested_headings_start_clauses_but_numbered_sentence_does_not():
    source = block(
        1,
        0,
        "This Agreement is entered into by the parties.\n"
        "1. PAYMENT TERMS\nCustomer shall pay each invoice within thirty days.\n"
        "1.1. Invoice Disputes\nCustomer may dispute an invoice in writing.\n"
        "2. The Supplier shall maintain insurance at all times.",
    )
    segments = identify_clause_segments([source])

    assert [item.segment_type for item in segments] == ["unassigned", "clause", "clause", "unassigned"]
    assert [item.clause_number for item in segments] == [None, "1", "1.1", None]
    assert segments[1].heading == "PAYMENT TERMS"
    assert "Customer shall pay" in segments[1].text
    assert segments[2].heading == "Invoice Disputes"
    assert segments[3].uncertain
    assert "maintain insurance" in segments[3].text


def test_heading_and_continuation_paragraphs_are_grouped_across_blocks():
    first = block(10, 0, "Opening recitals remain here.\nConfidentiality\nThe parties must protect all confidential information.")
    second = block(11, 1, "This duty continues after expiration of the agreement.\nNotices")
    third = block(12, 2, "Notices must be sent to the addresses listed above.")
    segments = identify_clause_segments([first, second, third])

    assert [item.segment_type for item in segments] == ["unassigned", "clause", "clause"]
    confidentiality = segments[1]
    assert confidentiality.heading == "Confidentiality"
    assert "continues after expiration" in confidentiality.text
    assert [(span.source_block_id, span.start_char, span.end_char) for span in confidentiality.spans] == [
        (10, first.text.index("Confidentiality"), len(first.text)),
        (11, 0, second.text.index("\nNotices")),
    ]
    assert segments[2].heading == "Notices"


def test_multiple_clauses_in_one_block_have_exact_unicode_codepoint_spans():
    source = block(20, 0, "Preamble 😀 stays unassigned.\n1. Payment\nFee 😀 is due.\n2. Termination\nA party may terminate.")
    segments = identify_clause_segments([source])
    assert len(segments) == 3
    first_clause = segments[1]
    expected = source.text.index("1. Payment")
    assert first_clause.spans[0].start_char == expected
    assert source.text[first_clause.spans[0].start_char:first_clause.spans[0].end_char] == first_clause.text
    assert first_clause.heading == "Payment"
    assert segments[0].text == "Preamble 😀 stays unassigned."
    assert segments[0].uncertain


def test_structure_headings_are_used_when_available_but_weak_uncertain_heading_is_not():
    source = block(30, 0, "Payment arrangement\nThe customer pays on time.\nMAYBE A HEADING\nMore text.")
    recognized = [
        element(30, "Payment arrangement", StructureElementType.HEADING),
        element(30, "MAYBE A HEADING", StructureElementType.HEADING, confidence=0.68, uncertain=True),
    ]
    segments = identify_clause_segments([source], recognized)
    assert [item.segment_type for item in segments] == ["clause"]
    assert "More text." in segments[0].text


def test_structure_element_with_foreign_source_block_is_rejected():
    with pytest.raises(ClauseSegmentationError, match="do not match"):
        identify_clause_segments(
            [block(40, 0, "1. Payment")],
            [element(999, "1. Payment", StructureElementType.SECTION, number="1")],
        )


def test_boundary_evidence_and_incomplete_heading_are_explicit():
    segments = identify_clause_segments(
        [block(50, 0, "1. PAYMENT\nFees are due monthly.\n\n2. The provider shall maintain insurance.")]
    )
    assert segments[0].boundary_rule == "plausible_numbered_heading_without_structure"
    assert segments[0].boundary_evidence == "1. PAYMENT"
    assert segments[0].uncertain is True
    assert "not_conclusive" in segments[0].boundary_uncertainty_reason
    assert segments[1].segment_type == "unassigned"
    assert segments[1].boundary_rule == "weak_numbered_paragraph_retained_unassigned"

    incomplete = identify_clause_segments([block(51, 0, "Confidentiality")])[0]
    assert incomplete.boundary_rule == "recognized_contract_heading"
    assert incomplete.uncertain is True
    assert incomplete.boundary_uncertainty_reason == "heading_has_no_following_provision_text"


def test_source_coverage_reports_unassigned_ranges_across_original_unicode_blocks():
    first = block(60, 0, "Preamble 😀 retained.\n1. PAYMENT\nInvoice due 😀.")
    second = block(61, 1, "Further payment terms continue.")
    segments = identify_clause_segments([first, second])
    coverage = assess_source_coverage([first, second], segments)

    assert coverage.status == "has_unassigned"
    assert coverage.errors == ()
    assert coverage.blocks[0].page_number == 1
    assert coverage.blocks[1].page_number == 2
    assert coverage.blocks[0].text_length == len(first.text)
    assert coverage.blocks[0].unassigned_ranges
    assert coverage.blocks[1].represented_ranges[0].segment_type == "clause"
    assert coverage.blocks[0].uncovered_non_whitespace_char_count == 0


def test_source_coverage_detects_overlapping_missing_invalid_and_mismatched_spans():
    source = block(70, 0, "alpha beta gamma")
    overlapping = SimpleNamespace(
        id=1,
        source_order=0,
        text="alpha beta",
        segment_type="clause",
        source_spans=[SimpleNamespace(source_block_id=70, start_char=0, end_char=10, span_order=0)],
    )
    second = SimpleNamespace(
        id=2,
        source_order=1,
        text="beta gamma",
        segment_type="clause",
        source_spans=[SimpleNamespace(source_block_id=70, start_char=6, end_char=16, span_order=0)],
    )
    missing = SimpleNamespace(
        id=3, source_order=2, text="no evidence", segment_type="clause", source_spans=[]
    )
    invalid = SimpleNamespace(
        id=4,
        source_order=3,
        text="wrong text",
        segment_type="clause",
        source_spans=[SimpleNamespace(source_block_id=70, start_char=0, end_char=99, span_order=0)],
    )
    coverage = assess_source_coverage([source], [overlapping, second, missing, invalid])

    assert coverage.status == "invalid"
    assert any(error.startswith("overlapping_source_ranges:") for error in coverage.errors)
    assert any(error.startswith("clause_without_source_span:") for error in coverage.errors)
    assert any(error.startswith("invalid_source_range:") for error in coverage.errors)


def test_source_coverage_identifies_non_whitespace_text_left_unrepresented():
    source = block(80, 0, "alpha beta")
    only_first_word = SimpleNamespace(
        id=1,
        source_order=0,
        text="alpha",
        segment_type="clause",
        source_spans=[SimpleNamespace(source_block_id=80, start_char=0, end_char=5, span_order=0)],
    )
    coverage = assess_source_coverage([source], [only_first_word])

    assert coverage.status == "has_gaps"
    assert coverage.errors == ()
    assert coverage.blocks[0].uncovered_non_whitespace_char_count == 4
    assert coverage.blocks[0].uncovered_ranges == ((6, 10),)
