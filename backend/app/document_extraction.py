import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from pypdf import PdfReader
from pypdf.errors import PdfReadError, PdfStreamError

from app.models.contract import ExtractionBlockType


DOCX_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
WORDPROCESSING_NAMESPACE = (
    "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
)
WORDPROCESSING = f"{{{WORDPROCESSING_NAMESPACE}}}"


class DocumentExtractionError(ValueError):
    pass


@dataclass(frozen=True)
class ExtractedTextBlock:
    block_index: int
    block_type: ExtractionBlockType
    page_number: int | None
    text: str
    paragraph_style: str | None = None
    list_format: str | None = None
    list_level: int | None = None


def extract_document(path: Path, content_type: str) -> list[ExtractedTextBlock]:
    if content_type == "application/pdf":
        return _extract_pdf(path)
    if content_type == DOCX_CONTENT_TYPE:
        return _extract_docx(path)
    raise DocumentExtractionError("Only PDF and DOCX documents can be extracted.")


def _extract_pdf(path: Path) -> list[ExtractedTextBlock]:
    try:
        reader = PdfReader(path, strict=False)
        if reader.is_encrypted:
            raise DocumentExtractionError(
                "Password-protected PDF documents are not supported."
            )
        blocks = [
            ExtractedTextBlock(
                block_index=page_index,
                block_type=ExtractionBlockType.PAGE,
                page_number=page_index + 1,
                text=page.extract_text() or "",
            )
            for page_index, page in enumerate(reader.pages)
        ]
    except DocumentExtractionError:
        raise
    except (PdfReadError, PdfStreamError, EOFError, OSError, ValueError) as error:
        raise DocumentExtractionError("PDF text could not be extracted.") from error

    if not any(block.text.strip() for block in blocks):
        raise DocumentExtractionError(
            "No selectable text was found. Scanned PDFs requiring OCR are not supported."
        )
    return blocks


def _extract_docx(path: Path) -> list[ExtractedTextBlock]:
    try:
        with zipfile.ZipFile(path) as archive:
            document = ElementTree.fromstring(archive.read("word/document.xml"))
            numbering_formats = _numbering_formats(archive)
        body = next(
            (child for child in document if child.tag == f"{WORDPROCESSING}body"),
            None,
        )
        if body is None:
            raise DocumentExtractionError("The DOCX document body could not be read.")

        blocks: list[ExtractedTextBlock] = []
        for element in body:
            if element.tag == f"{WORDPROCESSING}p":
                text = _paragraph_text(element)
                if text.strip():
                    style, list_format, list_level = _paragraph_metadata(
                        element, numbering_formats
                    )
                    blocks.append(
                        ExtractedTextBlock(
                            block_index=len(blocks),
                            block_type=ExtractionBlockType.PARAGRAPH,
                            page_number=None,
                            text=text,
                            paragraph_style=style,
                            list_format=list_format,
                            list_level=list_level,
                        )
                    )
            elif element.tag == f"{WORDPROCESSING}tbl":
                text = _table_text(element)
                if text.strip():
                    blocks.append(
                        ExtractedTextBlock(
                            block_index=len(blocks),
                            block_type=ExtractionBlockType.TABLE,
                            page_number=None,
                            text=text,
                        )
                    )
    except DocumentExtractionError:
        raise
    except (
        zipfile.BadZipFile,
        ElementTree.ParseError,
        OSError,
        KeyError,
        RuntimeError,
        NotImplementedError,
    ) as error:
        raise DocumentExtractionError("DOCX text could not be extracted.") from error

    if not blocks:
        raise DocumentExtractionError("No readable text was found in the DOCX document.")
    return blocks


