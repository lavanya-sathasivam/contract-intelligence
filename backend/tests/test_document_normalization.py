from app.document_normalization import (
    assess_extraction_quality,
    normalize_block_text,
    normalize_extraction_blocks,
)
from app.models import (
    ContractExtractionBlock,
    ContractStructureElement,
    ExtractionBlockType,
    ExtractionQualityLevel,
    QualityWarningSeverity,
    StructureElementType,
)


def extraction_block(
    block_id: int,
    block_index: int,
    block_type: ExtractionBlockType,
    text: str,
    page_number: int | None = None,
) -> ContractExtractionBlock:
    return ContractExtractionBlock(
        id=block_id,
        extraction_id=1,
        block_index=block_index,
        block_type=block_type,
        page_number=page_number,
        text=text,
    )


def structure_element(
    element_id: int,
    block: ContractExtractionBlock,
    element_order: int,
    text: str,
    parent_id: int,
) -> ContractStructureElement:
    return ContractStructureElement(
        id=element_id,
        structure_id=1,
        source_block_id=block.id,
        block_order=block.block_index,
        element_order=element_order,
        element_type=StructureElementType.PARAGRAPH,
        text=text,
        section_number=None,
        parent_id=parent_id,
        hierarchy_level=2,
        page_number=block.page_number,
        confidence=0.9,
        uncertain=False,
    )


def test_normalization_composes_unicode_and_cleans_spacing_without_rephrasing():
    source = "  The   defined\u00a0 term e\u0301 ;\nshall   apply.  "

    normalized = normalize_block_text(source, ExtractionBlockType.PARAGRAPH)

    assert normalized == "The defined term é; shall apply."


def test_normalization_preserves_paragraph_boundaries_numbers_dates_and_amounts():
    source = (
        "First defined term.\n\n"
        "Section 1.2 provides $10,000.00 due on 2025-01-02."
    )

    normalized = normalize_block_text(source, ExtractionBlockType.PARAGRAPH)

    assert normalized == (
        "First defined term.\n\n"
        "Section 1.2 provides $10,000.00 due on 2025-01-02."
    )


def test_normalization_handles_discretionary_and_hard_hyphen_line_wraps():
    soft_hyphen = "confiden\u00ad\ntial information"
    hard_hyphen = "non-\ncompete terms"

    assert normalize_block_text(
        soft_hyphen, ExtractionBlockType.PARAGRAPH
    ) == "confidential information"
    assert normalize_block_text(
        hard_hyphen, ExtractionBlockType.PARAGRAPH
    ) == "non-compete terms"


def test_page_paragraph_lines_join_conservatively_and_keep_structure_links():
    block = extraction_block(
        10,
        0,
        ExtractionBlockType.PAGE,
        "The obligation continues\nfor a second line.\n",
        page_number=1,
    )
    elements = [
        structure_element(20, block, 0, "The obligation continues\n", 99),
        structure_element(21, block, 1, "for a second line.\n", 99),
    ]

    [normalized] = normalize_extraction_blocks([block], elements)

    assert normalized.normalized_text == "The obligation continues for a second line."
    assert normalized.source_extraction_block_id == 10
    assert normalized.source_structure_element_ids == (20, 21)
    assert normalized.page_number == 1


def test_table_normalization_preserves_cells_and_row_order():
    source = "Cell  A\tCell   B\nRow 2\tAmount  $10.00\n"

    normalized = normalize_block_text(source, ExtractionBlockType.TABLE)

    assert normalized == "Cell A\tCell B\nRow 2\tAmount $10.00\n"


def test_quality_assessment_reports_content_and_page_anomalies_without_a_score():
    blocks = [
        extraction_block(
            10,
            0,
            ExtractionBlockType.PAGE,
            "A\ufffd\x00" + (" " * 50) + "end",
            page_number=1,
        ),
        extraction_block(11, 2, ExtractionBlockType.PAGE, "", page_number=3),
        extraction_block(12, 3, ExtractionBlockType.PARAGRAPH, "short"),
    ]

    result = assess_extraction_quality(blocks)
    warning_codes = {warning.code for warning in result.warnings}

    assert result.quality_level is ExtractionQualityLevel.WARNINGS
    assert result.block_count == 3
    assert result.non_whitespace_char_count < 100
    assert {
        "NEAR_EMPTY_CONTENT",
        "MISSING_BLOCKS",
        "MISSING_PAGE",
        "EMPTY_PAGE",
        "REPLACEMENT_CHARACTERS",
        "INVALID_CONTROL_CHARACTERS",
        "EXCESSIVE_WHITESPACE",
    }.issubset(warning_codes)
    assert all(
        warning.severity
        in {QualityWarningSeverity.WARNING, QualityWarningSeverity.ERROR}
        for warning in result.warnings
    )


def test_empty_quality_assessment_is_insufficient():
    result = assess_extraction_quality([])

    assert result.quality_level is ExtractionQualityLevel.INSUFFICIENT
    assert result.block_count == 0
    assert result.non_whitespace_char_count == 0
    assert {warning.code for warning in result.warnings} == {
        "NO_EXTRACTION_BLOCKS",
        "EMPTY_CONTENT",
    }
