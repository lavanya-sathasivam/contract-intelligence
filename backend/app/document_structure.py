import re
from dataclasses import dataclass
from collections.abc import Sequence

from app.models.contract import (
    ContractExtractionBlock,
    ExtractionBlockType,
    StructureElementType,
)


_NUMBERED_SECTION = re.compile(
    r"^(?:(?:section|article)\s+)?"
    r"(?P<number>\d+(?:\.\d+)*|[IVXLCDM]+)[.)]?\s*[:.)\-–—]?\s+"
    r"(?P<label>.+)$",
    re.IGNORECASE,
)
_NUMBERED_LIST = re.compile(r"^(?:\(\d+\)|\d+[.)]|[A-Za-z][.)])\s+")
_BULLETED_LIST = re.compile(r"^[-*•▪◦‣]\s+")
_HEADING_STYLE = re.compile(r"^heading\s*(\d+)$", re.IGNORECASE)
_SMALL_TITLE_WORDS = {"a", "an", "and", "for", "in", "of", "on", "or", "the", "to"}


class StructureRecognitionError(ValueError):
    pass


@dataclass(frozen=True)
class RecognizedStructureElement:
    source_block_id: int
    block_order: int
    element_order: int
    element_type: StructureElementType
    text: str
    section_number: str | None
    parent_index: int | None
    hierarchy_level: int
    page_number: int | None
    confidence: float
    uncertain: bool


@dataclass(frozen=True)
class _Classification:
    element_type: StructureElementType
    section_number: str | None = None
    hierarchy_level: int = 0
    confidence: float = 0.0
    uncertain: bool = False
    list_level: int = 0


def recognize_document_structure(
    blocks: Sequence[ContractExtractionBlock],
) -> list[RecognizedStructureElement]:
    ordered_blocks = sorted(blocks, key=lambda block: block.block_index)
    if not ordered_blocks or not any(block.text.strip() for block in ordered_blocks):
        raise StructureRecognitionError("No readable extraction blocks are available.")

    recognized: list[RecognizedStructureElement] = []
    heading_stack: list[int] = []
    list_stack: list[tuple[int, int]] = []
    first_content_seen = False

    for block in ordered_blocks:
        pieces = (
            block.text.splitlines(keepends=True) or [""]
            if block.block_type is ExtractionBlockType.PAGE
            else [block.text]
        )
        for element_order, text in enumerate(pieces):
            normalized = text.strip()
            classification = _classify(
                normalized,
                block,
                is_first_content=bool(normalized) and not first_content_seen,
            )
            if normalized:
                first_content_seen = True

            parent_index: int | None = None
            if classification.element_type in {
                StructureElementType.TITLE,
                StructureElementType.HEADING,
                StructureElementType.SECTION,
                StructureElementType.SUBSECTION,
            }:
                list_stack.clear()
                level = classification.hierarchy_level
                while (
                    heading_stack
                    and recognized[heading_stack[-1]].hierarchy_level >= level
                ):
                    heading_stack.pop()
                if heading_stack:
                    parent_index = heading_stack[-1]
                hierarchy_level = level
            else:
                if classification.element_type in {
                    StructureElementType.NUMBERED_LIST,
                    StructureElementType.BULLETED_LIST,
                }:
                    list_level = classification.list_level
                    if list_level == 0:
                        list_stack.clear()
                    else:
                        while list_stack and list_stack[-1][1] >= list_level:
                            list_stack.pop()
                        if list_stack:
                            parent_index = list_stack[-1][0]
                else:
                    list_stack.clear()
                if parent_index is None and heading_stack:
                    parent_index = heading_stack[-1]
                hierarchy_level = (
                    recognized[parent_index].hierarchy_level + 1
                    if parent_index is not None
                    else classification.list_level
                )

            current_index = len(recognized)
            recognized.append(
                RecognizedStructureElement(
                    source_block_id=block.id,
                    block_order=block.block_index,
                    element_order=element_order,
                    element_type=classification.element_type,
                    text=text,
                    section_number=classification.section_number,
                    parent_index=parent_index,
                    hierarchy_level=hierarchy_level,
                    page_number=block.page_number,
                    confidence=classification.confidence,
                    uncertain=classification.uncertain,
                )
            )
            if classification.element_type in {
                StructureElementType.NUMBERED_LIST,
                StructureElementType.BULLETED_LIST,
            }:
                list_stack.append((current_index, classification.list_level))
            elif classification.element_type in {
                StructureElementType.TITLE,
                StructureElementType.HEADING,
                StructureElementType.SECTION,
                StructureElementType.SUBSECTION,
            }:
                heading_stack.append(current_index)

    return recognized


