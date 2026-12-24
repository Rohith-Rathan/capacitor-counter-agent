"""The two inspection pipelines never affect each other."""
from tests.fakes import (
    FailingBoxEngine, FakeOcr, box_pending_state, box_png, box_ready_state, line, pending_state, png_bytes, ready_state,
)

CAP, BOX = "/api/inspection/capacitor", "/api/inspection/box-count"


def post(client, url, data=None):
    return client.post(url, files={"image": ("x.png", data or png_bytes(noise=True), "image/png")})


def test_box_pending_does_not_break_capacitor(make_client, settings, thresholds):
    c = make_client(ready_state(FakeOcr([line("2.25 MFD", 0.97)]), settings, thresholds),
                    box_state=box_pending_state())
    assert post(c, BOX, box_png()).status_code == 503
    r = post(c, CAP)
    assert r.status_code == 200 and r.json()["motor_command"] == "PROCEED"
    assert c.get("/api/health").status_code == 200


def test_capacitor_pending_does_not_break_box(make_client, thresholds):
    c = make_client(pending_state(thresholds), box_state=box_ready_state())
    assert post(c, CAP).status_code == 503
    r = post(c, BOX, box_png())
    assert r.status_code == 200 and r.json()["motor_command"] == "PROCEED"


def test_box_failure_does_not_change_capacitor_result(make_client, settings, thresholds):
    c = make_client(ready_state(FakeOcr([line("3 MFD", 0.97)]), settings, thresholds),
                    box_state=box_ready_state(engine=FailingBoxEngine(RuntimeError("boom"))))
    assert post(c, BOX, box_png()).status_code == 500
    body = post(c, CAP).json()
    assert (body["inspection_type"], body["status"], body["motor_command"]) == ("capacitor", "FAIL", "STOP")


def test_each_pipeline_reports_only_its_own_result_type(make_client, settings, thresholds):
    c = make_client(ready_state(FakeOcr([line("2.25 MFD", 0.97)]), settings, thresholds),
                    box_state=box_ready_state())
    cap, box = post(c, CAP).json(), post(c, BOX, box_png(missing={(0, 0), (1, 1)})).json()
    assert (cap["inspection_type"], cap["status"]) == ("capacitor", "PASS")
    assert (box["inspection_type"], box["status"]) == ("box_count", "FAIL")
    assert "detected_count" not in cap and "capacitor_verified" not in box
