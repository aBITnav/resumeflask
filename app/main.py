"""Flask API and web UI for parsing LinkedIn PDF resumes."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Tuple

from flask import Flask, Response, jsonify, request, send_from_directory

from parser import ResumeParseError, parse

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
PDF_MAGIC_HEADER = b"%PDF-"
REPO_ROOT = Path(__file__).resolve().parent.parent

INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ResumeFlask — LinkedIn PDF Resume Parser</title>
  <style>
    :root {
      --bg: #0f172a;
      --surface: #1e293b;
      --border: #334155;
      --accent: #38bdf8;
      --accent-hover: #0ea5e9;
      --text: #f8fafc;
      --muted: #94a3b8;
      --error-bg: rgba(239, 68, 68, 0.15);
      --error-text: #fca5a5;
      --success-bg: rgba(34, 197, 94, 0.15);
      --success-text: #86efac;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      display: flex;
      justify-content: center;
      padding: 2.5rem 1rem;
    }
    .container {
      width: 100%;
      max-width: 780px;
    }
    h1 {
      margin: 0 0 0.5rem;
      font-size: 1.85rem;
      letter-spacing: -0.02em;
    }
    .subtitle {
      margin: 0 0 1.75rem;
      color: var(--muted);
      line-height: 1.5;
    }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 1.5rem;
    }
    .drop-zone {
      border: 2px dashed var(--border);
      border-radius: 10px;
      padding: 2.5rem 1.5rem;
      text-align: center;
      cursor: pointer;
      transition: border-color 0.2s, background 0.2s;
    }
    .drop-zone.dragover {
      border-color: var(--accent);
      background: rgba(56, 189, 248, 0.08);
    }
    .drop-zone input[type="file"] {
      display: none;
    }
    .drop-title {
      font-size: 1.05rem;
      font-weight: 600;
      margin-bottom: 0.4rem;
    }
    .drop-hint {
      font-size: 0.875rem;
      color: var(--muted);
    }
    .file-pill {
      margin-top: 1rem;
      display: inline-block;
      background: rgba(56, 189, 248, 0.12);
      color: var(--accent);
      padding: 0.35rem 0.75rem;
      border-radius: 999px;
      font-size: 0.875rem;
    }
    .actions {
      margin-top: 1.25rem;
      display: flex;
      gap: 0.75rem;
      align-items: center;
    }
    button {
      background: var(--accent);
      color: #082f49;
      border: none;
      border-radius: 8px;
      padding: 0.65rem 1.25rem;
      font-size: 0.95rem;
      font-weight: 600;
      cursor: pointer;
      transition: background 0.15s;
    }
    button:hover:not(:disabled) { background: var(--accent-hover); }
    button:disabled { opacity: 0.5; cursor: not-allowed; }
    button.secondary {
      background: transparent;
      color: var(--text);
      border: 1px solid var(--border);
    }
    button.secondary:hover:not(:disabled) { background: rgba(148, 163, 184, 0.1); }
    .status {
      margin-top: 1rem;
      padding: 0.75rem 1rem;
      border-radius: 8px;
      font-size: 0.9rem;
      display: none;
    }
    .status.error { display: block; background: var(--error-bg); color: var(--error-text); }
    .status.success { display: block; background: var(--success-bg); color: var(--success-text); }
    .result-wrapper {
      margin-top: 1.5rem;
      display: none;
    }
    .result-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 0.5rem;
    }
    pre {
      margin: 0;
      padding: 1rem;
      background: #020617;
      border: 1px solid var(--border);
      border-radius: 8px;
      overflow-x: auto;
      max-height: 460px;
      font-size: 0.85rem;
      line-height: 1.5;
      color: #e2e8f0;
    }
  </style>
</head>
<body>
  <main class="container">
    <h1>ResumeFlask</h1>
    <p class="subtitle">
      Upload a LinkedIn PDF resume (max 5 MB) to extract structured contact, summary,
      skills, experience, and education JSON.
    </p>
    <section class="card">
      <form id="upload-form">
        <div id="drop-zone" class="drop-zone" role="button" tabindex="0" aria-label="Upload PDF resume">
          <input id="file-input" type="file" name="resume" accept=".pdf,application/pdf" />
          <div class="drop-title">Drag &amp; drop your LinkedIn PDF here, or click to browse</div>
          <div class="drop-hint">PDF files only &middot; Maximum size 5 MB</div>
          <div id="file-name" class="file-pill" style="display:none;"></div>
        </div>
        <div class="actions">
          <button id="submit-btn" type="submit" disabled>Parse Resume</button>
          <button id="clear-btn" type="button" class="secondary">Clear</button>
        </div>
      </form>
      <div id="status" class="status" role="alert"></div>
      <div id="result-wrapper" class="result-wrapper">
        <div class="result-header">
          <strong>Parsed JSON</strong>
          <button id="copy-btn" type="button" class="secondary">Copy JSON</button>
        </div>
        <pre id="result-json"></pre>
      </div>
    </section>
  </main>
  <script>
    const dropZone = document.getElementById("drop-zone");
    const fileInput = document.getElementById("file-input");
    const fileNameEl = document.getElementById("file-name");
    const submitBtn = document.getElementById("submit-btn");
    const clearBtn = document.getElementById("clear-btn");
    const copyBtn = document.getElementById("copy-btn");
    const form = document.getElementById("upload-form");
    const statusEl = document.getElementById("status");
    const resultWrapper = document.getElementById("result-wrapper");
    const resultJson = document.getElementById("result-json");

    let selectedFile = null;

    function setStatus(type, message) {
      statusEl.className = "status " + type;
      statusEl.textContent = message;
    }

    function clearStatus() {
      statusEl.className = "status";
      statusEl.textContent = "";
    }

    function selectFile(file) {
      clearStatus();
      if (!file) return;
      if (!file.name.toLowerCase().endsWith(".pdf")) {
        setStatus("error", "Please select a .pdf file.");
        return;
      }
      if (file.size > 5 * 1024 * 1024) {
        setStatus("error", "File exceeds the 5 MB upload limit.");
        return;
      }
      selectedFile = file;
      fileNameEl.textContent = file.name + " (" + (file.size / 1024).toFixed(1) + " KB)";
      fileNameEl.style.display = "inline-block";
      submitBtn.disabled = false;
    }

    dropZone.addEventListener("click", () => fileInput.click());
    dropZone.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        fileInput.click();
      }
    });
    fileInput.addEventListener("change", () => selectFile(fileInput.files[0]));

    dropZone.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropZone.classList.add("dragover");
    });
    dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
    dropZone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropZone.classList.remove("dragover");
      if (e.dataTransfer.files.length > 0) {
        selectFile(e.dataTransfer.files[0]);
      }
    });

    clearBtn.addEventListener("click", () => {
      selectedFile = null;
      fileInput.value = "";
      fileNameEl.style.display = "none";
      submitBtn.disabled = true;
      resultWrapper.style.display = "none";
      resultJson.textContent = "";
      clearStatus();
    });

    copyBtn.addEventListener("click", async () => {
      if (!resultJson.textContent) return;
      await navigator.clipboard.writeText(resultJson.textContent);
      copyBtn.textContent = "Copied!";
      setTimeout(() => { copyBtn.textContent = "Copy JSON"; }, 1500);
    });

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!selectedFile) return;

      submitBtn.disabled = true;
      submitBtn.textContent = "Parsing...";
      clearStatus();
      resultWrapper.style.display = "none";

      const body = new FormData();
      body.append("resume", selectedFile);

      try {
        const response = await fetch("/", { method: "POST", body });
        const payload = await response.json();
        if (!response.ok) {
          setStatus("error", payload.error || "Failed to parse resume.");
        } else {
          setStatus("success", "Resume parsed successfully.");
          resultJson.textContent = JSON.stringify(payload, null, 2);
          resultWrapper.style.display = "block";
        }
      } catch (err) {
        setStatus("error", "Network error while uploading resume.");
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Parse Resume";
      }
    });
  </script>
</body>
</html>
"""


