"""Conservative, deterministic segmentation over original extraction block text.

Offsets in this module are Python string indices: zero-based Unicode code points,
with an inclusive start and exclusive end into ContractExtractionBlock.text.
"""
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from app.models.contract import (
    ContractExtractionBlock,
    ContractStructureElement,
    StructureElementType,
)


CLAUSE_SEGMENTATION_RULESET_VERSION = "1.1"
# Rule strength tiers, not statistical probabilities: explicit legal section
# markers; corroborated structure; recognized heading; plausible numbered title.
CONFIDENCE_EXPLICIT_SECTION = 0.95
CONFIDENCE_STRUCTURE_HEADING = 0.90
CONFIDENCE_RECOGNIZED_HEADING = 0.85
CONFIDENCE_PLAUSIBLE_NUMBERED_HEADING = 0.72

_ARTICLE_OR_SECTION = re.compile(
    r"^(?:article|section)\s+(?P<number>(?:\d+(?:\.\d+)*|[ivxlcdm]+))"
    r"\s*(?:[:.)\-–—]\s*)?(?P<label>.*)$",
    re.IGNORECASE,
)
_NUMBERED_HEADING = re.compile(
    r"^(?P<number>(?:\([A-Za-z0-9ivxlcdm]+\)|\d+(?:\.\d+)+|\d+|[A-Z]))[.)]?\s+(?P<label>.+)$"
)
_HEADING_STYLE = re.compile(r"^(?:title|subtitle|heading\s*\d+)$", re.IGNORECASE)
_KNOWN_HEADINGS = {
    "amendments", "assignment", "confidentiality", "data protection",
    "definitions", "dispute resolution", "entire agreement", "force majeure",
    "governing law", "indemnification", "limitation of liability", "notices",
    "payment", "payment terms", "representations and warranties", "term",
    "termination", "warranties",
}
_NON_HEADING_STARTS = {
    "a", "all", "any", "each", "either", "every", "if", "in", "no",
    "notwithstanding", "provided", "such", "the", "this", "these", "those",
}
_MODAL_OR_SENTENCE_WORDS = {
    "shall", "will", "may", "must", "is", "are", "has", "have", "means",
    "agrees", "undertakes", "represents", "warrants", "pays", "deliver",
}


class ClauseSegmentationError(ValueError):
    """Raised when source blocks cannot safely produce traceable segments."""


@dataclass(frozen=True)
class ClauseSourceSpan:
    source_block_id: int
    start_char: int
    end_char: int
    span_order: int


@dataclass(frozen=True)
class ClauseSegment:
    segment_type: str
    source_order: int
    text: str
    clause_number: str | None
    heading: str | None
    boundary_confidence: float
    uncertain: bool
    spans: tuple[ClauseSourceSpan, ...]
    boundary_rule: str = "unassigned_content"
    boundary_evidence: str = ""
    boundary_uncertainty_reason: str | None = None


@dataclass(frozen=True)
class _Line:
    block: ContractExtractionBlock
    start: int
    end: int
    text: str


@dataclass(frozen=True)
class _Boundary:
    clause_number: str | None
    heading: str | None
    confidence: float
    uncertain: bool
    segment_type: str = "clause"
    rule: str = ""
    evidence: str = ""
    uncertainty_reason: str | None = None


@dataclass(frozen=True)
class SourceCoverageRange:
    start_char: int
    end_char: int
    clause_id: int | None
    source_order: int | None
    segment_type: str | None


@dataclass(frozen=True)
class SourceBlockCoverage:
    source_block_id: int
    block_index: int
    page_number: int | None
    text_length: int
    represented_ranges: tuple[SourceCoverageRange, ...]
    unassigned_ranges: tuple[SourceCoverageRange, ...]
    uncovered_ranges: tuple[tuple[int, int], ...]
    uncovered_non_whitespace_char_count: int


@dataclass(frozen=True)
class SourceCoverage:
    status: str
    blocks: tuple[SourceBlockCoverage, ...]
    errors: tuple[str, ...]


