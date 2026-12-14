# ResumeFlask

A lightweight, hardened Flask API and web UI for parsing LinkedIn PDF resumes into structured JSON using `pdfminer.six`.

## Features

- **Structured LinkedIn PDF Parsing**: Extracts `contact`, `linkedin`, `summary`, `skills`, `languages`, `certifications`, `experience`, `education`, and cleaned `raw_text` without crashing when sections are missing.
- **Generalized Text Normalization**: Strips arbitrary page markers (`Page X of Y`) and common PDF/OCR artifacts cleanly.
- **Hardened Upload Handling**:
  - Enforces a strict **5 MB** upload limit (`MAX_CONTENT_LENGTH = 5 * 1024 * 1024`) with JSON `413` responses.
  - Validates the multipart `resume` field, `.pdf` file extension, and `%PDF-` magic header (`400` JSON errors).
  - Returns `422` JSON errors for corrupted or unreadable PDFs.
  - Properly closes `TextConverter`, `StringIO`, and uploaded file streams via `try`/`finally` and context managers.
  - Never prints or logs candidate PII to stdout/stderr.
- **Built-in Web UI & Healthcheck**: Drag-and-drop PDF upload interface at `GET /` and a healthcheck endpoint at `GET /health`.
- **Container & Test Ready**: Ships with a non-root `Dockerfile`, `Procfile` for Gunicorn, and a `pytest` unit/API test suite.

## Quickstart

### Local Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Run locally with Flask
python run.py

# Or run with Gunicorn (production)
gunicorn --bind 0.0.0.0:8000 run:app
```

Open `http://127.0.0.1:5000` (or port `8000` with Gunicorn) in your browser to use the drag-and-drop upload UI.

### Docker

```bash
docker build -t resumeflask .
docker run --rm -p 8000:8000 resumeflask
```

## API Reference

### `GET /`

Serves the interactive drag-and-drop HTML upload UI that submits PDFs to the JSON parse endpoint.

### `GET /health`

Healthcheck endpoint for load balancers and container orchestrators.

```bash
curl -s http://127.0.0.1:5000/health
```

Response (`200 OK`):

```json
{
  "status": "ok"
}
```

### `POST /` (alias: `POST /parse`)

Parses an uploaded LinkedIn PDF resume (`multipart/form-data` field `resume`).

```bash
curl -s -X POST http://127.0.0.1:5000/ \
  -F "resume=@/path/to/linkedin_resume.pdf"
```

#### Example `200 OK` Response

```json
{
  "contact": [
    "+1 555-0100",
    "jane.doe@example.com",
    "www.linkedin.com/in/jane-doe-12345"
  ],
  "linkedin": "www.linkedin.com/in/jane-doe-12345",
  "summary": "Senior backend engineer focused on resilient Python APIs.",
  "skills": [
    "Python",
    "Flask",
    "Distributed Systems"
  ],
  "languages": [
    "English (Native)"
  ],
  "certifications": [
    "AWS Certified Solutions Architect"
  ],
  "experience": [
    {
      "company": "Acme Corp",
      "position": "Senior Software Engineer",
      "period": "January 2022 - Present (3 years)",
      "place": "San Francisco, California"
    }
  ],
  "education": [
    {
      "school": "Massachusetts Institute of Technology",
      "degree": "B.S. Computer Science (2015 - 2019)"
    }
  ],
  "raw_text": "Contact\n+1 555-0100\n..."
}
```

#### Response Schema

| Field | Type | Description |
| --- | --- | --- |
| `contact` | `string[]` | Contact entries extracted from the `Contact` section (merged wrapped URLs). |
| `linkedin` | `string \| null` | Extracted LinkedIn profile URL, or `null` if not present. |
| `summary` | `string` | Normalized summary text (`""` if absent). |
| `skills` | `string[]` | Skills extracted from `Top Skills` / `Skills`. |
| `languages` | `string[]` | Languages extracted from `Languages`. |
| `certifications` | `string[]` | Certifications extracted from `Certifications`. |
| `experience` | `object[]` | Work history items containing `company`, `position`, `period`, and `place`. |
| `education` | `object[]` | Education items containing `school` and `degree`. |
| `raw_text` | `string` | Full cleaned PDF text with OCR artifacts and `Page X of Y` markers removed. |

#### Error Responses

| Status | Condition | Example Payload |
| --- | --- | --- |
| `400` | Missing `resume` field, empty filename, non-`.pdf` extension, or invalid `%PDF-` header | `{"error": "Missing 'resume' file field in multipart form data."}` |
| `413` | File exceeds 5 MB upload limit | `{"error": "Uploaded file exceeds maximum allowed size of 5 MB."}` |
| `422` | File has `%PDF-` header but is corrupted, encrypted, or unreadable | `{"error": "Failed to parse PDF document: ..."}` |

## Running Tests

```bash
pytest -v
```

## License

This project is licensed under the MIT License — see [LICENSE](LICENSE) for details.