def _numbering_formats(archive: zipfile.ZipFile) -> dict[tuple[int, int], str]:
    try:
        numbering = ElementTree.fromstring(archive.read("word/numbering.xml"))
    except KeyError:
        return {}
    except ElementTree.ParseError:
        return {}

    abstract_formats: dict[tuple[int, int], str] = {}
    for abstract in numbering.findall(f"{WORDPROCESSING}abstractNum"):
        abstract_id = abstract.get(f"{WORDPROCESSING}abstractNumId")
        if abstract_id is None:
            continue
        for level in abstract.findall(f"{WORDPROCESSING}lvl"):
            level_id = level.get(f"{WORDPROCESSING}ilvl")
            number_format = level.find(f"{WORDPROCESSING}numFmt")
            if level_id is not None and number_format is not None:
                try:
                    abstract_formats[(int(abstract_id), int(level_id))] = (
                        number_format.get(f"{WORDPROCESSING}val", "unknown")
                    )
                except ValueError:
                    continue

    formats: dict[tuple[int, int], str] = {}
    for numbering_instance in numbering.findall(f"{WORDPROCESSING}num"):
        number_id = numbering_instance.get(f"{WORDPROCESSING}numId")
        abstract_reference = numbering_instance.find(
            f"{WORDPROCESSING}abstractNumId"
        )
        if number_id is None or abstract_reference is None:
            continue
        try:
            parsed_number_id = int(number_id)
            abstract_id = int(
                abstract_reference.get(f"{WORDPROCESSING}val", "")
            )
        except ValueError:
            continue
        formats.update(
            {
                (parsed_number_id, level_id): number_format
                for (mapped_abstract_id, level_id), number_format in abstract_formats.items()
                if mapped_abstract_id == abstract_id
            }
        )
        for override in numbering_instance.findall(f"{WORDPROCESSING}lvlOverride"):
            level_id = override.get(f"{WORDPROCESSING}ilvl")
            level = override.find(f"{WORDPROCESSING}lvl")
            number_format = (
                level.find(f"{WORDPROCESSING}numFmt")
                if level is not None
                else None
            )
            if level_id is not None and number_format is not None:
                try:
                    formats[(parsed_number_id, int(level_id))] = number_format.get(
                        f"{WORDPROCESSING}val", "unknown"
                    )
                except ValueError:
                    continue
    return formats


def _paragraph_metadata(
    paragraph: ElementTree.Element,
    numbering_formats: dict[tuple[int, int], str],
) -> tuple[str | None, str | None, int | None]:
    properties = paragraph.find(f"{WORDPROCESSING}pPr")
    if properties is None:
        return None, None, None

    style_element = properties.find(f"{WORDPROCESSING}pStyle")
    style = (
        style_element.get(f"{WORDPROCESSING}val")
        if style_element is not None
        else None
    )
    numbering = properties.find(f"{WORDPROCESSING}numPr")
    if numbering is None:
        return style, None, None

    level_element = numbering.find(f"{WORDPROCESSING}ilvl")
    number_element = numbering.find(f"{WORDPROCESSING}numId")
    try:
        level = (
            int(level_element.get(f"{WORDPROCESSING}val", "0"))
            if level_element is not None
            else 0
        )
        number_id = (
            int(number_element.get(f"{WORDPROCESSING}val", ""))
            if number_element is not None
            else None
        )
    except ValueError:
        return style, "unknown", 0
    list_format = (
        numbering_formats.get((number_id, level), "unknown")
        if number_id is not None
        else "unknown"
    )
    return style, list_format, level


def _paragraph_text(paragraph: ElementTree.Element) -> str:
    parts: list[str] = []
    for element in paragraph.iter():
        if element.tag == f"{WORDPROCESSING}t":
            parts.append(element.text or "")
        elif element.tag == f"{WORDPROCESSING}tab":
            parts.append("\t")
        elif element.tag in {f"{WORDPROCESSING}br", f"{WORDPROCESSING}cr"}:
            parts.append("\n")
    return "".join(parts)


def _table_text(table: ElementTree.Element) -> str:
    rows: list[str] = []
    for row in table.findall(f"{WORDPROCESSING}tr"):
        cells: list[str] = []
        for cell in row.findall(f"{WORDPROCESSING}tc"):
            paragraphs = [
                _paragraph_text(paragraph)
                for paragraph in cell.findall(f".//{WORDPROCESSING}p")
            ]
            cells.append("\n".join(paragraphs))
        rows.append("\t".join(cells))
    return "\n".join(rows)
