import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile, is_zipfile

from flask import current_app
from docx import Document
from docx.opc.exceptions import PackageNotFoundError
import pymupdf
import pytesseract
from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import FileNotDecryptedError, PdfReadError
from striprtf.striprtf import rtf_to_text
from werkzeug.utils import secure_filename


IMAGE_EXTENSIONS = {
    ".bmp", ".gif", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp",
}
SUPPORTED_EXTENSIONS = {
    ".doc", ".docx", ".odt", ".pdf", ".rtf", ".txt",
} | IMAGE_EXTENSIONS

TEXT_NS = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
ODT_MIMETYPE = "application/vnd.oasis.opendocument.text"


class ResumeInputError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _validate_archive_size(archive):
    entries = archive.infolist()
    if len(entries) > current_app.config["MAX_ARCHIVE_ITEMS"]:
        raise ResumeInputError("The document archive contains too many files.", 413)
    if sum(entry.file_size for entry in entries) > current_app.config["MAX_ARCHIVE_BYTES"]:
        raise ResumeInputError("The document expands beyond the supported size.", 413)


def _normalize_text(text):
    text = re.sub(r"[^\S\r\n]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise ResumeInputError("The document contains no extractable text.")
    if len(text) > current_app.config["MAX_RESUME_TEXT"]:
        raise ResumeInputError("The extracted resume text is too long to analyze.", 413)
    return text


def _decode_text(content):
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = content.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" in text:
            continue
        control_chars = sum(
            ord(character) < 32 and character not in "\t\n\r\f"
            for character in text
        )
        if control_chars > max(2, len(text) // 100):
            continue
        return text
    raise ResumeInputError("The text document uses an unsupported encoding.")


def _ocr_image(image):
    try:
        configured_tesseract = current_app.config.get("TESSERACT_CMD", "").strip()
        if configured_tesseract:
            pytesseract.pytesseract.tesseract_cmd = configured_tesseract
        return pytesseract.image_to_string(image, lang="eng", timeout=30)
    except pytesseract.TesseractNotFoundError as error:
        raise ResumeInputError(
            "Local OCR is unavailable. Install Tesseract OCR and add it to PATH.",
            503,
        ) from error
    except pytesseract.TesseractError as error:
        raise ResumeInputError("Local OCR could not read this image.", 422) from error
    except RuntimeError as error:
        raise ResumeInputError("Local OCR timed out while reading this image.", 422) from error


def _extract_pdf(content):
    if not content.startswith(b"%PDF-"):
        raise ResumeInputError("The file is not a valid PDF.")
    try:
        reader = PdfReader(BytesIO(content), strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            raise ResumeInputError("Password-protected PDFs are not supported.")
        if len(reader.pages) > current_app.config["MAX_PDF_PAGES"]:
            raise ResumeInputError("PDFs must contain 100 pages or fewer.", 413)
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
    except (PdfReadError, FileNotDecryptedError, ValueError) as error:
        if isinstance(error, ResumeInputError):
            raise
        raise ResumeInputError("The PDF could not be read.") from error

    pages_needing_ocr = [index for index, text in enumerate(pages) if not text]
    if pages_needing_ocr:
        if len(pages_needing_ocr) > current_app.config["MAX_OCR_PAGES"]:
            raise ResumeInputError("The PDF has too many pages requiring OCR.", 413)
        try:
            with pymupdf.open(stream=content, filetype="pdf") as document:
                for index in pages_needing_ocr:
                    if index >= len(document):
                        raise ResumeInputError("The PDF page data is inconsistent.")
                    page = document.load_page(index)
                    if not page.get_images(full=True) and not page.get_drawings():
                        continue
                    pixel_count = page.rect.width * page.rect.height * 4
                    if pixel_count > current_app.config["MAX_IMAGE_PIXELS"]:
                        raise ResumeInputError(
                            "A scanned PDF page is too large for local OCR.", 413
                        )
                    pixmap = page.get_pixmap(
                        matrix=pymupdf.Matrix(2, 2),
                        alpha=False,
                    )
                    image = Image.frombytes(
                        "RGB",
                        (pixmap.width, pixmap.height),
                        pixmap.samples,
                    )
                    pages[index] = _ocr_image(image).strip()
        except ResumeInputError:
            raise
        except (RuntimeError, ValueError) as error:
            raise ResumeInputError(
                "The scanned PDF could not be rendered for local OCR."
            ) from error
    return "\n".join(pages)


def _extract_docx(content):
    if not is_zipfile(BytesIO(content)):
        raise ResumeInputError("The file is not a valid DOCX document.")
    try:
        with ZipFile(BytesIO(content)) as archive:
            _validate_archive_size(archive)
            if "word/document.xml" not in archive.namelist():
                raise ResumeInputError("The DOCX document has no readable body.")
        document = Document(BytesIO(content))
        paragraphs = [paragraph.text for paragraph in document.paragraphs]
        paragraphs.extend(
            " ".join(cell.text for cell in row.cells)
            for table in document.tables
            for row in table.rows
        )
        return "\n".join(paragraphs)
    except ResumeInputError:
        raise
    except (BadZipFile, PackageNotFoundError, KeyError, ValueError) as error:
        raise ResumeInputError("The DOCX document could not be read.") from error


def _odt_element_text(element):
    parts = [element.text or ""]
    for child in element:
        if child.tag == f"{{{TEXT_NS}}}s":
            try:
                count = int(child.attrib.get(f"{{{TEXT_NS}}}c", "1"))
            except ValueError as error:
                raise ResumeInputError("The ODT document has invalid spacing data.") from error
            parts.append(" " * min(count, 100))
        elif child.tag == f"{{{TEXT_NS}}}tab":
            parts.append("\t")
        elif child.tag == f"{{{TEXT_NS}}}line-break":
            parts.append("\n")
        else:
            parts.append(_odt_element_text(child))
        parts.append(child.tail or "")
    return "".join(parts)


def _extract_odt(content):
    try:
        with ZipFile(BytesIO(content)) as archive:
            _validate_archive_size(archive)
            if archive.read("mimetype").decode("ascii") != ODT_MIMETYPE:
                raise ResumeInputError("The file is not a valid ODT document.")
            xml_content = archive.read("content.xml")
        root = ET.fromstring(xml_content)
    except ResumeInputError:
        raise
    except (BadZipFile, KeyError, UnicodeDecodeError, ET.ParseError) as error:
        raise ResumeInputError("The ODT document could not be read.") from error

    paragraph_tags = {f"{{{TEXT_NS}}}p", f"{{{TEXT_NS}}}h"}
    paragraphs = [
        _odt_element_text(element)
        for element in root.iter()
        if element.tag in paragraph_tags
    ]
    return "\n".join(paragraphs)


def _extract_rtf(content):
    raw_text = content.decode("cp1252", errors="replace")
    if not raw_text.lstrip().lower().startswith(r"{\rtf"):
        raise ResumeInputError("The file is not a valid RTF document.")
    try:
        return rtf_to_text(raw_text)
    except (IndexError, ValueError) as error:
        raise ResumeInputError("The RTF document could not be read.") from error


def _find_libreoffice():
    configured = current_app.config.get("LIBREOFFICE_PATH", "").strip()
    if configured:
        configured_path = Path(configured)
        if configured_path.is_file():
            return str(configured_path)
        executable = shutil.which(configured)
        if executable:
            return executable

    for name in ("soffice", "libreoffice"):
        executable = shutil.which(name)
        if executable:
            return executable

    for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
        program_files = os.environ.get(variable)
        if program_files:
            candidate = (
                Path(program_files)
                / "LibreOffice"
                / "program"
                / "soffice.exe"
            )
            if candidate.is_file():
                return str(candidate)
    return None


def _extract_doc(content):
    converter = _find_libreoffice()
    if converter is None:
        raise ResumeInputError(
            "Legacy DOC files require the free LibreOffice converter. "
            "Install LibreOffice or save the resume as DOCX.",
            503,
        )

    try:
        with tempfile.TemporaryDirectory(prefix="resume-doc-") as temporary_dir:
            temporary_path = Path(temporary_dir)
            source_path = temporary_path / "resume.doc"
            output_path = temporary_path / "resume.txt"
            source_path.write_bytes(content)
            command = [
                converter,
                f"-env:UserInstallation={(temporary_path / 'profile').as_uri()}",
                "--headless",
                "--convert-to",
                "txt:Text",
                "--outdir",
                str(temporary_path),
                str(source_path),
            ]
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            if completed.returncode != 0 or not output_path.is_file():
                current_app.logger.warning(
                    "LibreOffice could not convert a DOC resume: %s",
                    completed.stderr[:500],
                )
                raise ResumeInputError("The DOC document could not be converted.")
            if output_path.stat().st_size > current_app.config["MAX_RESUME_TEXT"] * 4:
                raise ResumeInputError(
                    "The extracted resume text is too long to analyze.", 413
                )
            return _decode_text(output_path.read_bytes())
    except ResumeInputError:
        raise
    except subprocess.TimeoutExpired as error:
        raise ResumeInputError("DOC conversion timed out.", 422) from error
    except OSError as error:
        current_app.logger.exception("Unable to run the LibreOffice DOC converter.")
        raise ResumeInputError("The DOC converter could not be started.", 503) from error


def _extract_image(content):
    try:
        with Image.open(BytesIO(content)) as image:
            if image.format not in {
                "BMP", "GIF", "JPEG", "PNG", "TIFF", "WEBP",
            }:
                raise ResumeInputError("This image format is not supported.")
            if image.width * image.height > current_app.config["MAX_IMAGE_PIXELS"]:
                raise ResumeInputError("Resume images are too large for local OCR.", 413)
            frame_count = getattr(image, "n_frames", 1)
            if frame_count > current_app.config["MAX_IMAGE_FRAMES"]:
                raise ResumeInputError("The image has too many frames for OCR.", 413)
            text_parts = []
            for frame_index in range(frame_count):
                image.seek(frame_index)
                frame = ImageOps.exif_transpose(image.copy()).convert("RGB")
                text_parts.append(_ocr_image(frame))
            return "\n".join(text_parts)
    except ResumeInputError:
        raise
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError, ValueError) as error:
        raise ResumeInputError("The image file could not be read.") from error


def extract_resume_text(filename, content):
    extension = Path(secure_filename(filename)).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise ResumeInputError(
            "Supported formats are PDF, DOCX, DOC, ODT, RTF, TXT, and common images.",
            415,
        )
    if not content:
        raise ResumeInputError("The uploaded file is empty.")

    if extension == ".pdf":
        text = _extract_pdf(content)
    elif extension == ".docx":
        text = _extract_docx(content)
    elif extension == ".doc":
        text = _extract_doc(content)
    elif extension == ".odt":
        text = _extract_odt(content)
    elif extension == ".rtf":
        text = _extract_rtf(content)
    elif extension == ".txt":
        text = _decode_text(content)
    else:
        text = _extract_image(content)
    return _normalize_text(text)