def assess_source_coverage(
    blocks: Sequence[ContractExtractionBlock],
    clauses: Sequence[object],
) -> SourceCoverage:
    """Validate original-text spans and report represented/unassigned source ranges."""
    ordered_blocks = sorted(blocks, key=lambda item: item.block_index)
    block_by_id = {block.id: block for block in ordered_blocks}
    errors: list[str] = []
    intervals: dict[int, list[SourceCoverageRange]] = defaultdict(list)

    for clause in clauses:
        clause_id = getattr(clause, "id", None)
        source_order = getattr(clause, "source_order", None)
        raw_segment_type = getattr(clause, "segment_type", None)
        segment_type = getattr(raw_segment_type, "value", raw_segment_type)
        spans = sorted(
            getattr(clause, "source_spans", getattr(clause, "spans", ())),
            key=lambda span: span.span_order,
        )
        if not spans:
            errors.append(f"clause_without_source_span:{clause_id}")
            continue
        if [span.span_order for span in spans] != list(range(len(spans))):
            errors.append(f"invalid_span_order:{clause_id}")

        source_slices: list[str] = []
        previous_block_index = -1
        previous_start_char = -1
        for span in spans:
            block = block_by_id.get(span.source_block_id)
            if block is None:
                errors.append(f"foreign_source_block:{clause_id}:{span.source_block_id}")
                continue
            if span.start_char < 0 or span.end_char <= span.start_char or span.end_char > len(block.text):
                errors.append(f"invalid_source_range:{clause_id}:{span.source_block_id}")
                continue
            if block.block_index < previous_block_index:
                errors.append(f"source_blocks_out_of_order:{clause_id}")
            if (
                block.block_index == previous_block_index
                and span.start_char < previous_start_char
            ):
                errors.append(f"source_ranges_out_of_order:{clause_id}")
            previous_block_index = block.block_index
            previous_start_char = span.start_char
            source_slices.append(block.text[span.start_char:span.end_char])
            intervals[block.id].append(
                SourceCoverageRange(
                    start_char=span.start_char,
                    end_char=span.end_char,
                    clause_id=clause_id,
                    source_order=source_order,
                    segment_type=segment_type,
                )
            )
        if len(source_slices) == len(spans) and "\n".join(source_slices) != getattr(clause, "text", None):
            errors.append(f"source_text_mismatch:{clause_id}")

    block_reports: list[SourceBlockCoverage] = []
    has_unassigned = False
    has_gaps = False
    for block in ordered_blocks:
        ranges = sorted(intervals.get(block.id, ()), key=lambda item: (item.start_char, item.end_char))
        cursor = 0
        uncovered: list[tuple[int, int]] = []
        for item in ranges:
            if item.start_char < cursor:
                errors.append(f"overlapping_source_ranges:{block.id}")
            if item.start_char > cursor:
                uncovered.extend(_non_whitespace_ranges(block.text, cursor, item.start_char))
            cursor = max(cursor, item.end_char)
        if cursor < len(block.text):
            uncovered.extend(_non_whitespace_ranges(block.text, cursor, len(block.text)))
        unassigned = tuple(item for item in ranges if item.segment_type == "unassigned")
        uncovered_count = sum(end - start for start, end in uncovered)
        has_unassigned = has_unassigned or any(
            any(not character.isspace() for character in block.text[item.start_char:item.end_char])
            for item in unassigned
        )
        has_gaps = has_gaps or uncovered_count > 0
        block_reports.append(
            SourceBlockCoverage(
                source_block_id=block.id,
                block_index=block.block_index,
                page_number=block.page_number,
                text_length=len(block.text),
                represented_ranges=tuple(ranges),
                unassigned_ranges=unassigned,
                uncovered_ranges=tuple(uncovered),
                uncovered_non_whitespace_char_count=uncovered_count,
            )
        )
    if errors:
        status = "invalid"
    elif has_gaps:
        status = "has_gaps"
    elif has_unassigned:
        status = "has_unassigned"
    else:
        status = "complete"
    return SourceCoverage(status, tuple(block_reports), tuple(sorted(set(errors))))


def _non_whitespace_ranges(text: str, start: int, end: int) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    cursor = start
    while cursor < end:
        while cursor < end and text[cursor].isspace():
            cursor += 1
        range_start = cursor
        while cursor < end and not text[cursor].isspace():
            cursor += 1
        if range_start < cursor:
            ranges.append((range_start, cursor))
    return ranges


