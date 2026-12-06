import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from app.models.contract import (
    ContractExtractionBlock,
    ContractStructureElement,
    ExtractionBlockType,
    ExtractionQualityLevel,
    QualityWarningSeverity,
    StructureElementType,
)


NORMALIZATION_RULESET_VERSION = "1.0"
MIN_NON_WHITESPACE_CHARACTERS = 100
MAX_BLOCK_WHITESPACE_RATIO = 0.65
MAX_BLOCK_LINEBREAK_RATIO = 0.2

_CLOSING_PUNCTUATION = re.compile(r"\s+([,.;:!?%)\]}])")
_OPENING_PUNCTUATION = re.compile(r"([(\[{])\s+")
_PRESERVED_HYPHEN_BREAK = re.compile(r"(?<=[^\W\d_])-\n(?=[^\W\d_])")
_SOFT_HYPHEN_BREAK = re.compile(r"(?P<left>[^\W\d_])\u00ad\n(?P<right>[^\W\d_])")


class TextNormalizationError(ValueError):
    pass


class ExtractionQualityError(ValueError):
    pass


@dataclass(frozen=True)
class NormalizedBlockResult:
    source_extraction_block_id: int
    unit_index: int
    block_order: int
    block_type: ExtractionBlockType
    page_number: int | None
    normalized_text: str
    source_structure_element_ids: tuple[int, ...]


@dataclass(frozen=True)
class QualityWarningResult:
    code: str
    severity: QualityWarningSeverity
    explanation: str
    source_extraction_block_id: int | None = None
    page_number: int | None = None


@dataclass(frozen=True)
class ExtractionQualityResult:
    quality_level: ExtractionQualityLevel
    block_count: int
    non_whitespace_char_count: int
    warnings: tuple[QualityWarningResult, ...]


def normalize_extraction_blocks(
    blocks: Sequence[ContractExtractionBlock],
    structure_elements: Sequence[ContractStructureElement] = (),
) -> list[NormalizedBlockResult]:
    elements_by_block: dict[int, list[ContractStructureElement]] = {}
    for element in structure_elements:
        elements_by_block.setdefault(element.source_block_id, []).append(element)
    for elements in elements_by_block.values():
        elements.sort(key=lambda element: (element.block_order, element.element_order))

    normalized_blocks: list[NormalizedBlockResult] = []
    for unit_index, block in enumerate(sorted(blocks, key=lambda item: item.block_index)):
        elements = elements_by_block.get(block.id, [])
        normalized_blocks.append(
            NormalizedBlockResult(
                source_extraction_block_id=block.id,
                unit_index=unit_index,
                block_order=block.block_index,
                block_type=block.block_type,
                page_number=block.page_number,
                normalized_text=normalize_block_text(
                    block.text, block.block_type, elements
                ),
                source_structure_element_ids=tuple(element.id for element in elements),
            )
        )
    return normalized_blocks


def normalize_block_text(
    text: str,
    block_type: ExtractionBlockType,
    structure_elements: Sequence[ContractStructureElement] = (),
) -> str:
    normalized = unicodedata.normalize("NFC", text)
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.replace("\ufeff", "")

    if block_type is ExtractionBlockType.TABLE:
        return _normalize_table_text(normalized)
    if block_type is ExtractionBlockType.PARAGRAPH:
        normalized = _join_wrapped_hyphens(normalized)
        normalized = re.sub(r"(?<!\n)\n(?!\n)", " ", normalized)
        return _normalize_multiline_text(normalized)
    if structure_elements:
        page_text = _normalize_page_with_structure(normalized, structure_elements)
        if page_text is not None:
            return page_text
    normalized = _join_wrapped_hyphens(normalized)
    return _normalize_page_text(normalized)


