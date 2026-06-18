import io
import os
import sys
import zipfile
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import app as flask_app, _jobs, _jobs_lock


@pytest.fixture
def app():
    flask_app.config['TESTING'] = True
    yield flask_app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture(autouse=True)
def clear_jobs():
    """Wipe the in-memory job store before every test so tests don't bleed."""
    with _jobs_lock:
        _jobs.clear()
    yield
    with _jobs_lock:
        _jobs.clear()


# Helpers

def make_zip(files: dict) -> bytes:
    """Build an in-memory zip. *files* is {filename: str_or_bytes_content}."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        for name, content in files.items():
            if isinstance(content, str):
                content = content.encode()
            zf.writestr(name, content)
    return buf.getvalue()


# Sample content that contains exactly two distinct tokens
FIRMWARE_CONTENT_WITH_TOKENS = (
    "<Tkn001ABCDETkn> some data <Tkn002XYZABTkn> more data <Tkn001ABCDETkn>"
)

# Content that has no tokens at all
FIRMWARE_CONTENT_NO_TOKENS = "plain text without any tokens here"