def _classify(
    text: str,
    block: ContractExtractionBlock,
    *,
    is_first_content: bool,
) -> _Classification:
    style = (block.paragraph_style or "").strip()
    normalized_style = re.sub(r"[\s_-]+", "", style).casefold()
    if normalized_style == "title":
        return _Classification(StructureElementType.TITLE, confidence=0.99)
    heading_style = _HEADING_STYLE.match(style.strip().replace("_", " "))
    if heading_style:
        style_level = max(1, int(heading_style.group(1)))
        return _section_classification(
            text, fallback_level=style_level, confidence=0.98, uncertain=False
        )
    if normalized_style == "subtitle":
        return _Classification(
            StructureElementType.HEADING,
            hierarchy_level=1,
            confidence=0.9,
            uncertain=False,
        )

    if block.block_type is ExtractionBlockType.TABLE:
        return _Classification(
            StructureElementType.TABLE, confidence=0.99, uncertain=False
        )

    if block.list_format is not None:
        list_format = block.list_format.casefold()
        if "bullet" in list_format:
            element_type = StructureElementType.BULLETED_LIST
        elif list_format == "unknown":
            return _unclassified()
        else:
            element_type = StructureElementType.NUMBERED_LIST
        return _Classification(
            element_type,
            hierarchy_level=max(0, block.list_level or 0),
            confidence=0.96,
            uncertain=False,
            list_level=max(0, block.list_level or 0),
        )
    if normalized_style in {"listparagraph", "list"}:
        return _unclassified()

    if not text:
        return _unclassified()
    if text.casefold().startswith("title:"):
        return _Classification(StructureElementType.TITLE, confidence=0.9)
    if _BULLETED_LIST.match(text):
        return _Classification(
            StructureElementType.BULLETED_LIST,
            hierarchy_level=0,
            confidence=0.78,
            uncertain=True,
        )

    section = _section_classification(
        text, fallback_level=None, confidence=0.78, uncertain=True
    )
    if section is not None:
        return section
    if _NUMBERED_LIST.match(text):
        return _Classification(
            StructureElementType.NUMBERED_LIST,
            hierarchy_level=0,
            confidence=0.7,
            uncertain=True,
        )
    if _is_uppercase_heading(text):
        if is_first_content and block.block_type is ExtractionBlockType.PAGE:
            return _Classification(
                StructureElementType.TITLE,
                hierarchy_level=0,
                confidence=0.7,
                uncertain=True,
            )
        return _Classification(
            StructureElementType.HEADING,
            hierarchy_level=1,
            confidence=0.68,
            uncertain=True,
        )
    if len(text.split()) >= 4 or text.endswith((".", "!", "?", ";")):
        return _Classification(
            StructureElementType.PARAGRAPH, confidence=0.78, uncertain=False
        )
    return _unclassified()


def _section_classification(
    text: str,
    *,
    fallback_level: int | None,
    confidence: float,
    uncertain: bool,
) -> _Classification | None:
    match = _NUMBERED_SECTION.match(text)
    if match is None:
        if fallback_level is not None:
            return _Classification(
                StructureElementType.HEADING,
                hierarchy_level=fallback_level,
                confidence=confidence,
                uncertain=uncertain,
            )
        return None

    number = match.group("number").rstrip(".")
    label = match.group("label").strip()
    numeric_parts = number.split(".")
    numbered_level = len(numeric_parts) if number[0].isdigit() else 1
    has_explicit_section_label = text.casefold().startswith(("section ", "article "))
    if (
        numbered_level == 1
        and not has_explicit_section_label
        and not fallback_level
        and not _looks_like_title_label(label)
    ):
        return None
    level = fallback_level or numbered_level
    element_type = (
        StructureElementType.SECTION
        if level <= 1
        else StructureElementType.SUBSECTION
    )
    return _Classification(
        element_type,
        section_number=number,
        hierarchy_level=level,
        confidence=confidence if fallback_level is None else max(confidence, 0.92),
        uncertain=uncertain if fallback_level is None else False,
    )


def _looks_like_title_label(label: str) -> bool:
    if label.isupper() and len(label.split()) <= 16:
        return True
    words = label.split()
    return bool(words) and len(words) <= 6 and all(
        word.casefold() in _SMALL_TITLE_WORDS
        or word[:1].isupper()
        for word in words
    )


def _is_uppercase_heading(text: str) -> bool:
    letters = [character for character in text if character.isalpha()]
    return (
        bool(letters)
        and text.upper() == text
        and len(text.split()) <= 16
        and not text.endswith((".", "!", "?", ";"))
    )


def _unclassified() -> _Classification:
    return _Classification(
        StructureElementType.UNCLASSIFIED,
        confidence=0.35,
        uncertain=True,
    )