def assess_extraction_quality(
    blocks: Sequence[ContractExtractionBlock],
    structure_elements: Sequence[ContractStructureElement] = (),
) -> ExtractionQualityResult:
    if any(not isinstance(block.text, str) for block in blocks):
        raise ExtractionQualityError(
            "Extraction quality could not be assessed from the stored content."
        )
    ordered_blocks = sorted(blocks, key=lambda block: block.block_index)
    warnings: list[QualityWarningResult] = []
    combined_text = "".join(block.text for block in ordered_blocks)
    non_whitespace_char_count = sum(
        not character.isspace() for character in combined_text
    )

    if not ordered_blocks:
        warnings.append(
            QualityWarningResult(
                code="NO_EXTRACTION_BLOCKS",
                severity=QualityWarningSeverity.ERROR,
                explanation="The completed extraction contains no content blocks.",
            )
        )
    if non_whitespace_char_count == 0:
        warnings.append(
            QualityWarningResult(
                code="EMPTY_CONTENT",
                severity=QualityWarningSeverity.ERROR,
                explanation="No non-whitespace extracted text is available.",
            )
        )
    elif non_whitespace_char_count < MIN_NON_WHITESPACE_CHARACTERS:
        warnings.append(
            QualityWarningResult(
                code="NEAR_EMPTY_CONTENT",
                severity=QualityWarningSeverity.WARNING,
                explanation=(
                    f"Only {non_whitespace_char_count} non-whitespace characters "
                    f"were extracted; fewer than the {MIN_NON_WHITESPACE_CHARACTERS} "
                    "character review threshold."
                ),
            )
        )

    indices = [block.block_index for block in ordered_blocks]
    if indices and indices != list(range(indices[0], indices[-1] + 1)):
        warnings.append(
            QualityWarningResult(
                code="MISSING_BLOCKS",
                severity=QualityWarningSeverity.WARNING,
                explanation="Extraction block indices are not contiguous.",
                source_extraction_block_id=ordered_blocks[-1].id,
                page_number=ordered_blocks[-1].page_number,
            )
        )
    if indices and indices[0] != 0:
        warnings.append(
            QualityWarningResult(
                code="MISSING_INITIAL_BLOCKS",
                severity=QualityWarningSeverity.WARNING,
                explanation="The first available extraction block does not start at index 0.",
                source_extraction_block_id=ordered_blocks[0].id,
                page_number=ordered_blocks[0].page_number,
            )
        )

    page_blocks = [
        block
        for block in ordered_blocks
        if block.block_type is ExtractionBlockType.PAGE
    ]
    page_numbers = sorted(
        block.page_number for block in page_blocks if block.page_number is not None
    )
    for block in page_blocks:
        if not block.text.strip():
            warnings.append(
                QualityWarningResult(
                    code="EMPTY_PAGE",
                    severity=QualityWarningSeverity.WARNING,
                    explanation="This PDF page has no extracted text.",
                    source_extraction_block_id=block.id,
                    page_number=block.page_number,
                )
            )
        if block.page_number is None:
            warnings.append(
                QualityWarningResult(
                    code="MISSING_PAGE_NUMBER",
                    severity=QualityWarningSeverity.WARNING,
                    explanation="A PDF page block has no page number reference.",
                    source_extraction_block_id=block.id,
                )
            )
    if page_numbers:
        missing_pages = sorted(set(range(1, page_numbers[-1] + 1)) - set(page_numbers))
        for page_number in missing_pages:
            next_page = next(
                (
                    block
                    for block in page_blocks
                    if block.page_number is not None
                    and block.page_number > page_number
                ),
                None,
            )
            warnings.append(
                QualityWarningResult(
                    code="MISSING_PAGE",
                    severity=QualityWarningSeverity.WARNING,
                    explanation=f"Page {page_number} is absent from the extracted page blocks.",
                    source_extraction_block_id=next_page.id if next_page else None,
                    page_number=page_number,
                )
            )

    for block in ordered_blocks:
        if block.block_type is not ExtractionBlockType.PAGE and not block.text.strip():
            warnings.append(
                QualityWarningResult(
                    code="EMPTY_BLOCK",
                    severity=QualityWarningSeverity.WARNING,
                    explanation="This extraction block contains no readable text.",
                    source_extraction_block_id=block.id,
                    page_number=block.page_number,
                )
            )
        _append_character_warnings(block, warnings)
        if len(block.text) >= 20:
            whitespace_ratio = sum(character.isspace() for character in block.text) / len(
                block.text
            )
            if whitespace_ratio > MAX_BLOCK_WHITESPACE_RATIO:
                warnings.append(
                    QualityWarningResult(
                        code="EXCESSIVE_WHITESPACE",
                        severity=QualityWarningSeverity.WARNING,
                        explanation=(
                            f"Whitespace accounts for {whitespace_ratio:.0%} of this "
                            f"block, above the {MAX_BLOCK_WHITESPACE_RATIO:.0%} review threshold."
                        ),
                        source_extraction_block_id=block.id,
                        page_number=block.page_number,
                    )
                )
            linebreak_ratio = sum(
                character in "\r\n" for character in block.text
            ) / len(block.text)
            if linebreak_ratio > MAX_BLOCK_LINEBREAK_RATIO:
                warnings.append(
                    QualityWarningResult(
                        code="EXCESSIVE_LINE_BREAKS",
                        severity=QualityWarningSeverity.WARNING,
                        explanation=(
                            f"Line breaks account for {linebreak_ratio:.0%} of this "
                            f"block, above the {MAX_BLOCK_LINEBREAK_RATIO:.0%} review threshold."
                        ),
                        source_extraction_block_id=block.id,
                        page_number=block.page_number,
                    )
                )

    if structure_elements:
        linked_block_ids = {element.source_block_id for element in structure_elements}
        for block in ordered_blocks:
            if block.text.strip() and block.id not in linked_block_ids:
                warnings.append(
                    QualityWarningResult(
                        code="MISSING_STRUCTURE_LINK",
                        severity=QualityWarningSeverity.WARNING,
                        explanation=(
                            "Readable extraction content has no recognized structure "
                            "element linked to its source block."
                        ),
                        source_extraction_block_id=block.id,
                        page_number=block.page_number,
                    )
                )

    if non_whitespace_char_count == 0:
        quality_level = ExtractionQualityLevel.INSUFFICIENT
    elif warnings:
        quality_level = ExtractionQualityLevel.WARNINGS
    else:
        quality_level = ExtractionQualityLevel.CLEAR
    return ExtractionQualityResult(
        quality_level=quality_level,
        block_count=len(ordered_blocks),
        non_whitespace_char_count=non_whitespace_char_count,
        warnings=tuple(warnings),
    )


