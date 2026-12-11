"""Run with: POLICY_XML=... POLICY_JSON=... POLICY_PDF=... uv run pytest -q"""
import copy

from policy_viewer.engine import json_eval, simulate
from tests.conftest import needs_policy

pytestmark = needs_policy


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
