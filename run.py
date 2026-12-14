"""Local development and WSGI entrypoint for ResumeFlask."""

import os

from app.main import app

if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    app.run(host=host, port=port)