def _append_character_warnings(
    block: ContractExtractionBlock,
    warnings: list[QualityWarningResult],
) -> None:
    replacement_count = block.text.count("\ufffd")
    invalid_control_count = sum(
        unicodedata.category(character) == "Cc"
        and character not in "\t\n\r\f"
        for character in block.text
    )
    if replacement_count:
        warnings.append(
            QualityWarningResult(
                code="REPLACEMENT_CHARACTERS",
                severity=QualityWarningSeverity.WARNING,
                explanation=(
                    f"This block contains {replacement_count} Unicode replacement "
                    "character(s), indicating possible decoding loss."
                ),
                source_extraction_block_id=block.id,
                page_number=block.page_number,
            )
        )
    if invalid_control_count:
        warnings.append(
            QualityWarningResult(
                code="INVALID_CONTROL_CHARACTERS",
                severity=QualityWarningSeverity.WARNING,
                explanation=(
                    f"This block contains {invalid_control_count} non-whitespace "
                    "control character(s)."
                ),
                source_extraction_block_id=block.id,
                page_number=block.page_number,
            )
        )


def _normalize_page_with_structure(
    text: str,
    structure_elements: Sequence[ContractStructureElement],
) -> str | None:
    lines = text.splitlines(keepends=True) or [""]
    elements = sorted(
        structure_elements,
        key=lambda element: (element.block_order, element.element_order),
    )
    if len(lines) != len(elements):
        return None

    output = ""
    previous_element: ContractStructureElement | None = None
    previous_line = ""
    blank_line_pending = False
    for line, element in zip(lines, elements):
        content = _normalize_inline(line.rstrip("\n"))
        if not content:
            if output and not blank_line_pending:
                output = output.rstrip() + "\n\n"
                blank_line_pending = True
            previous_element = None
            previous_line = ""
            continue

        join_as_paragraph = (
            previous_element is not None
            and previous_element.element_type is StructureElementType.PARAGRAPH
            and element.element_type is StructureElementType.PARAGRAPH
            and previous_element.parent_id == element.parent_id
            and _is_continuation(previous_line, content)
        )
        if output and not blank_line_pending:
            if join_as_paragraph and previous_line.endswith("\u00ad"):
                output = output[:-1]
            output += (
                ""
                if join_as_paragraph and previous_line.endswith(("-", "\u00ad"))
                else " "
                if join_as_paragraph
                else "\n"
            )
        output += content
        previous_element = element
        previous_line = content
        blank_line_pending = False
    return _normalize_multiline_text(output)


