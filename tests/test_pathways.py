"""Pathways model: starting points and tree from the XML, graph from the JSON."""
import re

from policy_viewer import pathways
from tests.conftest import needs_policy

pytestmark = needs_policy


def test_starting_points_are_the_request_types(trace):
    sps = pathways.starting_points(trace)
    fork = trace.xml.questions[sps[0]["gqid"]]
    assert [sp["value"] for sp in sps] == [c.value for c in fork.choices]
    # questions before the fork have exactly one answer that carries on
    for g, v in sps[0]["prereq"]:
        q = trace.xml.questions[g]
        assert sum(pathways.xml_route(q, (c.value,))[1].startswith("Q:") for c in q.choices) == 1


def test_tree_covers_every_xml_answer_path_once(trace):
    model = pathways.build_model(trace)
    # the prerequisite answers that end the flow are repeated in every starting point, so count each key once
    paths = {}
    for sp in model["startingPoints"]:
        for lf in sp["leaves"]:
            paths[lf["key"].split(":", 1)[1]] = lf["paths"]
            assert lf["agree"] == lf["paths"], lf["key"]
            assert lf["paths"] > 0, f"no XML answer path reaches {lf['key']}"
    assert sum(paths.values()) == len(trace.scenarios)


def test_graph_draws_each_json_node_once(trace):
    svg, adj = pathways.graph_svg(trace)
    drawn = re.findall(r'class="gn [^"]*" data-node="([^"]+)"', svg)
    assert len(drawn) == len(set(drawn)) == len(adj)
    reachable, stack = set(), list(trace.json.roots.values())
    while stack:
        n = stack.pop()
        if n in reachable or n not in trace.json.nodes:
            continue
        reachable.add(n)
        stack += trace.json.nodes[n].children
    assert set(drawn) == reachable


def test_expression_matches_engine(trace):
    from policy_viewer.engine import json_eval
    for s in trace.scenarios[::7]:
        ans = s.answers
        true = json_eval(trace.json, ans)
        for rid in trace.json.roots.values():
            assert pathways.evaluate(pathways.to_expr(trace, rid), ans) == (rid in true)