def _validate_pdf_upload() -> Tuple[Any, Any]:
    """Validate incoming multipart resume upload.

    Returns ``(file_storage, None)`` on success or ``(None, error_response)`` on failure.
    """
    if "resume" not in request.files:
        return None, (
            jsonify({"error": "Missing 'resume' file field in multipart form data."}),
            400,
        )

    resume = request.files["resume"]
    filename = (resume.filename or "").strip()
    if not filename:
        resume.close()
        return None, (jsonify({"error": "No resume file selected."}), 400)

    _, ext = os.path.splitext(filename)
    if ext.lower() != ".pdf":
        resume.close()
        return None, (
            jsonify({"error": "Invalid file extension. Only .pdf files are accepted."}),
            400,
        )

    header = resume.stream.read(len(PDF_MAGIC_HEADER))
    resume.stream.seek(0)
    if header != PDF_MAGIC_HEADER:
        resume.close()
        return None, (
            jsonify({"error": "Invalid PDF file. Expected %PDF- file header."}),
            400,
        )

    return resume, None


def create_app() -> Flask:
    """Create and configure the Flask application."""
    flask_app = Flask(__name__)
    flask_app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES

    @flask_app.errorhandler(413)
    def handle_file_too_large(_error: Any) -> Tuple[Response, int]:
        return (
            jsonify(
                {
                    "error": (
                        f"Uploaded file exceeds maximum allowed size of "
                        f"{MAX_UPLOAD_BYTES // (1024 * 1024)} MB."
                    )
                }
            ),
            413,
        )

    @flask_app.errorhandler(405)
    def handle_method_not_allowed(_error: Any) -> Tuple[Response, int]:
        return jsonify({"error": "Method not allowed."}), 405

    @flask_app.route("/health", methods=["GET"])
    def health() -> Tuple[Response, int]:
        return jsonify({"status": "ok"}), 200

    @flask_app.route("/favicon.ico", methods=["GET"])
    def favicon() -> Any:
        if (REPO_ROOT / "favicon.ico").is_file():
            return send_from_directory(
                str(REPO_ROOT),
                "favicon.ico",
                mimetype="image/vnd.microsoft.icon",
            )
        return ("", 204)

    def _handle_parse() -> Any:
        resume, error_response = _validate_pdf_upload()
        if error_response is not None:
            return error_response

        try:
            parsed = parse(resume)
        except ResumeParseError as exc:
            return jsonify({"error": str(exc)}), 422
        finally:
            resume.close()

        return jsonify(parsed), 200

    @flask_app.route("/", methods=["GET", "POST"])
    def index() -> Any:
        if request.method == "GET":
            return Response(INDEX_HTML, mimetype="text/html")
        return _handle_parse()

    @flask_app.route("/parse", methods=["POST"])
    def parse_endpoint() -> Any:
        return _handle_parse()

    return flask_app


app = create_app()
