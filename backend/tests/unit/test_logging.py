"""An inspection logs id/status/reason/timing only: never image bytes or file contents."""
import logging

from tests.contract.test_capacitor_outcomes import post
from tests.fakes import FakeOcr, line, png_bytes, ready_state


def test_success_log_has_metadata_only(make_client, settings, thresholds, caplog):
    client = make_client(ready_state(FakeOcr([line("2.25 MFD", 0.97)]), settings, thresholds))
    data = png_bytes()
    with caplog.at_level(logging.DEBUG):
        r = post(client, data)
    text = "\n".join(rec.getMessage() for rec in caplog.records)
    assert r.json()["inspection_id"] in text and "status=PASS" in text
    assert "cap.png" not in text and repr(data[:16]) not in text and data[:8].hex() not in text


def test_failure_log_names_exception_type_not_payload(make_client, settings, thresholds, caplog):
    client = make_client(ready_state(FakeOcr(error=RuntimeError("boom")), settings, thresholds))
    with caplog.at_level(logging.DEBUG):
        post(client, png_bytes())
    msgs = [rec.getMessage() for rec in caplog.records if rec.name.startswith("inspection")]
    assert any("RuntimeError" in m for m in msgs)
    assert not any("PNG" in m or "\\x89" in m for m in msgs)
