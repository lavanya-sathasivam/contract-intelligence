import re
import zipfile
from datetime import date, datetime
from typing import BinaryIO
from xml.etree import ElementTree

from pypdf import PdfReader
from pypdf.errors import PdfReadError, PdfStreamError

from app.schemas import (
    ContractMetadataSuggestions,
    DateFieldSuggestion,
    SuggestionStatus,
    TextFieldSuggestion,
)
from app.storage import InvalidUploadError, LocalDocumentStorage


TITLE_TERMS = re.compile(
    r"\b(?:agreement|contract|amendment|deed|lease|licen[cs]e|"
    r"statement\s+of\s+work|terms\s+of\s+service)\b",
    re.IGNORECASE,
)
CLIENT_LABEL = re.compile(r"\bclient(?:\s+name)?\s*[:=]\s*(?P<value>[^\n;]{2,120})", re.I)
CLIENT_MEANS = re.compile(r"\bclient\b\s+means\s+(?P<value>[^.;\n]{2,120})", re.I)
CLIENT_ROLE = re.compile(
    r"(?P<value>[A-Z][A-Za-z0-9&.,'’()\- ]{1,120}?)\s*"
    r"\(\s*(?:the\s+)?[\"“']?client[\"”']?\s*\)",
    re.IGNORECASE,
)
MONTH = (
    r"January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec"
)
DATE_TOKEN = re.compile(
    rf"(?:\b(?:{MONTH})\s+\d{{1,2}}(?:st|nd|rd|th)?[,]?\s+\d{{4}}\b"
    rf"|\b\d{{1,2}}\s+(?:{MONTH})\s+\d{{4}}\b"
    r"|\b\d{4}-\d{2}-\d{2}\b"
    r"|\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b)",
    re.IGNORECASE,
)
EFFECTIVE_LABEL = re.compile(r"\bEffective\s+(?:Date|as\s+of)\b", re.IGNORECASE)
EXPIRATION_LABEL = re.compile(
    r"\b(?:Expiration|Expiry)(?:\s+Date)?\b|\bExpires?\s+(?:on|as\s+of)\b",
    re.IGNORECASE,
)
DATE_PREFIX = re.compile(
    r"^\s*[:=–—-]?\s*(?:(?:is|means|shall\s+be|will\s+be|as\s+of)\s+)?"
    r"\(?\s*",
    re.IGNORECASE,
)
def extract_document_text(source: BinaryIO, filename: str | None) -> str:
    _, extension = LocalDocumentStorage.validate_filename(filename)
    source.seek(0)
    header = source.read(8)
    source.seek(0)
    if not header:
        raise InvalidUploadError("Empty files cannot be analyzed.")

    if extension == ".pdf":
        if not header.startswith(b"%PDF-"):
            raise InvalidUploadError("The file contents are not a valid PDF.")
        return _extract_pdf_text(source)
    return _extract_docx_text(source)


def _extract_pdf_text(source: BinaryIO) -> str:
    try:
        reader = PdfReader(source, strict=False)
        if reader.is_encrypted:
            return ""
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except (PdfReadError, PdfStreamError, EOFError, OSError, ValueError) as error:
        raise InvalidUploadError("The PDF document could not be read.") from error


def _extract_docx_text(source: BinaryIO) -> str:
    LocalDocumentStorage._validate_docx(source)
    source.seek(0)
    try:
        with zipfile.ZipFile(source) as archive:
            relevant_parts = [
                name
                for name in archive.namelist()
                if name == "word/document.xml"
                or re.fullmatch(r"word/(?:header|footer)\d+\.xml", name)
            ]
            paragraphs: list[str] = []
            for name in relevant_parts:
                root = ElementTree.fromstring(archive.read(name))
                namespace = root.tag[1:].split("}", 1)[0]
                for paragraph in root.iter(f"{{{namespace}}}p"):
                    text = "".join(
                        node.text or "" for node in paragraph.iter(f"{{{namespace}}}t")
                    )
                    if text:
                        paragraphs.append(text)
            return "\n".join(paragraphs)
    except InvalidUploadError:
        raise
    except (zipfile.BadZipFile, ElementTree.ParseError, OSError) as error:
        raise InvalidUploadError("The DOCX document could not be read.") from error


def suggest_metadata(text: str) -> ContractMetadataSuggestions:
    return ContractMetadataSuggestions(
        title=_suggest_title(text),
        client=_suggest_client(text),
        effective_date=_suggest_date(text, EFFECTIVE_LABEL, "effective date"),
        expiration_date=_suggest_date(text, EXPIRATION_LABEL, "expiration date"),
    )