def identify_clause_segments(
    blocks: Sequence[ContractExtractionBlock],
    structure_elements: Sequence[ContractStructureElement] = (),
) -> list[ClauseSegment]:
    """Segment readable content, retaining leading/unassigned material explicitly."""
    ordered_blocks = sorted(blocks, key=lambda block: block.block_index)
    if not ordered_blocks:
        raise ClauseSegmentationError("No extraction blocks are available.")
    if len({block.id for block in ordered_blocks}) != len(ordered_blocks):
        raise ClauseSegmentationError("Extraction block references are invalid.")
    block_ids = {block.id for block in ordered_blocks}
    if any(element.source_block_id not in block_ids for element in structure_elements):
        raise ClauseSegmentationError("Structure references do not match the extraction.")

    lines = [line for block in ordered_blocks for line in _lines(block)]
    if not lines:
        return []

    elements_by_block: dict[int, list[ContractStructureElement]] = defaultdict(list)
    for element in structure_elements:
        elements_by_block[element.source_block_id].append(element)
    boundaries: list[tuple[int, _Boundary]] = []
    for index, line in enumerate(lines):
        boundary = _identify_boundary(line, elements_by_block.get(line.block.id, ()))
        if boundary is not None:
            boundaries.append((index, boundary))

    # Prefix text is not silently dropped. It remains explicitly unassigned.
    chunks: list[tuple[int, int, _Boundary | None]] = []
    cursor = 0
    for boundary_position, (boundary_index, boundary) in enumerate(boundaries):
        if cursor < boundary_index:
            chunks.append((cursor, boundary_index, None))
        cursor = boundary_index
        # The next boundary closes this segment; body paragraphs continue into it.
        next_index = (
            boundaries[boundary_position + 1][0]
            if boundary_position + 1 < len(boundaries)
            else len(lines)
        )
        chunks.append((boundary_index, next_index, boundary))
        cursor = next_index
    if not boundaries:
        chunks.append((0, len(lines), None))
    elif cursor < len(lines):
        # Normally the last boundary already spans to end; this guards future edits.
        chunks.append((cursor, len(lines), None))

    results: list[ClauseSegment] = []
    blocks_by_id = {block.id: block for block in ordered_blocks}
    for start_index, end_index, boundary in chunks:
        selected = lines[start_index:end_index]
        if not selected:
            continue
        spans = _spans_for_lines(selected)
        if not spans:
            continue
        text = "\n".join(
            blocks_by_id[span.source_block_id].text[
                span.start_char : span.end_char
            ]
            for span in spans
        )
        boundary_rule = boundary.rule if boundary else "unassigned_without_boundary"
        boundary_evidence = boundary.evidence if boundary else text
        uncertainty_reason = (
            boundary.uncertainty_reason
            if boundary
            else "no_reliable_boundary_evidence"
        )
        uncertain = boundary.uncertain if boundary else True
        if (
            boundary is not None
            and boundary.segment_type == "clause"
            and len(selected) == 1
        ):
            uncertain = True
            uncertainty_reason = "heading_has_no_following_provision_text"
        results.append(
            ClauseSegment(
                segment_type=(
                    boundary.segment_type if boundary is not None else "unassigned"
                ),
                source_order=len(results),
                text=text,
                clause_number=(
                    boundary.clause_number
                    if boundary and boundary.segment_type == "clause"
                    else None
                ),
                heading=(
                    boundary.heading
                    if boundary and boundary.segment_type == "clause"
                    else None
                ),
                boundary_confidence=(
                    boundary.confidence
                    if boundary and boundary.segment_type == "clause"
                    else 0.0
                ),
                uncertain=uncertain,
                spans=spans,
                boundary_rule=boundary_rule,
                boundary_evidence=boundary_evidence,
                boundary_uncertainty_reason=uncertainty_reason,
            )
        )
    return results


def _lines(block: ContractExtractionBlock) -> list[_Line]:
    lines: list[_Line] = []
    offset = 0
    for piece in block.text.splitlines(keepends=True):
        content = piece.rstrip("\r\n")
        end = offset + len(content)
        if content.strip():
            lines.append(_Line(block=block, start=offset, end=end, text=content))
        offset += len(piece)
    if not block.text and not lines:
        return []
    if block.text and not block.text.splitlines(keepends=True) and block.text.strip():
        lines.append(_Line(block=block, start=0, end=len(block.text), text=block.text))
    return lines


