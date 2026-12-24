"""US2: simultaneous requests are serialised, independent and never block the rest of the app."""
import threading
import time

from tests.fakes import FakeOcr, line, png_bytes, ready_state
from tests.contract.test_capacitor_outcomes import post


def test_two_simultaneous_posts_both_return_valid_results_and_health_stays_up(make_client, settings, thresholds):
    ocr = FakeOcr([line("2.25 MFD", 0.97)], delay=0.4)
    client = make_client(ready_state(ocr, settings, thresholds))
    results, health = {}, {}

    def run(key):
        results[key] = post(client, png_bytes())

    threads = [threading.Thread(target=run, args=(k,)) for k in ("a", "b")]
    for t in threads:
        t.start()
    time.sleep(0.15)  # both are now in flight
    health["r"] = client.get("/api/health")
    for t in threads:
        t.join(timeout=30)

    assert health["r"].status_code == 200
    bodies = [results[k].json() for k in ("a", "b")]
    assert all(results[k].status_code == 200 for k in ("a", "b"))
    assert all(b["status"] == "PASS" and b["motor_command"] == "PROCEED" for b in bodies)
    assert bodies[0]["inspection_id"] != bodies[1]["inspection_id"]


def test_failing_request_does_not_poison_the_next_one(make_client, settings, thresholds):
    ocr = FakeOcr(error=RuntimeError("boom"))
    client = make_client(ready_state(ocr, settings, thresholds))
    assert post(client).status_code == 500
    ocr.error = None
    ocr.lines = [line("2.25 MFD", 0.97)]
    assert post(client).json()["status"] == "PASS"
