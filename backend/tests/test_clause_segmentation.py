from types import SimpleNamespace

import pytest

from app.clause_segmentation import ClauseSegmentationError, identify_clause_segments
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
