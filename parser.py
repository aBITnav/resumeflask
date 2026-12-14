"""LinkedIn PDF resume text extraction and structured field parser."""

from __future__ import annotations

import io
import os
import re
from typing import Any, BinaryIO, Dict, List, Optional, Sequence, Union

from pdfminer.converter import TextConverter
from pdfminer.layout import LAParams
from pdfminer.pdfdocument import PDFEncryptionError, PDFTextExtractionNotAllowed
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFSyntaxError
from pdfminer.pdftypes import PDFException

PAGE_NUMBER_RE = re.compile(r"Page\s+\d+\s+of\s+\d+", re.IGNORECASE)
LINKEDIN_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?linkedin\.com/in/[A-Za-z0-9_%\-]+",
    re.IGNORECASE,
)
PERIOD_RE = re.compile(
    r"(?:(?:19|20)\d{2}|present)\s*[-–—]\s*(?:(?:19|20)\d{2}|present)"
    r"|(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?)\s+(?:19|20)\d{2}\s*[-–—]",
    re.IGNORECASE,
)

COMMON_OCR_ARTIFACTS = (
    "\xa0",
    "\uf0da",
    "\x0c",
    "\u00b7",
    "• ",
    "* ",
    " (LinkedIn)",
    "(LinkedIn)",
    "\uf0a7",
    " (Mobile)",
    "(Mobile)",
    "-       ",
    "●",
)

# Normalized (lowercase) LinkedIn PDF section headings -> canonical section key.
SECTION_HEADERS: Dict[str, str] = {
    "contact": "contact",
    "top skills": "skills",
    "skills": "skills",
    "languages": "languages",
    "certifications": "certifications",
    "licenses & certifications": "certifications",
    "summary": "summary",
    "experience": "experience",
    "education": "education",
    "honors-awards": "other",
    "honors & awards": "other",
    "publications": "other",
    "patents": "other",
    "projects": "other",
    "volunteering": "other",
}


class ResumeParseError(ValueError):
    """Raised when a resume PDF cannot be read or parsed."""


def clean_text(text: str) -> str:
    """Normalize OCR artifacts, page markers, and whitespace in extracted PDF text."""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    for artifact in COMMON_OCR_ARTIFACTS:
        cleaned = cleaned.replace(artifact, "")
    cleaned = PAGE_NUMBER_RE.sub("", cleaned)

    lines = [line.strip() for line in cleaned.split("\n")]
    normalized = "\n".join(lines)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


def extract_text_from_pdf(
    resume: Union[BinaryIO, bytes, bytearray, str, os.PathLike[str]],
) -> str:
    """Extract raw text from a PDF file path, bytes, or binary file-like object.

    Always closes internal PDFMiner converter/buffer resources and any file
    stream opened by this function.
    """
    stream: Optional[BinaryIO] = None
    owns_stream = False

    try:
        if isinstance(resume, (str, os.PathLike)):
            stream = open(resume, "rb")
            owns_stream = True
        elif isinstance(resume, (bytes, bytearray)):
            stream = io.BytesIO(resume)
            owns_stream = True
        elif hasattr(resume, "stream"):
            # Werkzeug / Flask FileStorage object
            stream = resume.stream
        elif hasattr(resume, "read"):
            stream = resume
        else:
            raise ResumeParseError("Unsupported resume input type.")

        if hasattr(stream, "seek"):
            try:
                stream.seek(0)
            except (OSError, io.UnsupportedOperation):
                pass

        laparams = LAParams()
        rsrcmgr = PDFResourceManager(caching=True)

        with io.StringIO() as retstr:
            device = TextConverter(
                rsrcmgr,
                retstr,
                laparams=laparams,
                imagewriter=None,
            )
            try:
                interpreter = PDFPageInterpreter(rsrcmgr, device)
                pages = list(
                    PDFPage.get_pages(
                        stream,
                        caching=True,
                        check_extractable=True,
                    )
                )
                if not pages:
                    raise ResumeParseError("PDF contains no readable pages.")
                for page in pages:
                    interpreter.process_page(page)
                return retstr.getvalue()
            finally:
                device.close()
    except ResumeParseError:
        raise
    except (
        PDFSyntaxError,
        PDFEncryptionError,
        PDFTextExtractionNotAllowed,
        PDFException,
    ) as exc:
        raise ResumeParseError(f"Failed to parse PDF document: {exc}") from exc
    except Exception as exc:
        raise ResumeParseError(f"Unexpected error while reading PDF: {exc}") from exc
    finally:
        if owns_stream and stream is not None:
            stream.close()


def _match_section_header(line: str) -> Optional[str]:
    return SECTION_HEADERS.get(line.strip().lower())


def _split_into_sections(lines: Sequence[str]) -> Dict[str, List[str]]:
    """Group resume lines under recognized LinkedIn section headers."""
    sections: Dict[str, List[str]] = {}
    current_section: Optional[str] = None

    for line in lines:
        header_key = _match_section_header(line)
        if header_key is not None:
            current_section = header_key
            sections.setdefault(current_section, [])
            continue

        if current_section is not None:
            sections[current_section].append(line)

    return sections


def _trim_blank_edges(lines: Sequence[str]) -> List[str]:
    start = 0
    end = len(lines)
    while start < end and not lines[start]:
        start += 1
    while end > start and not lines[end - 1]:
        end -= 1
    return list(lines[start:end])


def _extract_sidebar_items(lines: Sequence[str]) -> List[str]:
    """Extract non-empty items from the first block of a sidebar section."""
    trimmed = _trim_blank_edges(lines)
    items: List[str] = []
    for line in trimmed:
        if not line:
            break
        items.append(line)
    return items


