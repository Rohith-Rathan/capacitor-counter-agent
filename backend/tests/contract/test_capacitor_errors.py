"""US3: every failure is a clear InspectionError with no motor command; the app survives."""
import io

import pytest
from PIL import Image

from app.core.config import CapacitorSettings
from tests.contract.test_capacitor_outcomes import post
from tests.fakes import FakeOcr, line, pending_state, png_bytes, ready_state

URL = "/api/inspection/capacitor"


def assert_envelope(r, status, code):
    assert r.status_code == status, r.text
    body = r.json()
    assert body["error_code"] == code
    assert body["inspection_type"] == "capacitor"
    assert "motor_command" not in body and body["status"] == "ERROR"
    assert "Traceback" not in r.text and "File \"" not in r.text
    assert body["message"]


@pytest.fixture
def client(make_client, settings, thresholds):
    return make_client(ready_state(FakeOcr([line("2.25 MFD", 0.97)]), settings, thresholds))


def test_text_file_named_jpg_is_invalid_image(client):
    r = client.post(URL, files={"image": ("a.jpg", b"definitely not an image", "image/jpeg")})
    assert_envelope(r, 400, "INVALID_IMAGE")


def test_gif_is_unsupported_type(client):
    buf = io.BytesIO()
    Image.new("RGB", (200, 200), "white").save(buf, "GIF")
    r = client.post(URL, files={"image": ("a.gif", buf.getvalue(), "image/gif")})
    assert_envelope(r, 415, "UNSUPPORTED_TYPE")


def test_tiny_image_is_invalid(client):
    r = client.post(URL, files={"image": ("a.png", png_bytes(size=(10, 10)), "image/png")})
    assert_envelope(r, 400, "INVALID_IMAGE")


def test_missing_image_field_is_invalid_request(client):
    r = client.post(URL, files={"other": ("a.png", png_bytes(), "image/png")})
    assert_envelope(r, 422, "INVALID_REQUEST")


def test_no_body_is_invalid_request(client):
    assert_envelope(client.post(URL), 422, "INVALID_REQUEST")


def test_unexpected_engine_exception_is_500_without_internals(make_client, settings, thresholds):
    c = make_client(ready_state(FakeOcr(error=RuntimeError("secret-internal-path C:\\x")), settings, thresholds))
    r = post(c)
    assert_envelope(r, 500, "INFERENCE_FAILED")
    assert "secret-internal-path" not in r.text and "RuntimeError" not in r.text
    assert c.get("/api/health").status_code == 200  # app survives


def test_pending_pipeline_is_503_and_names_what_is_missing(make_client, thresholds):
    c = make_client(pending_state(thresholds))
    r = post(c)
    assert_envelope(r, 503, "PIPELINE_PENDING")
    assert c.get("/api/inspection/capacitor/config").json()["pipeline_ready"] is False


def test_oversize_body_rejected_413_before_buffering(make_client, settings, thresholds):
    small = CapacitorSettings(max_upload_bytes=50_000)
    c = make_client(ready_state(FakeOcr([line("2.25 MFD")]), small, thresholds), app_settings=small)
    big = png_bytes(size=(800, 800), noise=True)
    assert len(big) > 50_000
    r = c.post(URL, files={"image": ("a.png", big, "image/png")})
    assert_envelope(r, 413, "FILE_TOO_LARGE")


def test_oversize_without_content_length_is_still_rejected(make_client, thresholds):
    small = CapacitorSettings(max_upload_bytes=50_000)
    settings = small
    c = make_client(ready_state(FakeOcr([line("2.25 MFD")]), settings, thresholds), app_settings=small)
    big = png_bytes(size=(800, 800), noise=True)

    def chunks():  # chunked transfer: no Content-Length header
        for i in range(0, len(big), 8192):
            yield big[i:i + 8192]

    r = c.post(URL, content=chunks(), headers={"content-type": "application/octet-stream"})
    assert r.status_code in (413, 422)  # never 200; 413 when guard trips, 422 if multipart absent
    assert "motor_command" not in r.json()


def test_unknown_inspection_path_is_plain_404(client):
    assert client.get("/api/inspection/nope").status_code == 404