def _normalize_page_text(text: str) -> str:
    lines = text.splitlines(keepends=True) or [""]
    output = ""
    previous_line = ""
    blank_line_pending = False
    for line in lines:
        content = _normalize_inline(line.rstrip("\n"))
        if not content:
            if output and not blank_line_pending:
                output = output.rstrip() + "\n\n"
                blank_line_pending = True
            previous_line = ""
            continue
        if output and not blank_line_pending:
            should_join = bool(previous_line) and _is_continuation(
                previous_line, content
            )
            if should_join and previous_line.endswith("\u00ad"):
                output = output[:-1]
            output += (
                ""
                if should_join and previous_line.endswith(("-", "\u00ad"))
                else " "
                if should_join
                else "\n"
            )
        output += content
        previous_line = content
        blank_line_pending = False
    return _normalize_multiline_text(output)


def _normalize_table_text(text: str) -> str:
    rows = text.split("\n")
    return "\n".join(
        "\t".join(_normalize_inline(cell) for cell in row.split("\t"))
        for row in rows
    )


def _normalize_multiline_text(text: str) -> str:
    lines = [_normalize_inline(line) for line in text.split("\n")]
    normalized_lines: list[str] = []
    previous_was_blank = True
    for line in lines:
        if line:
            normalized_lines.append(line)
            previous_was_blank = False
        elif normalized_lines and not previous_was_blank:
            normalized_lines.append("")
            previous_was_blank = True
    while normalized_lines and not normalized_lines[-1]:
        normalized_lines.pop()
    return "\n".join(normalized_lines)


def _normalize_inline(text: str) -> str:
    normalized = " ".join(text.split())
    normalized = _CLOSING_PUNCTUATION.sub(r"\1", normalized)
    normalized = _OPENING_PUNCTUATION.sub(r"\1", normalized)
    return normalized.strip()


def _is_continuation(previous_line: str, current_line: str) -> bool:
    if previous_line.endswith(("-", "\u00ad")) and current_line[:1].islower():
        return True
    return (
        not previous_line.endswith((".", "!", "?", ";", ":"))
        and current_line[:1].islower()
    )


def _join_wrapped_hyphens(text: str) -> str:
    text = _SOFT_HYPHEN_BREAK.sub(
        lambda match: (
            match.group("left") + match.group("right")
            if match.group("right").islower()
            else match.group(0)
        ),
        text,
    )
    return _PRESERVED_HYPHEN_BREAK.sub("-", text)
