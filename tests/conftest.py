"""Shared fixtures. Point the tests at a policy with POLICY_XML, POLICY_JSON and (optionally) POLICY_PDF."""
import os
from pathlib import Path

import pytest

from policy_viewer.engine import build_trace

XML = os.environ.get("POLICY_XML")
JSON = os.environ.get("POLICY_JSON")
PDF = os.environ.get("POLICY_PDF")
needs_policy = pytest.mark.skipif(not (XML and JSON), reason="set POLICY_XML and POLICY_JSON")


@pytest.fixture(scope="module")
def trace():
    return build_trace(Path(XML), Path(JSON), Path(PDF) if PDF else None)