def _identify_boundary(
    line: _Line,
    elements: Sequence[ContractStructureElement],
) -> _Boundary | None:
    text = line.text.strip()
    if not text:
        return None
    matching = [
        element
        for element in elements
        if " ".join(element.text.split()).casefold() == " ".join(text.split()).casefold()
        and element.element_type
        in {StructureElementType.HEADING, StructureElementType.SECTION, StructureElementType.SUBSECTION}
    ]
    structural = max(matching, key=lambda item: item.confidence, default=None)

    article = _ARTICLE_OR_SECTION.match(text)
    if article:
        return _Boundary(
            article.group("number"),
            article.group("label").strip() or None,
            CONFIDENCE_EXPLICIT_SECTION,
            False,
            rule="explicit_article_or_section_marker",
            evidence=text,
        )

    numbered = _NUMBERED_HEADING.match(text)
    if numbered:
        number = numbered.group("number")
        if number.isalpha() and text[len(number) : len(number) + 1] not in {".", ")"}:
            return None
        label = numbered.group("label").strip()
        if structural is not None and structural.confidence >= 0.72:
            return _Boundary(
                structural.section_number or number,
                label,
                min(CONFIDENCE_EXPLICIT_SECTION, structural.confidence),
                structural.uncertain,
                rule="structure_confirmed_numbered_heading",
                evidence=(
                    f"{structural.element_type.value} structure element matched source line; "
                    f"structure confidence={structural.confidence:.2f}; line={text!r}"
                ),
                uncertainty_reason=(
                    "source_structure_marked_uncertain" if structural.uncertain else None
                ),
            )
        if _looks_like_heading(label):
            return _Boundary(
                number,
                label,
                CONFIDENCE_PLAUSIBLE_NUMBERED_HEADING,
                True,
                rule="plausible_numbered_heading_without_structure",
                evidence=text,
                uncertainty_reason="numbered_heading_is_not_conclusive_clause_evidence",
            )
        # Preserve weak numbered paragraphs separately without asserting that they
        # are clauses or assigning them to the preceding clause.
        return _Boundary(
            None,
            None,
            0.0,
            True,
            segment_type="unassigned",
            rule="weak_numbered_paragraph_retained_unassigned",
            evidence=text,
            uncertainty_reason="numbered_line_did_not_meet_heading_evidence_threshold",
        )

    style = (line.block.paragraph_style or "").strip().replace("_", " ")
    if _HEADING_STYLE.match(style) and style.casefold() != "title":
        return _Boundary(
            None,
            text,
            CONFIDENCE_STRUCTURE_HEADING,
            False,
            rule="document_heading_paragraph_style",
            evidence=f"paragraph_style={style!r}; source_line={text!r}",
        )
    if structural is not None and structural.confidence >= 0.85 and not structural.uncertain:
        return _Boundary(
            structural.section_number,
            text,
            structural.confidence,
            False,
            rule="confident_document_structure_heading",
            evidence=(
                f"{structural.element_type.value} structure element matched source line; "
                f"structure confidence={structural.confidence:.2f}; line={text!r}"
            ),
        )
    heading_key = text.rstrip(":").strip().casefold()
    if heading_key in _KNOWN_HEADINGS:
        return _Boundary(
            None,
            text.rstrip(":"),
            CONFIDENCE_RECOGNIZED_HEADING,
            False,
            rule="recognized_contract_heading",
            evidence=text,
        )
    return None


def _looks_like_heading(text: str) -> bool:
    words = text.rstrip(":").split()
    if not words or len(words) > 10 or text.rstrip().endswith((".", "!", "?", ";")):
        return False
    if words[0].casefold() in _NON_HEADING_STARTS:
        return False
    if any(word.casefold().strip(".,:;()") in _MODAL_OR_SENTENCE_WORDS for word in words):
        return False
    return text.casefold().rstrip(":") in _KNOWN_HEADINGS or all(
        not word[:1].isalpha() or word[:1].isupper() for word in words
    )


def _spans_for_lines(lines: Sequence[_Line]) -> tuple[ClauseSourceSpan, ...]:
    by_block: dict[int, list[_Line]] = {}
    for line in lines:
        by_block.setdefault(line.block.id, []).append(line)
    ordered = sorted(
        by_block.items(), key=lambda item: min(line.block.block_index for line in item[1])
    )
    return tuple(
        ClauseSourceSpan(
            source_block_id=block_id,
            start_char=min(line.start for line in source_lines),
            end_char=max(line.end for line in source_lines),
            span_order=order,
        )
        for order, (block_id, source_lines) in enumerate(ordered)
    )
