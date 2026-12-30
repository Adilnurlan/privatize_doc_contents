"""The TypeScript SDK (``packages/typescript-sdk``): its tests, run with Node against the
engine of ``tests/sdk/conftest.py``, and its types against the API's schemas."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from engine.api import schemas
from engine.core.anonymization.models import VerificationReport
from engine.core.detection.models import DetectedEntity, ProcessingWarning
from engine.core.document_ir import formatting
from engine.core.document_ir.layout import PageArea
from engine.core.document_ir.models import BlockOrigin, SourceLocation
from engine.core.pipeline.report import DocumentReport, Found, Inspected, ReportWarning
from engine.windows import SYSTEM_ENV
from tests.sdk.conftest import Server

ROOT = Path(__file__).resolve().parents[2]
SDK = ROOT / "packages" / "typescript-sdk"
TYPES = SDK / "src" / "types.ts"
NODE = shutil.which("node")

needs_node = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")


def _node_test(files: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    assert NODE is not None
    return subprocess.run(  # noqa: S603 (the installed Node, the SDK's own tests)
        # The flag is for Node.js before 22.18, which reads no TypeScript without it.
        [NODE, "--experimental-strip-types", "--test", *files],
        cwd=SDK,
        env={
            **SYSTEM_ENV,
            "TEMP": tempfile.gettempdir(),
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", ""),
            **env,
        },
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )


def _summary(done: subprocess.CompletedProcess[str]) -> str:
    lines = [line for line in done.stdout.splitlines() if line.startswith(("not ok", "# "))]
    return "\n".join(lines[-40:]) + done.stderr[-2000:]


@needs_node
@pytest.mark.enable_socket
def test_the_sdk_on_its_own() -> None:
    done = _node_test(["test/sdk.test.ts"], {})
    assert done.returncode == 0, _summary(done)
    assert "# fail 0" in done.stdout


@needs_node
@pytest.mark.models
@pytest.mark.enable_socket
@pytest.mark.usefixtures("names_model")
def test_the_sdk_against_a_real_engine(server: Server) -> None:
    done = _node_test(
        ["test/engine.test.ts"],
        {
            "PRIVACY_ENGINE_SDK_TEST_PORT": str(server.port),
            "PRIVACY_ENGINE_SDK_TEST_HOME": str(server.home),
            "PRIVACY_ENGINE_SDK_TEST_DOCUMENTS": str(server.documents),
        },
    )
    assert done.returncode == 0, _summary(done)
    assert "# skipped 0" in done.stdout
    assert "# fail 0" in done.stdout


# --- the types against the schemas -------------------------------------------------------


def _interfaces() -> dict[str, set[str]]:
    """Each interface's top-level fields; inline object types are read as their own
    entries, named ``Interface.field``."""
    source = TYPES.read_text(encoding="utf-8")
    found: dict[str, set[str]] = {}
    for match in re.finditer(r"export interface (\w+) \{\n(.*?)\n\}", source, re.S):
        name, body = match.groups()
        fields: set[str] = set()
        nested: str | None = None
        for line in body.splitlines():
            top = re.match(r"^  (\w+)\??: (.*)$", line)
            if top:
                fields.add(top.group(1))
                nested = top.group(1) if top.group(2).strip() == "{" else None
                if nested:
                    found[f"{name}.{nested}"] = set()
                continue
            inner = re.match(r"^    (\w+)\??:", line)
            if inner and nested:
                found[f"{name}.{nested}"].add(inner.group(1))
        found[name] = fields
    return found


PAIRS: list[tuple[str, Any]] = [
    ("Health", schemas.HealthView),
    ("Health.models", schemas.ModelsView),
    ("ApiErrorBody", schemas.ErrorView),
    ("JobAccepted", schemas.JobAccepted),
    ("Job", schemas.JobView),
    ("ProcessingWarning", ProcessingWarning),
    ("DocumentView", schemas.DocumentView),
    ("SourceLocation", SourceLocation),
    ("DetectedEntity", DetectedEntity),
    ("BlockOrigin", BlockOrigin),
    ("Block", schemas.BlockView),
    ("Decision", schemas.Decision),
    ("ReportWarning", ReportWarning),
    ("Verification", VerificationReport),
    ("DocumentReport", DocumentReport),
    ("DocumentReport.inspected", Inspected),
    ("DocumentReport.found", Found),
    ("MappingInfo", schemas.MappingView),
    ("Restored", schemas.RestoreView),
    ("PageSize", schemas.PageSizeView),
    ("Place", schemas.PlaceView),
    ("Layout", schemas.LayoutView),
    ("PagePicture", schemas.PagePictureView),
    ("PageArea", PageArea),
    ("Formatting", formatting.Formatting),
    ("BlockFormat", formatting.BlockFormat),
    ("TextSpan", formatting.TextSpan),
    ("TextPicture", formatting.Picture),
    ("DecisionsResult", schemas.DecisionsResult),
    ("ManualEntityResult", schemas.ManualEntityResult),
    ("DeletedResult", schemas.DeletedView),
]


@pytest.mark.parametrize(("interface", "model"), PAIRS, ids=[p[0] for p in PAIRS])
def test_the_types_have_every_field_of_the_api(interface: str, model: type[BaseModel]) -> None:
    assert _interfaces()[interface] == set(model.model_fields)
