"""Box-count upload handling and error states: every failure is an error envelope with NO motor command."""
import io

import pytest
from PIL import Image

from app.inspections.box_count.config import BoxCountSettings
from tests.fakes import FailingBoxEngine, box_png, box_ready_state, pending_state, png_bytes

URL = "/api/inspection/box-count"


def assert_envelope(r, status, code):
    assert r.status_code == status, r.text
    body = r.json()
    assert body["error_code"] == code and body["status"] == "ERROR"
    assert body["inspection_type"] == "box_count" and body["control_mode"] == "SIMULATED"
    assert "motor_command" not in body and body["message"]
    assert "Traceback" not in r.text and "File \"" not in r.text


@pytest.fixture
def client(make_client, thresholds):
    return make_client(pending_state(thresholds), box_state=box_ready_state())


def test_text_file_named_jpg_is_invalid_image(client):
    assert_envelope(client.post(URL, files={"image": ("a.jpg", b"not an image", "image/jpeg")}), 400, "INVALID_IMAGE")


def test_gif_is_unsupported_type(client):
    buf = io.BytesIO()
    Image.new("RGB", (200, 200), "white").save(buf, "GIF")
    assert_envelope(client.post(URL, files={"image": ("a.gif", buf.getvalue(), "image/gif")}), 415, "UNSUPPORTED_TYPE")


def test_tiny_image_is_invalid(client):
    assert_envelope(client.post(URL, files={"image": ("a.png", png_bytes(size=(10, 10)), "image/png")}), 400,
                    "INVALID_IMAGE")


def test_missing_image_field_is_invalid_request(client):
    assert_envelope(client.post(URL, files={"other": ("a.png", png_bytes(), "image/png")}), 422, "INVALID_REQUEST")


def test_no_body_is_invalid_request(client):
    assert_envelope(client.post(URL), 422, "INVALID_REQUEST")


def test_oversize_upload_is_rejected_413(make_client, thresholds):
    small = BoxCountSettings(max_upload_bytes=50_000)
    state = box_ready_state(small)
    c = make_client(pending_state(thresholds), box_state=state)
    c.app.state.box_settings = small
    big = png_bytes(size=(800, 800), noise=True)
    assert len(big) > 50_000
    assert_envelope(c.post(URL, files={"image": ("a.png", big, "image/png")}), 413, "FILE_TOO_LARGE")


def test_inference_exception_is_500_without_internals_and_app_survives(make_client, thresholds):
    engine = FailingBoxEngine(RuntimeError("secret-internal-path C:\\x"))
    c = make_client(pending_state(thresholds), box_state=box_ready_state(engine=engine))
    r = c.post(URL, files={"image": ("a.png", png_bytes(), "image/png")})
    assert_envelope(r, 500, "INFERENCE_FAILED")
    assert "secret-internal-path" not in r.text and "RuntimeError" not in r.text
    assert c.get("/api/health").status_code == 200


def test_failed_request_does_not_poison_the_next(make_client, thresholds):
    engine = FailingBoxEngine(RuntimeError("boom"))
    state = box_ready_state(engine=engine)
    c = make_client(pending_state(thresholds), box_state=state)
    assert c.post(URL, files={"image": ("a.png", png_bytes(), "image/png")}).status_code == 500
    state.engine = box_ready_state().engine  # lock must have been released
    r = c.post(URL, files={"image": ("a.png", box_png(), "image/png")})
    assert r.status_code == 200 and r.json()["motor_command"] == "PROCEED"