def _extract_linkedin(lines: Sequence[str]) -> Optional[str]:
    """Find a LinkedIn profile URL, handling line-wrapped slugs."""
    for idx, line in enumerate(lines):
        if "linkedin.com" not in line.lower():
            continue

        candidate = line.strip()
        if idx + 1 < len(lines):
            next_line = lines[idx + 1].strip()
            if (
                next_line
                and " " not in next_line
                and "@" not in next_line
                and _match_section_header(next_line) is None
                and not next_line.lower().startswith(("http://", "https://", "www."))
            ):
                candidate = f"{candidate}{next_line}"

        match = LINKEDIN_URL_RE.search(candidate)
        if match:
            return match.group(0)
        return candidate
    return None


def _extract_contact(lines: Sequence[str]) -> List[str]:
    """Extract contact entries, merging wrapped LinkedIn profile URLs."""
    raw_items = _extract_sidebar_items(lines)
    merged: List[str] = []
    idx = 0
    while idx < len(raw_items):
        item = raw_items[idx]
        if (
            "linkedin.com" in item.lower()
            and idx + 1 < len(raw_items)
            and " " not in raw_items[idx + 1]
            and "@" not in raw_items[idx + 1]
            and not raw_items[idx + 1].lower().startswith(("http://", "https://", "www."))
        ):
            merged.append(f"{item}{raw_items[idx + 1]}")
            idx += 2
        else:
            merged.append(item)
            idx += 1
    return merged


def _extract_summary(lines: Sequence[str]) -> str:
    """Extract summary text, preserving paragraph breaks."""
    trimmed = _trim_blank_edges(lines)
    if not trimmed:
        return ""

    paragraphs: List[str] = []
    current: List[str] = []
    for line in trimmed:
        if not line:
            if current:
                paragraphs.append(" ".join(current))
                current = []
        else:
            current.append(line)
    if current:
        paragraphs.append(" ".join(current))
    return "\n\n".join(paragraphs)


def _looks_like_period(line: str) -> bool:
    if not line:
        return False
    if PERIOD_RE.search(line):
        return True
    # Fallback for generic dash-separated date ranges containing a 4-digit year.
    return bool(re.search(r"(?:19|20)\d{2}", line) and ("-" in line or "–" in line or "—" in line))


def _extract_experience(lines: Sequence[str]) -> List[Dict[str, str]]:
    """Extract structured experience entries (company, position, period, place)."""
    trimmed = _trim_blank_edges(lines)
    entries: List[Dict[str, str]] = []
    idx = 0
    total = len(trimmed)

    while idx < total:
        if not trimmed[idx]:
            idx += 1
            continue

        prev_is_boundary = idx == 0 or trimmed[idx - 1] == ""
        if (
            prev_is_boundary
            and idx + 2 < total
            and trimmed[idx + 1] != ""
            and _looks_like_period(trimmed[idx + 2])
        ):
            company = trimmed[idx]
            position = trimmed[idx + 1]
            period = trimmed[idx + 2]
            place = ""
            advance = 3

            if idx + 3 < total and trimmed[idx + 3] != "":
                # Only treat the next line as location if it is not the start of a new entry.
                next_starts_entry = (
                    idx + 5 < total
                    and trimmed[idx + 4] != ""
                    and _looks_like_period(trimmed[idx + 5])
                )
                if not next_starts_entry:
                    place = trimmed[idx + 3]
                    advance = 4

            entries.append(
                {
                    "company": company,
                    "position": position,
                    "period": period,
                    "place": place,
                }
            )
            idx += advance
            # Skip any role description lines until the next blank separator.
            while idx < total and trimmed[idx] != "":
                idx += 1
        else:
            idx += 1

    return entries


def _extract_education(lines: Sequence[str]) -> List[Dict[str, str]]:
    """Extract structured education entries (school, degree)."""
    trimmed = _trim_blank_edges(lines)
    if not trimmed:
        return []

    blocks: List[List[str]] = []
    current: List[str] = []
    for line in trimmed:
        if not line:
            if current:
                blocks.append(current)
                current = []
        else:
            current.append(line)
    if current:
        blocks.append(current)

    entries: List[Dict[str, str]] = []
    for block in blocks:
        school = block[0]
        degree = " ".join(block[1:]) if len(block) > 1 else ""
        entries.append({"school": school, "degree": degree})
    return entries


def parse_text(raw_text: str) -> Dict[str, Any]:
    """Parse cleaned or raw LinkedIn resume text into structured JSON-ready data."""
    cleaned = clean_text(raw_text)
    lines = cleaned.split("\n") if cleaned else []
    sections = _split_into_sections(lines)

    contact = _extract_contact(sections.get("contact", []))
    skills = _extract_sidebar_items(sections.get("skills", []))
    languages = _extract_sidebar_items(sections.get("languages", []))
    certifications = _extract_sidebar_items(sections.get("certifications", []))
    summary = _extract_summary(sections.get("summary", []))
    experience = _extract_experience(sections.get("experience", []))
    education = _extract_education(sections.get("education", []))
    linkedin = _extract_linkedin(lines)

    return {
        "contact": contact,
        "linkedin": linkedin,
        "summary": summary,
        "skills": skills,
        "languages": languages,
        "certifications": certifications,
        "experience": experience,
        "education": education,
        "raw_text": cleaned,
    }


def parse(
    resume: Union[BinaryIO, bytes, bytearray, str, os.PathLike[str]],
) -> Dict[str, Any]:
    """Extract text from a LinkedIn PDF resume and return structured fields."""
    raw_text = extract_text_from_pdf(resume)
    return parse_text(raw_text)
