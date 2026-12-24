from pathlib import Path

import pytest

from app.core.config import load_settings, load_thresholds
from app.core.errors import PipelinePending

SAMPLES = Path(__file__).resolve().parents[1] / "calibration" / "samples"


@pytest.fixture(scope="session")
def settings():
    return load_settings({})


@pytest.fixture(scope="session")
def thresholds():
    return load_thresholds()


@pytest.fixture(scope="session")
def amcap_bytes():
    path = SAMPLES / "amcap_2p25_mfd.png"
    if not path.is_file():
        pytest.skip(f"sample image not found: {path}")
    return path.read_bytes()


@pytest.fixture(scope="session")
def real_ocr(settings):
    """The real PaddleOCR engine, loaded once. Skips (with a reason) if it cannot load."""
    from app.inspections.capacitor.ocr import PaddleOcrEngine

    try:
        return PaddleOcrEngine(settings)
    except PipelinePending as exc:
        pytest.skip(f"OCR model unavailable: {exc}")


@pytest.fixture(scope="session")
def real_engine(settings, thresholds, real_ocr):
    from app.inspections.capacitor.engine import CapacitorEngine
    from app.inspections.capacitor.locator import FullFrameLocator

    return CapacitorEngine(FullFrameLocator(), real_ocr, settings, thresholds)


@pytest.fixture
def make_client(settings, thresholds):
    """Factory: client against the real FastAPI app with a given (test-double) pipeline state."""
    from fastapi.testclient import TestClient

    from app.main import create_app

    clients = []

    def _make(state, app_settings=None, box_state=None):
        # Box pipeline defaults to "pending" so these tests never load real weights.
        from tests.fakes import box_pending_state

        box = box_state if box_state is not None else box_pending_state()
        app = create_app(app_settings or settings, capacitor_state_factory=lambda s: state,
                         box_count_state_factory=lambda s: box)
        client = TestClient(app, raise_server_exceptions=False)
        client.__enter__()
        clients.append(client)
        return client

    yield _make
    for c in clients:
        c.__exit__(None, None, None)
