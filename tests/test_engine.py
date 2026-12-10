"""Run with: POLICY_XML=... POLICY_JSON=... POLICY_PDF=... uv run pytest -q"""
import copy
import os
from pathlib import Path

import pytest

from policy_viewer.engine import build_trace, json_eval, simulate

XML = os.environ.get("POLICY_XML")
JSON = os.environ.get("POLICY_JSON")
PDF = os.environ.get("POLICY_PDF")
pytestmark = pytest.mark.skipif(not (XML and JSON), reason="set POLICY_XML and POLICY_JSON")


@pytest.fixture(scope="module")
def trace():
    return build_trace(Path(XML), Path(JSON), Path(PDF) if PDF else None)


def test_json_matches_xml(trace):
    assert trace.scenarios
    assert not trace.disagreements


def test_every_criterion_cites_the_xml(trace):
    for nid, n in trace.json.nodes.items():
        if n.kind == "criterion":
            assert any(c.title == "Citation found in XML" for c in trace.node_checks[nid]), nid


def test_mutation_is_detected(trace):
    """Dropping one OR branch from the JSON must make some scenarios disagree."""
    j = copy.deepcopy(trace.json)
    gate = next(n for n in j.nodes.values() if n.kind == "gate" and (n.op or "").upper() == "OR"
                and all(j.nodes[c].kind == "criterion" for c in n.children) and len(n.children) > 1)
    gate.children = gate.children[1:]
    assert any(not s.agree for s in simulate(trace.xml, j))
