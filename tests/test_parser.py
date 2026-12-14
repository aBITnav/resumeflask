"""Unit and API integration tests for ResumeFlask."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Sequence
from unittest.mock import patch

import pytest

import parser as resume_parser
from app.main import MAX_UPLOAD_BYTES, create_app


def _escape_pdf_string(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_minimal_pdf(lines: Sequence[str]) -> bytes:
    """Create a minimal valid single-page PDF containing the given text lines."""
    text_ops = ["BT", "/F1 11 Tf", "50 760 Td", "14 TL"]
    for idx, line in enumerate(lines):
        escaped = _escape_pdf_string(line)
        if idx == 0:
            text_ops.append(f"({escaped}) Tj")
        else:
            text_ops.append(f"T* ({escaped}) Tj")
    text_ops.append("ET")
    stream_bytes = "\n".join(text_ops).encode("latin-1")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n"
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\n"
            b"endobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        ),
    ]

    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(output))
        output.extend(obj)

    xref_offset = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))

    output.extend(
        (
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(output)


SAMPLE_LINKEDIN_TEXT = """\
Contact
+1 555-0100 (Mobile)
jane.doe@example.com
www.linkedin.com/in/jane-doe-
12345 (LinkedIn)

Top Skills
Python
Flask
Distributed Systems

Languages
English (Native)
Spanish (Working)

Certifications
AWS Certified Solutions Architect

Summary
Senior backend engineer focused on resilient Python APIs.
Passionate about clean architecture and observability.

Page 1 of 7

Experience

Acme Corp
Senior Software Engineer
January 2022 - Present (3 years)
San Francisco, California
Built high-throughput resume parsing services.

Globex Inc
Software Engineer
May 2019 - December 2021 (2 years 8 months)
New York, NY

Page 2 of 7

Education
Massachusetts Institute of Technology
B.S. Computer Science (2015 - 2019)

Stanford University
M.S. Computer Science (2019 - 2021)
"""


@pytest.fixture()
def client():
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# Parser unit tests
# ---------------------------------------------------------------------------


def test_clean_text_strips_general_page_numbers_and_ocr_artifacts():
    dirty = (
        "Contact\xa0\n"
        "• Python (LinkedIn)\n"
        "Page 1 of 1\n"
        "Page 3 of 12\n"
        "page 14 of 20\n"
        "● Flask\uf0da\x0c"
    )
    cleaned = resume_parser.clean_text(dirty)
    assert "Page 1 of 1" not in cleaned
    assert "Page 3 of 12" not in cleaned
    assert "page 14 of 20" not in cleaned
    assert "\xa0" not in cleaned
    assert "\uf0da" not in cleaned
    assert "\x0c" not in cleaned
    assert "(LinkedIn)" not in cleaned
    assert "Python" in cleaned
    assert "Flask" in cleaned


def test_parse_text_extracts_all_structured_sections():
    result = resume_parser.parse_text(SAMPLE_LINKEDIN_TEXT)

    assert result["contact"] == [
        "+1 555-0100",
        "jane.doe@example.com",
        "www.linkedin.com/in/jane-doe-12345",
    ]
    assert result["linkedin"] == "www.linkedin.com/in/jane-doe-12345"
    assert result["skills"] == ["Python", "Flask", "Distributed Systems"]
    assert result["languages"] == ["English (Native)", "Spanish (Working)"]
    assert result["certifications"] == ["AWS Certified Solutions Architect"]
    assert result["summary"] == (
        "Senior backend engineer focused on resilient Python APIs. "
        "Passionate about clean architecture and observability."
    )
    assert result["experience"] == [
        {
            "company": "Acme Corp",
            "position": "Senior Software Engineer",
            "period": "January 2022 - Present (3 years)",
            "place": "San Francisco, California",
        },
        {
            "company": "Globex Inc",
            "position": "Software Engineer",
            "period": "May 2019 - December 2021 (2 years 8 months)",
            "place": "New York, NY",
        },
    ]
    assert result["education"] == [
        {
            "school": "Massachusetts Institute of Technology",
            "degree": "B.S. Computer Science (2015 - 2019)",
        },
        {
            "school": "Stanford University",
            "degree": "M.S. Computer Science (2019 - 2021)",
        },
    ]
    assert "Page 1 of 7" not in result["raw_text"]
    assert "Page 2 of 7" not in result["raw_text"]
    assert "Acme Corp" in result["raw_text"]


def test_parse_text_gracefully_handles_missing_and_partial_sections():
    empty = resume_parser.parse_text("")
    assert empty == {
        "contact": [],
        "linkedin": None,
        "summary": "",
        "skills": [],
        "languages": [],
        "certifications": [],
        "experience": [],
        "education": [],
        "raw_text": "",
    }

    partial = resume_parser.parse_text(
        """\
Summary
Minimal resume with no contact or LinkedIn URL.

Experience
Startup LLC
Founder
2023 - Present

