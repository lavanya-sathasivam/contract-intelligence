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
                    blocks.append(
                        ExtractedTextBlock(
                            block_index=len(blocks),
                            block_type=ExtractionBlockType.PARAGRAPH,
                            page_number=None,
                            text=text,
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