def _suggest_title(text: str) -> TextFieldSuggestion:
    candidates: dict[str, str] = {}
    for line in (line.strip() for line in text.splitlines()[:30]):
        candidate = re.sub(r"^(?:title\s*[:=-]\s*)", "", line, flags=re.IGNORECASE)
        candidate = candidate.strip(" \t\"'“”‘’")
        if (
            not candidate
            or len(candidate) > 160
            or len(candidate.split()) < 2
            or candidate.endswith((".", "!", "?", ";", ":"))
            or not TITLE_TERMS.search(candidate)
            or re.search(r"\b(?:effective|expiration)\s+date\b", candidate, re.I)
            or re.match(r"^(?:this|between)\b", candidate, re.I)
        ):
            continue
        candidates.setdefault(candidate.casefold(), candidate)

    if len(candidates) == 1:
        return TextFieldSuggestion(
            value=next(iter(candidates.values())),
            status=SuggestionStatus.SUGGESTED,
        )
    if len(candidates) > 1:
        return TextFieldSuggestion(
            value=None,
            status=SuggestionStatus.AMBIGUOUS,
            reason="More than one contract-title heading was found.",
        )
    return TextFieldSuggestion(
        value=None,
        status=SuggestionStatus.UNAVAILABLE,
        reason="No unambiguous contract-title heading was found.",
    )


def _suggest_client(text: str) -> TextFieldSuggestion:
    values: dict[str, str] = {}
    for pattern in (CLIENT_LABEL, CLIENT_MEANS, CLIENT_ROLE):
        for match in pattern.finditer(text):
            candidate = _clean_client_name(match.group("value"))
            if candidate:
                values.setdefault(candidate.casefold(), candidate)

    if len(values) == 1:
        return TextFieldSuggestion(
            value=next(iter(values.values())),
            status=SuggestionStatus.SUGGESTED,
        )
    if len(values) > 1:
        return TextFieldSuggestion(
            value=None,
            status=SuggestionStatus.AMBIGUOUS,
            reason="More than one party is explicitly identified as the client.",
        )
    return TextFieldSuggestion(
        value=None,
        status=SuggestionStatus.UNAVAILABLE,
        reason="The document does not explicitly identify a client.",
    )


def _clean_client_name(value: str) -> str:
    value = value.strip().strip(" \t,;:-")
    if "between" in value.casefold():
        value = re.split(r"\bbetween\b", value, flags=re.IGNORECASE)[-1].strip()
    if not value or len(value) > 120 or len(value.split()) > 12:
        return ""
    if re.match(
        r"^(?:this|the\s+agreement|agreement|by|entered|made|executed)\b",
        value,
        re.IGNORECASE,
    ):
        return ""
    if re.search(r"\b(?:is|means|shall|will|agrees|has)\b", value, re.I):
        return ""
    return value


def _suggest_date(
    text: str, label_pattern: re.Pattern[str], field_name: str
) -> DateFieldSuggestion:
    values: set[date] = set()
    ambiguous_numeric_date = False
    for label in label_pattern.finditer(text):
        tail = text[label.end() : label.end() + 100]
        prefix = DATE_PREFIX.match(tail)
        if prefix is None:
            continue
        date_match = DATE_TOKEN.match(tail[prefix.end() :])
        if date_match is None:
            continue
        token = date_match.group(0)
        parsed_date = _parse_date(token)
        if parsed_date is None:
            if re.fullmatch(r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}", token):
                ambiguous_numeric_date = True
            continue
        values.add(parsed_date)

    if ambiguous_numeric_date or len(values) > 1:
        return DateFieldSuggestion(
            value=None,
            status=SuggestionStatus.AMBIGUOUS,
            reason=f"The {field_name} is stated in an ambiguous or conflicting format.",
        )
    if len(values) == 1:
        return DateFieldSuggestion(
            value=next(iter(values)),
            status=SuggestionStatus.SUGGESTED,
        )
    return DateFieldSuggestion(
        value=None,
        status=SuggestionStatus.UNAVAILABLE,
        reason=f"No unambiguous {field_name} was found.",
    )


def _parse_date(value: str) -> date | None:
    normalized = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", value, flags=re.IGNORECASE)
    formats = (
        "%Y-%m-%d",
        "%B %d, %Y",
        "%B %d %Y",
        "%b %d, %Y",
        "%b %d %Y",
        "%d %B %Y",
        "%d %b %Y",
    )
    for date_format in formats:
        try:
            return datetime.strptime(normalized, date_format).date()
        except ValueError:
            continue
    return None
