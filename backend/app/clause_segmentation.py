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


CLAUSE_SEGMENTATION_RULESET_VERSION = "1.0"

_ARTICLE_OR_SECTION = re.compile(
    r"^(?:article|section)\s+(?P<number>(?:\d+(?:\.\d+)*|[ivxlcdm]+))"
    r"\s*(?:[:.)\-–—]\s*)?(?P<label>.*)$",
    re.IGNORECASE,
)
_NUMBERED_HEADING = re.compile(
    r"^(?P<number>(?:\d+(?:\.\d+)+|\d+|[A-Z]))[.)]?\s+(?P<label>.+)$"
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
                uncertain=boundary.uncertain if boundary else True,
                spans=spans,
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
            article.group("number"), article.group("label").strip() or None, 0.98, False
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
                min(0.97, structural.confidence),
                structural.uncertain,
            )
        if _looks_like_heading(label):
            return _Boundary(number, label, 0.78, True)
        # Preserve weak numbered paragraphs separately without asserting that they
        # are clauses or assigning them to the preceding clause.
        return _Boundary(None, None, 0.0, True, segment_type="unassigned")

    style = (line.block.paragraph_style or "").strip().replace("_", " ")
    if _HEADING_STYLE.match(style) and style.casefold() != "title":
        return _Boundary(None, text, 0.95, False)
    if structural is not None and structural.confidence >= 0.85 and not structural.uncertain:
        return _Boundary(structural.section_number, text, structural.confidence, False)
    heading_key = text.rstrip(":").strip().casefold()
    if heading_key in _KNOWN_HEADINGS:
        return _Boundary(None, text.rstrip(":"), 0.86, False)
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
