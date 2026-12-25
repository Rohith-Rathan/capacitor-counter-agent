"""FR-014: the engines are independent of web, upload and output layers (input/engine/output are swappable)."""
import subprocess
import sys

import pytest


@pytest.mark.parametrize("engine", ["app.inspections.capacitor.engine", "app.inspections.box_count.engine", "app.inspections.box_count.engine_v1"])
def test_engine_import_pulls_no_web_upload_or_output_modules(engine):
    code = (
        f"import sys; import {engine}; "
        "bad=[m for m in sys.modules if m.split('.')[0] in ('fastapi','starlette','uvicorn') "
        "or m in ('app.api','app.main','app.core.output_adapter','app.core.http_errors','app.core.limits') "
        "or m.startswith('app.api.')]; print(sorted(bad)); sys.exit(1 if bad else 0)"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, f"{engine} imports forbidden modules: {r.stdout}{r.stderr}"