Education
State University
"""
    )
    assert partial["contact"] == []
    assert partial["linkedin"] is None
    assert partial["skills"] == []
    assert partial["summary"] == "Minimal resume with no contact or LinkedIn URL."
    assert partial["experience"] == [
        {
            "company": "Startup LLC",
            "position": "Founder",
            "period": "2023 - Present",
            "place": "",
        }
    ]
    assert partial["education"] == [{"school": "State University", "degree": ""}]


def test_parse_real_pdf_and_no_pii_printed(tmp_path: Path, capsys):
    pdf_bytes = _build_minimal_pdf(
        [
            "Contact",
            "secret.candidate@example.com",
            " ",
            "Top Skills",
            "Python",
            "Pytest",
            " ",
            "Summary",
            "Experienced engineer.",
            "Page 1 of 9",
        ]
    )

    # Test with bytes, BytesIO stream, and filesystem path.
    from_bytes = resume_parser.parse(pdf_bytes)
    from_stream = resume_parser.parse(io.BytesIO(pdf_bytes))

    pdf_file = tmp_path / "resume.pdf"
    pdf_file.write_bytes(pdf_bytes)
    from_path = resume_parser.parse(pdf_file)

    for parsed in (from_bytes, from_stream, from_path):
        assert "secret.candidate@example.com" in parsed["raw_text"]
        assert "Page 1 of 9" not in parsed["raw_text"]
        assert "Python" in parsed["skills"]
        assert parsed["summary"] == "Experienced engineer."

    captured = capsys.readouterr()
    assert "secret.candidate@example.com" not in captured.out
    assert "secret.candidate@example.com" not in captured.err


def test_extract_text_closes_converter_on_parse_error():
    closed = {"converter": False}
    original_close = resume_parser.TextConverter.close

    def tracking_close(self):
        closed["converter"] = True
        return original_close(self)

    with patch.object(resume_parser.TextConverter, "close", tracking_close):
        with pytest.raises(resume_parser.ResumeParseError):
            resume_parser.extract_text_from_pdf(b"%PDF-1.4\nnot-a-valid-body")

    assert closed["converter"] is True


# ---------------------------------------------------------------------------
# Flask API tests
# ---------------------------------------------------------------------------


def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok"}


def test_index_serves_drag_and_drop_upload_ui(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.content_type
    html = resp.get_data(as_text=True)
    assert 'name="resume"' in html
    assert "drop-zone" in html


def test_post_missing_resume_field_returns_400(client):
    resp = client.post("/", data={}, content_type="multipart/form-data")
    assert resp.status_code == 400
    body = resp.get_json()
    assert "resume" in body["error"].lower()


def test_post_empty_filename_returns_400(client):
    resp = client.post(
        "/",
        data={"resume": (io.BytesIO(b"%PDF-1.4"), "")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert "error" in resp.get_json()


def test_post_non_pdf_extension_returns_400(client):
    resp = client.post(
        "/",
        data={"resume": (io.BytesIO(b"%PDF-1.4"), "resume.txt")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert ".pdf" in resp.get_json()["error"].lower()


def test_post_invalid_pdf_header_returns_400(client):
    resp = client.post(
        "/",
        data={"resume": (io.BytesIO(b"plain text content"), "resume.pdf")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert "%pdf-" in resp.get_json()["error"].lower()


def test_post_corrupted_pdf_returns_422(client):
    resp = client.post(
        "/",
        data={"resume": (io.BytesIO(b"%PDF-1.4\ncorrupted-bytes"), "broken.pdf")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 422
    assert "error" in resp.get_json()


def test_post_exceeding_max_upload_size_returns_413(client):
    oversized = b"%PDF-1.4\n" + (b"0" * (MAX_UPLOAD_BYTES + 1024))
    resp = client.post(
        "/",
        data={"resume": (io.BytesIO(oversized), "huge.pdf")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 413
    assert "error" in resp.get_json()


@pytest.mark.parametrize("endpoint", ["/", "/parse"])
def test_post_valid_pdf_returns_structured_json(client, endpoint, capsys):
    pdf_bytes = _build_minimal_pdf(
        [
            "Contact",
            "api.user@example.com",
            " ",
            "Top Skills",
            "Flask",
            "Docker",
            " ",
            "Summary",
            "Cloud software engineer.",
            "Page 3 of 10",
        ]
    )
    resp = client.post(
        endpoint,
        data={"resume": (io.BytesIO(pdf_bytes), "linkedin_resume.pdf")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    payload = resp.get_json()
    for field in ("contact", "summary", "skills", "experience", "education", "raw_text"):
        assert field in payload
    assert "Flask" in payload["skills"]
    assert payload["summary"] == "Cloud software engineer."
    assert "Page 3 of 10" not in payload["raw_text"]

    captured = capsys.readouterr()
    assert "api.user@example.com" not in captured.out
