import re
from pathlib import Path

import pytest
import yaml

from app.core.schemas import CapacitorInspectionResult
from tests.fakes import FakeOcr, line, png_bytes, ready_state

OPENAPI = yaml.safe_load(
    (Path(__file__).resolve().parents[3] / "specs" / "001-capacitor-spec-detection" / "contracts"
     / "capacitor-inspection.openapi.yaml").read_text(encoding="utf-8")
)
RESULT_SCHEMA = OPENAPI["components"]["schemas"]["InspectionResult"]


def post(client, data=None):
    return client.post("/api/inspection/capacitor",
                       files={"image": ("cap.png", data or png_bytes(), "image/png")})


def inspect(make_client, settings, thresholds, lines):
    client = make_client(ready_state(FakeOcr(lines), settings, thresholds))
    return post(client)


def test_pass_returns_proceed_and_full_contract(make_client, settings, thresholds):
    r = inspect(make_client, settings, thresholds, [line("2.25 MFD", 0.97)])
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "PASS" and body["motor_command"] == "PROCEED"
    assert body["detected_value"] == "2.25 MFD" and body["expected_value"] == "2.25 MFD"
    assert body["reason_code"] == "MATCH"
    assert body["control_mode"] == "SIMULATED"
    assert body["inspection_type"] == "capacitor"
    assert re.fullmatch(r"INS-\d{8}T\d{6}-[0-9a-f]{4}", body["inspection_id"])
    assert body["capacitor_verified"] is False  # ocr_only mode
    assert body["thresholds_calibrated"] is False  # shipped thresholds are provisional
    assert body["processing_ms"] >= 0
    assert 0 <= body["confidence"] <= 1
    CapacitorInspectionResult.model_validate(body)


def test_fail_returns_stop_and_names_both_values(make_client, settings, thresholds):
    body = inspect(make_client, settings, thresholds, [line("3 MFD", 0.97)]).json()
    assert (body["status"], body["motor_command"], body["reason_code"]) == ("FAIL", "STOP", "MISMATCH")
    assert body["detected_value"] == "3 MFD"
    assert "3 MFD" in body["reason"] and "2.25 MFD" in body["reason"]


@pytest.mark.parametrize(
    "lines,code,detected",
    [
        ([], "SPEC_NOT_FOUND", None),
        ([line("440 VAC"), line("50 Hz", y=50)], "SPEC_NOT_FOUND", None),
        ([line("2.25 MFD", 0.97), line("3 MFD", 0.97, y=50)], "CONFLICTING_READINGS", None),
        ([line("30+5 MFD", 0.97)], "CONFLICTING_READINGS", None),
        ([line("2.25 MFD", 0.50)], "LOW_CONFIDENCE", "2.25 MFD"),
        ([line("225 MFD", 0.99)], "AMBIGUOUS_READING", "225 MFD"),
        ([line("2.5 MFD", 0.92)], "AMBIGUOUS_READING", "2.5 MFD"),
    ],
)
def test_uncertain_outcomes_always_stop(make_client, settings, thresholds, lines, code, detected):
    body = inspect(make_client, settings, thresholds, lines).json()
    assert (body["status"], body["motor_command"], body["reason_code"]) == ("UNCERTAIN", "STOP", code)
    assert body["detected_value"] == detected
    assert body["reason"]


def test_response_matches_the_openapi_contract(make_client, settings, thresholds):
    for lines in ([line("2.25 MFD", 0.97)], [line("3 MFD", 0.97)], []):
        body = inspect(make_client, settings, thresholds, lines).json()
        for key in RESULT_SCHEMA["required"]:
            assert key in body, key
        assert set(body) <= set(RESULT_SCHEMA["properties"]), set(body) - set(RESULT_SCHEMA["properties"])
        assert body["status"] in RESULT_SCHEMA["properties"]["status"]["enum"]
        assert body["motor_command"] in RESULT_SCHEMA["properties"]["motor_command"]["enum"]
        assert body["reason_code"] in RESULT_SCHEMA["properties"]["reason_code"]["enum"]


def test_command_is_proceed_only_for_pass(make_client, settings, thresholds):
    cases = [[line("2.25 MFD", 0.97)], [line("3 MFD", 0.97)], [], [line("2.25 MFD", 0.4)]]
    for lines in cases:
        body = inspect(make_client, settings, thresholds, lines).json()
        assert (body["motor_command"] == "PROCEED") == (body["status"] == "PASS")


def test_expected_value_is_configurable_through_settings(make_client, settings, thresholds):
    from dataclasses import replace
    from decimal import Decimal

    three = replace(settings, expected_mfd=Decimal("3"))
    client = make_client(ready_state(FakeOcr([line("3 MFD", 0.97)]), three, thresholds), three)
    body = post(client).json()
    assert body["status"] == "PASS" and body["expected_value"] == "3 MFD"


def test_config_endpoint_reports_ready_pipeline(make_client, settings, thresholds):
    client = make_client(ready_state(FakeOcr(), settings, thresholds))
    body = client.get("/api/inspection/capacitor/config").json()
    assert body == {
        "expected_value": "2.25 MFD", "locator_mode": "ocr_only", "pipeline_ready": True, "pending": [],
        "thresholds_calibrated": False, "max_upload_bytes": settings.max_upload_bytes,
        "allowed_formats": ["jpeg", "png", "webp"],
    }
    assert client.get("/api/health").json() == {"status": "ok"}
