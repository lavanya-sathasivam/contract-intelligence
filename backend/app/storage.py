import hashlib
import logging
import os
import re
import tempfile
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO
from xml.etree import ElementTree

from pypdf import PdfReader
from pypdf.errors import PdfReadError, PdfStreamError

logger = logging.getLogger(__name__)

CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
CONTENT_TYPES_NAMESPACES = {
    "http://schemas.openxmlformats.org/package/2006/content-types",
    "http://purl.oclc.org/ooxml/package/content-types",
}
WORDPROCESSING_NAMESPACES = {
    "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "http://purl.oclc.org/ooxml/wordprocessingml/main",
}
INVALID_FILENAME_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")


class InvalidUploadError(ValueError):
    pass


class DocumentStorageError(RuntimeError):
    pass


class StoredDocumentNotFoundError(DocumentStorageError):
    pass


@dataclass(frozen=True)
class StoredDocument:
    storage_key: str
    original_filename: str
    content_type: str
    file_size: int
    sha256: str


class LocalDocumentStorage:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    @staticmethod
    def validate_filename(filename: str | None) -> tuple[str, str]:
        if not filename or filename != filename.strip():
            raise InvalidUploadError("A valid filename is required.")
        if (
            len(filename) > 255
            or "/" in filename
            or "\\" in filename
            or ":" in filename
            or INVALID_FILENAME_CHARACTERS.search(filename)
            or filename in {".", ".."}
        ):
            raise InvalidUploadError("The filename is invalid.")

        extension = Path(filename).suffix.lower()
        if extension not in CONTENT_TYPES:
            raise InvalidUploadError("Only PDF and DOCX files are supported.")
        return filename, extension

    def store(self, source: BinaryIO, filename: str | None, contract_id: int) -> StoredDocument:
        original_filename, extension = self.validate_filename(filename)
        staging_dir = self.root / ".staging"
        temporary_path: Path | None = None

        try:
            staging_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=staging_dir, delete=False) as temporary_file:
                temporary_path = Path(temporary_file.name)
                digest = hashlib.sha256()
                file_size = 0
                header = b""

                while True:
                    chunk = source.read(64 * 1024)
                    if not chunk:
                        break
                    if not header:
                        header = chunk[:8]
                    file_size += len(chunk)
                    digest.update(chunk)
                    temporary_file.write(chunk)

            if file_size == 0:
                raise InvalidUploadError("Empty files cannot be uploaded.")
            if extension == ".pdf":
                if not header.startswith(b"%PDF-"):
                    raise InvalidUploadError("The file contents are not a valid PDF.")
                self._validate_pdf(temporary_path)
            if extension == ".docx":
                self._validate_docx(temporary_path)

            storage_key = f"contracts/{contract_id}/{uuid.uuid4().hex}{extension}"
            destination = self._path_for_key(storage_key)
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(temporary_path, destination)
            temporary_path = None

            return StoredDocument(
                storage_key=storage_key,
                original_filename=original_filename,
                content_type=CONTENT_TYPES[extension],
                file_size=file_size,
                sha256=digest.hexdigest(),
            )
        except InvalidUploadError:
            raise
        except (OSError, zipfile.BadZipFile) as error:
            raise DocumentStorageError("The document could not be stored or validated.") from error
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    logger.exception("Could not remove a temporary document upload.")

    @staticmethod
    def _validate_pdf(path: Path) -> None:
        try:
            reader = PdfReader(path, strict=False)
            if reader.is_encrypted:
                raise InvalidUploadError(
                    "Password-protected PDF documents are not supported."
                )
            _ = len(reader.pages)
        except InvalidUploadError:
            raise
        except (PdfReadError, PdfStreamError, EOFError, OSError, ValueError) as error:
            raise InvalidUploadError("The file contents are not a valid PDF.") from error

    @staticmethod
    def _validate_docx(source: BinaryIO | str | Path) -> None:
        try:
            with zipfile.ZipFile(source) as archive:
                entries = set(archive.namelist())
                if "[Content_Types].xml" not in entries or "word/document.xml" not in entries:
                    raise InvalidUploadError("The file contents are not a valid DOCX document.")
                bad_entry = archive.testzip()
                if bad_entry is not None:
                    raise InvalidUploadError("The DOCX document contains a corrupt file.")
                content_types = ElementTree.fromstring(archive.read("[Content_Types].xml"))
                document = ElementTree.fromstring(archive.read("word/document.xml"))
                content_types_namespace = (
                    content_types.tag[1:].split("}", 1)[0]
                    if content_types.tag.startswith("{")
                    else ""
                )
                document_namespace = (
                    document.tag[1:].split("}", 1)[0]
                    if document.tag.startswith("{")
                    else ""
                )
                if (
                    content_types_namespace not in CONTENT_TYPES_NAMESPACES
                    or content_types.tag.rsplit("}", 1)[-1] != "Types"
                    or document_namespace not in WORDPROCESSING_NAMESPACES
                    or document.tag.rsplit("}", 1)[-1] != "document"
                    or not any(
                        child.tag == f"{{{document_namespace}}}body" for child in document
                    )
                ):
                    raise InvalidUploadError("The file contents are not a valid DOCX document.")
        except zipfile.BadZipFile as error:
            raise InvalidUploadError("The file contents are not a valid DOCX document.") from error
        except ElementTree.ParseError as error:
            raise InvalidUploadError("The DOCX document contains invalid XML.") from error

    def remove_new_file(self, storage_key: str) -> None:
        try:
            self._path_for_key(storage_key).unlink(missing_ok=True)
        except OSError:
            logger.exception("Could not remove a document written by a failed database transaction.")

    def existing_file(self, storage_key: str) -> Path | None:
        try:
            root = self.root.resolve()
            if root.exists() and not root.is_dir():
                raise DocumentStorageError("The document storage root is inaccessible.")
            path = self._path_for_key(storage_key).resolve(strict=True)
            if not path.is_relative_to(root):
                raise DocumentStorageError("The document storage key resolves outside the storage root.")
            if not path.is_file():
                return None
            return path
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as error:
            raise DocumentStorageError("The stored document could not be accessed.") from error

    def validate_existing_document(
        self, storage_key: str, original_filename: str, content_type: str
    ) -> Path:
        _, extension = self.validate_filename(original_filename)
        if content_type != CONTENT_TYPES[extension]:
            raise InvalidUploadError("The stored document format is not supported.")

        try:
            path = self.existing_file(storage_key)
            if path is None:
                raise StoredDocumentNotFoundError("The stored document is missing.")
            if path.stat().st_size == 0:
                raise InvalidUploadError("Empty files cannot be processed.")
            if extension == ".pdf":
                with path.open("rb") as source:
                    if not source.read(8).startswith(b"%PDF-"):
                        raise InvalidUploadError("The file contents are not a valid PDF.")
                self._validate_pdf(path)
            else:
                try:
                    self._validate_docx(path)
                except (RuntimeError, NotImplementedError) as error:
                    raise InvalidUploadError(
                        "The DOCX document could not be read."
                    ) from error
            return path
        except (InvalidUploadError, DocumentStorageError):
            raise
        except OSError as error:
            raise DocumentStorageError("The stored document could not be accessed.") from error

    def _path_for_key(self, storage_key: str) -> Path:
        key = PurePosixPath(storage_key)
        if key.is_absolute() or not key.parts or any(part in {"", ".", ".."} for part in key.parts):
            raise ValueError("Invalid internal document storage key.")
        return self.root.joinpath(*key.parts)
