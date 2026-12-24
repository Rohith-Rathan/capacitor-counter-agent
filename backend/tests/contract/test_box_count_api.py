"""Box-count API: response contract, outcomes and simulated commands.

Synthetic top-view boxes go through the REAL OpenCV engine, decision rules and output adapter. This proves the rules
and wiring on clean geometry, NOT accuracy on real camera frames (calibrate on the production camera).
"""
import re
from pathlib import Path

import pytest
import yaml

from app.core.schemas import BoxCountInspectionResult
from app.inspections.box_count.config import BoxCountSettings
from tests.fakes import BOX_PITCH, box_pending_state, box_png, box_ready_state, pending_state, png_bytes

URL = "/api/inspection/box-count"
OPENAPI = yaml.safe_load(
    (Path(__file__).resolve().parents[3] / "specs" / "002-box-quantity-detection" / "contracts"
     / "box-count-inspection.openapi.yaml").read_text(encoding="utf-8")
)
RESULT_SCHEMA = OPENAPI["components"]["schemas"]["InspectionResult"]

MM = BOX_PITCH / 28.4  # pixels per millimetre in the synthetic scene


def post(client, data=None):
    return client.post(URL, files={"image": ("box.png", data or box_png(), "image/png")})


@pytest.fixture
def client(make_client, thresholds, monkeypatch):
    monkeypatch.setenv("BOX_DETECTOR", "opencv")  # the engine here is the OpenCV one; the default is yolo
    return make_client(pending_state(thresholds), box_state=box_ready_state())


def test_full_box_passes_with_proceed_and_full_contract(client):
    r = post(client)
    assert r.status_code == 200
    body = r.json()
    assert (body["status"], body["motor_command"], body["reason_code"]) == ("PASS", "PROCEED", "CELLS_OK")
    assert body["inspection_type"] == "box_count" and body["control_mode"] == "SIMULATED"
    assert body["expected_count"] == 50 and body["detected_count"] == 50
    assert body["expected_value"] == "50 capacitors" and body["detected_value"] == "50 capacitors"
    assert body["reliable"] is True and body["reliability_flags"] == []
    assert body["thresholds_calibrated"] is False  # shipped thresholds are provisional
    assert re.fullmatch(r"INS-\d{8}T\d{6}-[0-9a-f]{4}", body["inspection_id"])
    assert body["processing_ms"] >= 0 and "confidence" in body
    assert body["cell_counts"] == {"OK": 50, "MISSING": 0, "MISALIGNED": 0, "SIZE_ANOMALY": 0, "REVIEW": 0}
    assert len(body["cells"]) == 50 and {c["status"] for c in body["cells"]} == {"OK"}
    BoxCountInspectionResult.model_validate(body)


@pytest.mark.parametrize(
    "scene,code,cell",
    [
        (dict(missing={(4, 2)}), "CELL_MISSING", (5, 3, "MISSING")),
        (dict(over={(3, 3): (int(9.5 * MM), 0, 24)}), "CELL_MISALIGNED", (4, 4, "MISALIGNED")),   # 9.5 mm > 8.4 mm
        (dict(over={(2, 2): (0, 0, 19)}), "CELL_SIZE_ANOMALY", (3, 3, "SIZE_ANOMALY")),          # ~22 mm
        (dict(over={(6, 1): (0, 0, 27)}), "CELL_SIZE_ANOMALY", (7, 2, "SIZE_ANOMALY")),          # ~31.5 mm
    ],
)
def test_one_bad_cell_fails_the_box_and_names_the_cell(client, scene, code, cell):
    body = post(client, box_png(**scene)).json()
    assert (body["status"], body["reason_code"], body["motor_command"]) == ("FAIL", code, "STOP")
    bad = [(c["row"], c["col"], c["status"]) for c in body["cells"] if c["status"] not in ("OK", "REVIEW")]
    assert bad == [cell]  # a neighbour overlapped by a shifted capacitor may additionally be REVIEW
    assert f"r{cell[0]}c{cell[1]}" in body["reason"]
    BoxCountInspectionResult.model_validate(body)


def test_small_shift_well_inside_tolerance_still_passes(client):
    body = post(client, box_png(over={(3, 3): (int(2 * MM), 0, 24)})).json()  # 2 mm: far from 8.4, no overlap with neighbours
    assert body["status"] == "PASS"


