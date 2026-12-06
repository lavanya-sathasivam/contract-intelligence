from types import SimpleNamespace

import pytest

from app.clause_intelligence import enrich_clauses
from app.models import (
    ClauseCategory,
    ClauseClassificationStatus,
    ClauseSegmentType,
    StructureElementType,
)


def clause(
    clause_id: int,
    order: int,
    number: str | None,
    heading: str | None,
    text: str,
    *,
    segment_type: ClauseSegmentType = ClauseSegmentType.CLAUSE,
):
    return SimpleNamespace(
        id=clause_id,
        source_order=order,
        clause_number=number,
        heading=heading,
        text=text,
        segment_type=segment_type,
        source_spans=[],
    )


def test_numeric_and_parenthetical_hierarchy_is_conservative_and_repeatable():
    clauses = [
        clause(1, 0, "1", "SERVICES", "Provider will deliver the services."),
        clause(2, 1, "1.1", "Delivery", "Provider shall deliver on time."),
        clause(3, 2, "1.1.1", "Acceptance", "Customer may accept the work."),
        clause(4, 3, "(a)", None, "The first condition applies."),
        clause(5, 4, "(i)", None, "The first subcondition applies."),
        clause(6, 5, "(ii)", None, "The second subcondition applies."),
    ]
    first = enrich_clauses(clauses)
    second = enrich_clauses(clauses)

    assert first == second
    assert [(item.parent_clause_id, item.hierarchy_level) for item in first] == [
        (None, 0), (1, 1), (2, 2), (3, 3), (4, 4), (4, 4)
    ]


def test_ambiguous_parenthetical_and_missing_numeric_parent_are_not_invented():
    clauses = [
        clause(1, 0, "1.2", "Payment", "Fees are due monthly."),
        clause(2, 1, "(i)", None, "A lone marker is ambiguous."),
    ]
    result = enrich_clauses(clauses)
    assert result[0].parent_clause_id is None
    assert result[1].parent_clause_id is None


def test_confident_structure_parent_evidence_resolves_heading_hierarchy():
    clauses = [
        clause(1, 0, None, "Services", "Services\nProvider will deliver work."),
        clause(2, 1, None, "Delivery", "Delivery\nProvider will deliver monthly."),
    ]
    for item in clauses:
        item.source_spans = [SimpleNamespace(source_block_id=10)]
    structure = [
        SimpleNamespace(
            id=100,
            parent_id=None,
            source_block_id=10,
            element_type=StructureElementType.SECTION,
            section_number=None,
            text="Services",
            uncertain=False,
            confidence=0.95,
        ),
        SimpleNamespace(
            id=101,
            parent_id=100,
            source_block_id=10,
            element_type=StructureElementType.SUBSECTION,
            section_number=None,
            text="Delivery",
            uncertain=False,
            confidence=0.95,
        ),
    ]
    result = enrich_clauses(clauses, structure)
    assert result[0].parent_clause_id is None
    assert result[1].parent_clause_id == clauses[0].id
    assert result[1].hierarchy_level == 1


@pytest.mark.parametrize(
    ("heading", "category"),
    [
        ("Definitions", ClauseCategory.DEFINITIONS),
        ("Parties", ClauseCategory.PARTIES),
        ("Scope of Services", ClauseCategory.SCOPE_OF_SERVICES),
        ("Payment", ClauseCategory.PAYMENT),
        ("Term and Renewal", ClauseCategory.TERM_AND_RENEWAL),
        ("Termination", ClauseCategory.TERMINATION),
        ("Confidentiality", ClauseCategory.CONFIDENTIALITY),
        ("Intellectual Property", ClauseCategory.INTELLECTUAL_PROPERTY),
        ("Indemnification", ClauseCategory.INDEMNIFICATION),
        ("Limitation of Liability", ClauseCategory.LIMITATION_OF_LIABILITY),
        ("Warranties", ClauseCategory.WARRANTIES),
        ("Representations", ClauseCategory.REPRESENTATIONS),
        ("Governing Law", ClauseCategory.GOVERNING_LAW),
        ("Dispute Resolution", ClauseCategory.DISPUTE_RESOLUTION),
        ("Force Majeure", ClauseCategory.FORCE_MAJEURE),
        ("Assignment", ClauseCategory.ASSIGNMENT),
        ("Data Protection", ClauseCategory.DATA_PROTECTION),
        ("Notices", ClauseCategory.NOTICES),
        ("Miscellaneous", ClauseCategory.MISCELLANEOUS),
        ("Unclassified", ClauseCategory.UNCLASSIFIED),
    ],
)
def test_taxonomy_headings(heading, category):
    result = enrich_clauses(
        [clause(1, 0, "1", heading, "This is a realistic provision of the agreement.")]
    )[0]
    assert result.category is category
    assert result.classification_rule == "exact_heading"
    assert result.classification_evidence
    assert result.classification_confidence > 0


def test_context_requires_multiple_independent_signals_and_preserves_unclassified():
    matches = clause(
        1,
        0,
        None,
        None,
        "The customer shall pay each invoice within thirty days after receipt.",
    )
    weak = clause(2, 1, None, None, "Payment is discussed in this paragraph.")
    ambiguous = clause(
        3, 2, None, "Representations and Warranties", "Each party represents the facts."
    )
    unassigned = clause(
        4,
        3,
        None,
        None,
        "Introductory retained text.",
        segment_type=ClauseSegmentType.UNASSIGNED,
    )

    results = enrich_clauses([matches, weak, ambiguous, unassigned])
    assert results[0].category is ClauseCategory.PAYMENT
    assert results[0].classification_rule == "multi_signal_context"
    assert results[0].classification_confidence < 0.97
    assert results[1].category is ClauseCategory.UNCLASSIFIED
    assert results[1].classification_rule == "insufficient_evidence"
    assert results[2].category is ClauseCategory.UNCLASSIFIED
    assert results[2].classification_rule == "ambiguous_combined_heading"
    assert results[3].category is ClauseCategory.UNCLASSIFIED
    assert results[3].classification_status is ClauseClassificationStatus.UNCLASSIFIED
    assert results[3].classification_rule == "unassigned_segment"


def test_heading_category_does_not_change_boundary_confidence():
    item = clause(1, 0, "1", "Payment", "Fees are payable.")
    item.boundary_confidence = 0.61
    result = enrich_clauses([item])[0]
    assert item.boundary_confidence == 0.61
    assert result.classification_confidence == 0.97