def test_shift_near_the_limit_is_review_and_uncertain_with_stop(client):
    """7.5 mm is inside 8.4 mm but within the 1.9 mm review band; the empty cell it reaches into is review, not missing."""
    body = post(client, box_png(missing={(3, 2)}, over={(3, 3): (-int(7.5 * MM), 0, 24)})).json()
    assert (body["status"], body["reason_code"], body["motor_command"]) == ("UNCERTAIN", "CELL_REVIEW", "STOP")
    assert body["cell_counts"]["REVIEW"] == 2 and body["cell_counts"]["MISSING"] == 0
    assert {(c["row"], c["col"]) for c in body["cells"] if c["status"] == "REVIEW"} == {(4, 3), (4, 4)}
    assert body["reliable"] is True and body["reliability_flags"] == []  # a review is not an image-reliability problem
    BoxCountInspectionResult.model_validate(body)


def test_box_with_misaligned_and_size_anomaly_but_none_missing_fails(client):
    body = post(client, box_png(over={(3, 3): (int(9.5 * MM), 0, 24), (2, 2): (0, 0, 19)})).json()
    assert (body["status"], body["detected_count"]) == ("FAIL", 50)  # all 50 present, still not shippable
    assert body["cell_counts"]["MISALIGNED"] == 1 and body["cell_counts"]["SIZE_ANOMALY"] == 1


def test_most_severe_class_names_the_fail_reason(client):
    body = post(client, box_png(missing={(0, 0)}, over={(3, 3): (int(9.5 * MM), 0, 24)})).json()
    assert body["reason_code"] == "CELL_MISSING" and body["cell_counts"]["MISALIGNED"] == 1


def test_flat_image_is_uncertain_never_pass(client):
    body = post(client, png_bytes()).json()  # flat grey frame: no detail to trust, no grid
    assert (body["status"], body["motor_command"], body["reason_code"]) == ("UNCERTAIN", "STOP", "IMAGE_QUALITY")
    assert body["reliable"] is False and body["cells"] == [] and body["detected_count"] is None


def test_command_is_proceed_only_for_pass(client):
    for scene in (dict(), dict(missing={(1, 1)}), dict(over={(0, 0): (0, 0, 19)})):
        body = post(client, box_png(**scene)).json()
        assert (body["motor_command"] == "PROCEED") == (body["status"] == "PASS"), scene


def test_response_matches_openapi_contract(client):
    for data in (box_png(), box_png(missing={(1, 1)}), png_bytes()):
        body = post(client, data).json()
        for key in RESULT_SCHEMA["required"]:
            assert key in body, key
        assert set(body) <= set(RESULT_SCHEMA["properties"]), set(body) - set(RESULT_SCHEMA["properties"])
        assert body["status"] in RESULT_SCHEMA["properties"]["status"]["enum"]
        assert body["motor_command"] in RESULT_SCHEMA["properties"]["motor_command"]["enum"]
        assert body["reason_code"] in RESULT_SCHEMA["properties"]["reason_code"]["enum"]
        cell_schema = OPENAPI["components"]["schemas"]["Cell"]
        for cell in body["cells"]:
            assert set(cell) <= set(cell_schema["properties"]) and cell["status"] in cell_schema["properties"]["status"]["enum"]


def test_cells_are_normalised_boxes_with_measurements(client):
    cells = post(client).json()["cells"]
    for c in cells:
        assert all(0 <= v <= 1 for v in c["box"]) and c["box"][0] < c["box"][2] and c["box"][1] < c["box"][3]
        assert 25.2 <= c["diameter_mm"] <= 30.8 and 0 <= c["shift_mm"] <= 8.4


def test_expected_quantity_other_than_the_grid_leaves_pipeline_pending():
    from app.api.box_count import build_box_count_state

    state = build_box_count_state(BoxCountSettings(expected_quantity=10, detector="opencv"))
    assert state.ready is False and state.engine is None and state.pending == ["box_count_config"]


def test_config_endpoint_reports_ready_and_expected_quantity(client):
    cfg = client.get(URL + "/config").json()
    assert cfg["pipeline_ready"] is True and cfg["pending"] == [] and cfg["detector"] == "opencv"
    assert cfg["expected_count"] == 50 and cfg["expected_value"] == "50 capacitors"
    assert cfg["thresholds_calibrated"] is False


# ------------------------------------------------------ pending: no fabricated result
def test_pending_pipeline_returns_503_with_no_result_or_command(make_client, thresholds):
    client = make_client(pending_state(thresholds), box_state=box_pending_state())
    r = post(client)
    assert r.status_code == 503
    body = r.json()
    assert body["error_code"] == "PIPELINE_PENDING" and body["status"] == "ERROR"
    assert body["inspection_type"] == "box_count"
    for forbidden in ("motor_command", "detected_count", "detected_value", "confidence", "cells"):
        assert forbidden not in body
    cfg = client.get(URL + "/config").json()
    assert cfg["pipeline_ready"] is False and cfg["pending"] == ["box_count_config"]
