"""Pathways: the policy as an algorithm a reviewer can walk, browse as a tree, or see as a graph.

* **Walkthrough and tree** come from the XML (the source of truth), which is a state
  machine: each question routes each answer to another question or to a decision.
  The first question whose answers lead different ways is the fork; each of its
  answers is a *starting point*. Questions before it (an age check, say) are asked
  on every pathway. The tree gives each choose-one answer its own branch, so later
  questions are repeated under every branch that reaches them; choose-all questions
  branch once per XML rule. Each outcome also shows whether the JSON logic gives
  the same result for the same answers.
* **The graph** comes from the JSON logic: one circle per criterion (a question and
  answer) and one box per boolean gate (AND, OR, NOT), each shared node drawn once.

Every branch, outcome and graph node carries the XML anchors that link it to the PDF.
"""
from __future__ import annotations

import html
import re
from collections import defaultdict, deque

from .engine import OP_TEXT, Question, Route, Trace, _answers_for, _cond_holds, short_id

E = html.escape
MAX_LEAVES = 400  # above this, a starting point's tree groups same-result answers on one branch
PALETTE = ["#4f46e5", "#0891b2", "#059669", "#d97706", "#db2777", "#7c3aed", "#0284c7", "#65a30d", "#dc2626", "#475569"]


def icon(name: str, cls: str = "") -> str:
    return f'<span class="material-icons pv-ic {cls}">{name}</span>'


# --------------------------------------------------------------------------- expressions


def _op(n) -> str:
    op = (n.op or "AND").upper()
    if op in ("NONE", "NOT", "NOR"):
        return "NONE"
    if op in ("ATLEAST", "AT_LEAST", "MIN"):
        return "ATLEAST"
    return op if op in ("AND", "OR") else "AND"


def to_expr(t: Trace, nid: str, seen: tuple = ()) -> dict:
    """The JSON node as a plain boolean expression over XML answers."""
    n = t.json.nodes.get(nid)
    if n is None or (n.kind == "criterion" and not n.clause):
        return {"op": "FALSE", "nid": nid, "kids": []}
    if n.kind == "criterion":
        return {"q": n.clause[0], "v": n.clause[1], "nid": nid}
    e = {"op": _op(n), "nid": nid, "kids": [to_expr(t, c, seen + (nid,)) for c in n.children if c not in seen]}
    if n.min_true:
        e["k"] = n.min_true
    if n.more_choices:
        e["more"] = n.more_choices.rsplit(":", 1)[-1]
    return e


def evaluate(e: dict, answers: dict[str, set[str]]) -> bool:
    if "q" in e:
        return e["v"] in answers.get(e["q"], ())
    vals = [evaluate(k, answers) for k in e["kids"]]
    return {"AND": all(vals), "OR": any(vals), "NONE": not any(vals),
            "ATLEAST": sum(vals) >= e.get("k", 1)}.get(e["op"], False)


def _walk(e: dict):
    yield e
    for k in e.get("kids", []):
        yield from _walk(k)


# --------------------------------------------------------------------------- XML helpers


def split_title(title: str) -> tuple[str, str]:
    """'Noninvasive cardiac event recording, Choose one:' -> ('Noninvasive cardiac event recording', 'Choose one')."""
    m = re.match(r"(.*?),?\s*(Choose (?:one|all that apply))\s*:?\s*$", title or "")
    return (m.group(1), m.group(2)) if m else ((title or "").rstrip(": "), "")


def xml_depth(t: Trace) -> dict[str, int]:
    x = t.xml
    depth, dq = {x.start: 0}, deque([x.start])
    while dq:
        g = dq.popleft()
        for r in x.questions[g].routes if g in x.questions else []:
            if r.result_type == "QUES" and r.target not in depth:
                depth[r.target] = depth[g] + 1
                dq.append(r.target)
    return depth


def xml_route(q: Question, chosen: tuple[str, ...]) -> tuple[int | None, str]:
    r = next((r for r in q.routes if all(_cond_holds(c, chosen) for c in r.conditions)), None)
    if r is None:
        return None, "STOP"
    return r.index, ("Q:" if r.result_type == "QUES" else "R:") + r.target


def target_text(t: Trace, tgt: str) -> str:
    if tgt == "STOP":
        return "no XML rule matches (stops for a reviewer)"
    kind, ident = tgt.split(":", 1)
    if kind == "Q":
        q = t.xml.questions.get(ident)
        return f"GQID {ident} · {split_title(q.title)[0] if q else '?'}"
    r = t.xml.recs.get(ident)
    return f"{'Criteria met' if r and r.met else 'Criteria not met'} · GRID {ident}"


def choice_text(t: Trace, g: str, v: str) -> str:
    q = t.xml.questions.get(g)
    c = q.choice(v) if q else None
    return c.text if c else f"{g} = {v}"


# --------------------------------------------------------------------------- XML state machine


def cond_text(t: Trace, q: Question, c) -> str:
    """A routing condition in words, with choice numbers replaced by their text."""
    def names(sep):
        return sep.join(f"“{_trunc(choice_text(t, q.gqid, v), 60)}”" for v in c.value.split(","))
    op = c.op
    if op == "EQ":
        return f"answer is {names('')}"
    if op == "IN":
        return f"answer is {names(' or ')}"
    if op == "NE":
        return f"answer is not {names('')}"
    if op == "CHOICE":
        return f"{names(' and ')} chosen"
    if op == "NOTCHOICE":
        return f"{names(' or ')} not chosen"
    return OP_TEXT.get(op, "{op} {v}").format(op=op, v=c.value)


def route_text(t: Trace, q: Question, r: Route) -> str:
    return " and ".join(cond_text(t, q, c) for c in r.conditions) or "always"


def _trunc(s: str, k: int) -> str:
    return s if len(s) <= k else s[:k - 1] + "…"


def starting_points(t: Trace) -> list[dict]:
    """The distinct starting points of the XML flow.

    From the first question, questions where only one answer carries on (an age check,
    say) are prerequisites that every pathway shares. The first question whose answers
    lead different ways is the fork: each of its answers is a starting point.
    """
    x = t.xml
    g, prereq, seen = x.start, [], set()
    while g in x.questions and g not in seen:
        seen.add(g)
        q = x.questions[g]
        if q.qtype == "MULT":
            break
        cont = [(c.value, tgt) for c in q.choices for _, tgt in [xml_route(q, (c.value,))] if tgt.startswith("Q:")]
        if len(cont) == 1:
            prereq.append((g, cont[0][0]))
            g = cont[0][1][2:]
            continue
        break
    q = x.questions.get(g)
    if q is None or q.qtype == "MULT":
        return [{"id": 0, "title": "Start", "sub": "", "gqid": x.start, "forced": {}, "prereq": prereq}]
    out = []
    for c in q.choices:
        _, tgt = xml_route(q, (c.value,))
        out.append({"id": len(out), "title": c.text, "sub": split_title(q.title)[0], "gqid": g, "value": c.value,
                    "forced": {g: [c.value]}, "prereq": prereq, "first": tgt})
    return out


def _branches(t: Trace, q: Question, forced: dict, grouped: bool) -> list[dict]:
    """The ways out of a question: one per choice (choose-one) or one per XML rule (choose-all)."""
    out = []
    if q.qtype != "MULT" and not grouped:
        for c in q.choices:
            if q.gqid in forced and c.value not in forced[q.gqid]:
                continue
            ri, tgt = xml_route(q, (c.value,))
            out.append({"seg": f"{q.gqid}={c.value}", "label": c.text, "items": [],
                        "rule": route_text(t, q, q.routes[ri]) if ri is not None else "no rule matches",
                        "ri": ri, "target": tgt,
                        "anchors": [f"C:{q.gqid}={c.value}"] + ([f"A:{q.gqid}:{ri}"] if ri is not None else []),
                        "match": ("v", c.value)})
        return out
    combos = [ch for ch in _answers_for(q)
              if q.gqid not in forced or set(ch) <= set(forced[q.gqid])]
    by_route: dict = {}
    for ch in combos:
        ri, tgt = xml_route(q, ch)
        by_route.setdefault(ri, (tgt, []))[1].append(ch)
    for ri in sorted(by_route, key=lambda r: (r is None, r)):
        tgt, chs = by_route[ri]
        if ri is None:
            label, rule = "Any other answer", "no rule matches"
        else:
            label = rule = route_text(t, q, q.routes[ri])
        items = []
        if q.qtype != "MULT":
            items = [choice_text(t, q.gqid, ch[0]) for ch in chs]
            label = "Any of these" if len(items) > 1 else items[0]
        vals = sorted({v for ch in chs for v in ch}, key=lambda v: [c.value for c in q.choices].index(v))
        out.append({"seg": f"{q.gqid}#{'x' if ri is None else ri}", "label": label, "items": items, "rule": rule,
                    "ri": ri, "target": tgt,
                    "anchors": ([f"A:{q.gqid}:{ri}"] if ri is not None else [])
                               + ([f"C:{q.gqid}={v}" for v in vals] if q.qtype != "MULT" else []),
                    "match": ("r", ri)})
    return out


def _count_leaves(t: Trace, g: str, forced: dict, grouped: bool, seen: frozenset, cap: int) -> int:
    q = t.xml.questions.get(g)
    if q is None or g in seen:
        return 1
    n = 0
    for b in _branches(t, q, forced, grouped):
        n += _count_leaves(t, b["target"][2:], forced, grouped, seen | {g}, cap) if b["target"].startswith("Q:") else 1
        if n > cap:
            return n
    return n


def _matches(step, b) -> bool:
    g, chosen, ri = step
    kind, val = b["match"]
    return chosen == (val,) if kind == "v" else ri == val


def build_model(t: Trace) -> dict:
    """Starting points with their XML decision trees, plus what the browser needs to walk them."""
    sps = starting_points(t)
    for sp in sps:
        sp["grouped"] = _count_leaves(t, t.xml.start, sp["forced"], False, frozenset(), MAX_LEAVES) > MAX_LEAVES
        sp["leaves"] = []
        sp["tree"] = _tree(t, sp, t.xml.start, [], [], frozenset())
        sp["met"] = sum(1 for lf in sp["leaves"] if lf["met"])
        codes = {c for lf in sp["leaves"] if lf["met"] for c in lf["codes"]}
        sp["codes"] = sorted(codes)
    return {"startingPoints": sps}


def _tree(t: Trace, sp: dict, g: str, segs: list[str], path: list[dict], seen: frozenset) -> dict:
    q = t.xml.questions[g]
    stem, hint = split_title(q.title)
    node = {"gqid": g, "title": stem, "hint": hint, "forced": g in sp["forced"], "branches": []}
    for b in _branches(t, q, sp["forced"], sp["grouped"]):
        b = dict(b)
        p2, s2 = path + [b], segs + [b["seg"]]
        tgt = b["target"]
        if tgt.startswith("Q:") and tgt[2:] in t.xml.questions and tgt[2:] not in seen:
            b["child"] = _tree(t, sp, tgt[2:], s2, p2, seen | {g})
        else:
            b["leaf"] = _leaf(t, sp, tgt, s2, p2)
        node["branches"].append(b)
    return node


def _leaf(t: Trace, sp: dict, tgt: str, segs: list[str], path: list[dict]) -> dict:
    scen = [s for s in t.scenarios if len(s.steps) == len(path) and all(_matches(st, b) for st, b in zip(s.steps, path))]
    rec = t.xml.recs.get(tgt[2:]) if tgt.startswith("R:") else None
    leaf = {"key": f"{sp['id']}:{'/'.join(segs)}", "target": tgt, "met": bool(rec and rec.met),
            "codes": [c[0] for c in rec.codes] if rec and rec.met else [],
            "name": rec.name if rec else ("loops back to an earlier question" if tgt.startswith("Q:") else "no rule matches"),
            "paths": len(scen), "agree": sum(1 for s in scen if s.agree)}
    sp["leaves"].append(leaf)
    return leaf


def client_model(t: Trace, model: dict) -> dict:
    """Everything the walkthrough needs in the browser."""
    questions = {}
    for q in t.xml.questions.values():
        stem, hint = split_title(q.title)
        questions[q.gqid] = {
            "title": stem, "hint": hint, "type": q.qtype,
            "choices": [{"v": c.value, "t": c.text, "x": c.exclusive} for c in q.choices],
            "routes": [{"i": r.index, "conds": [[c.op, c.value] for c in r.conditions],
                        "target": ("Q:" if r.result_type == "QUES" else "R:") + r.target, "text": route_text(t, q, r)}
                       for r in q.routes],
            "notes": {v: t.xml.notes.get(cid, "") for v, cid in q.notes},
        }
    targets = {"STOP": target_text(t, "STOP")}
    targets.update({f"Q:{g}": target_text(t, f"Q:{g}") for g in t.xml.questions})
    targets.update({f"R:{g}": target_text(t, f"R:{g}") for g in t.xml.recs})
    recs = {g: {"met": r.met, "name": r.name, "codes": [c[0] for c in r.codes]} for g, r in t.xml.recs.items()}
    roots = [{"expr": to_expr(t, rid), "codes": t.json.nodes[rid].approves_codes}
             for rid in t.json.roots.values() if rid in t.json.nodes]
    sps = [{k: v for k, v in sp.items() if k != "tree"} for sp in model["startingPoints"]]
    return {"startingPoints": sps, "questions": questions, "targets": targets, "recs": recs, "jsonRoots": roots,
            "start": t.xml.start, "anchors": {a.id: a.pdf for a in t.anchors.values() if a.pdf},
            "subset": t.xml.subset_cid}


# --------------------------------------------------------------------------- tree HTML


def _leaf_html(t: Trace, lf: dict) -> str:
    if lf["met"]:
        head = f'{icon("verified")}<b>Criteria met</b><span class="lsub">approves {E(", ".join(lf["codes"]))}</span>'
        cls = "met"
    elif lf["target"].startswith("R:"):
        head = f'{icon("do_not_disturb_on")}<b>Criteria not met</b><span class="lsub">{E(_trunc(lf["name"], 70))}</span>'
        cls = "notmet"
    else:
        head = f'{icon("pan_tool")}<b>Stops</b><span class="lsub">{E(lf["name"])}</span>'
        cls = "stop"
    if lf["paths"]:
        ok = lf["agree"] == lf["paths"]
        js = (f'<span class="xn {"ok" if ok else "bad"}" title="These answers were also run through the JSON logic">'
              f'{icon("done_all" if ok else "error")}JSON {"agrees" if ok else f"differs on {lf["paths"] - lf["agree"]}"}'
              f'{f" · {lf["paths"]} answer combinations" if lf["paths"] > 1 else ""}</span>')
    else:
        js = ""
    anchors = lf["target"] if lf["target"].startswith("R:") else ""
    return (f'<div class="trow leaf {cls}" data-leaf="{E(lf["key"])}" data-anchors="{E(anchors)}">{head}{js}'
            f'{icon("check_circle", "walked-ic")}</div>')


def _node_html(t: Trace, node: dict, depth: int) -> str:
    rows = []
    for b in node["branches"]:
        items = ('<ul class="bitems">' + "".join(f"<li>{E(i)}</li>" for i in b["items"]) + "</ul>") if b["items"] else ""
        rule = f'<span class="rule">XML rule: {E(b["rule"])}</span>' if b["rule"] != b["label"] else ""
        inner = _node_html(t, b["child"], depth + 1) if "child" in b else _leaf_html(t, b["leaf"])
        rows.append(
            f'<li><div class="trow ans" data-anchors="{E(" ".join(b["anchors"]))}">{icon("subdirectory_arrow_right", "arr")}'
            f'<div class="alab"><span class="a-t">{E(b["label"])}</span>{items}{rule}</div></div>'
            f'<ul class="tr">{inner if "child" in b else "<li>" + inner + "</li>"}</ul></li>'
        )
    tag = '<span class="forced">starting point</span>' if node["forced"] else ""
    return (f'<li><details open><summary class="trow q" data-anchors="Q:{node["gqid"]}">'
            f'{icon("expand_more", "chev")}<span class="qdot">{depth + 1}</span>'
            f'<div class="qt"><span class="gq">GQID {node["gqid"]}</span>{E(node["title"])}'
            f'{f"<span class=hint>{E(node["hint"].lower())}</span>" if node["hint"] else ""}{tag}</div></summary>'
            f'<ul class="tr">{"".join(rows)}</ul></details></li>')


def tree_html(t: Trace, model: dict) -> str:
    out = []
    for sp in model["startingPoints"]:
        i = sp["id"]
        codes = "".join(f'<span class="code-chip">{E(c)}</span>' for c in sp["codes"])
        n = len(sp["leaves"])
        summary = (f'{n} outcome{"s" if n != 1 else ""} · {sp["met"]} criteria met'
                   + (f' · approves {codes}' if codes else ""))
        anchors = f'C:{sp["gqid"]}={sp["value"]}' if sp.get("value") else ""
        out.append(
            f'<details class="sp"><summary class="sp-row trow" data-anchors="{anchors}">'
            f'{icon("expand_more", "chev")}<span class="spn">{i + 1}</span>'
            f'<div class="sp-txt"><div class="t1">{E(sp["title"])}</div><div class="t2">{E(sp["sub"])}</div>'
            f'<div class="t2">{summary}</div></div>'
            f'<span class="walked-count" data-sp="{i}"></span></summary>'
            f'<ul class="tr">{_node_html(t, sp["tree"], 0)}</ul></details>'
        )
    return ('<div class="ptree"><div class="ptools"><button data-act="tree-open">Expand all</button>'
            '<button data-act="tree-close">Collapse all</button><span class="ptools-note">'
            f'Built from the XML routing. {icon("check_circle", "walked-ic")} marks outcomes you have reached in the '
            'walkthrough · <a data-act="reset-walked">reset</a></span></div>' + "".join(out) + "</div>")


# --------------------------------------------------------------------------- graph


def graph_svg(t: Trace) -> tuple[str, dict]:
    """A left-to-right layered drawing of the JSON logic. Returns the SVG and the adjacency for the client."""
    j = t.json
    kids = {nid: [c for c in dict.fromkeys(n.children) if c in j.nodes] for nid, n in j.nodes.items()}
    roots = [r for r in j.roots.values() if r in j.nodes]

    state: dict[str, int] = {}
    post: list[str] = []
    first: list[str] = []

    def dfs(n):
        state[n] = 1
        first.append(n)
        for c in kids[n]:
            if c not in state:
                dfs(c)
        state[n] = 2
        post.append(n)

    for r in roots:
        if r not in state:
            dfs(r)
    topo = post[::-1]
    pos = {n: i for i, n in enumerate(topo)}
    edges = [(n, c) for n in topo for c in kids[n] if pos.get(c, -1) > pos[n]]
    layer = {n: 0 for n in topo}
    for n in topo:
        for c in kids[n]:
            if pos.get(c, -1) > pos[n]:
                layer[c] = max(layer[c], layer[n] + 1)
    parents, children = defaultdict(list), defaultdict(list)
    for a, b in edges:
        parents[b].append(a)
        children[a].append(b)
    rank = {n: i for i, n in enumerate(first)}
    layers: dict[int, list[str]] = defaultdict(list)
    for n in first:
        layers[layer[n]].append(n)
    nl = max(layers) if layers else 0

    gap = 46
    y: dict[str, float] = {}

    def place(ns, desired):
        ns = sorted(ns, key=lambda n: (desired[n], rank[n]))
        out, prev = [], -1e9
        for n in ns:
            v = max(desired[n], prev + gap)
            out.append(v)
            prev = v
        shift = (sum(desired[n] for n in ns) - sum(out)) / len(ns)
        for n, v in zip(ns, out):
            y[n] = v + shift

    for i, n in enumerate(layers[0]):
        y[n] = i * gap * 2
    for _ in range(3):
        for lv in range(1, nl + 1):
            place(layers[lv], {n: sum(y[p] for p in parents[n]) / len(parents[n]) if parents[n] else y.get(n, 0)
                               for n in layers[lv]})
        for lv in range(nl - 1, -1, -1):
            place(layers[lv], {n: sum(y[c] for c in children[n]) / len(children[n]) if children[n] else y[n]
                               for n in layers[lv]})
    lo = min(y.values()) if y else 0
    col = 270
    xy = {n: (90 + layer[n] * col, y[n] - lo + 40) for n in topo}
    width = 90 + nl * col + 330
    height = (max(v for _, v in xy.values()) + 50) if xy else 100

    depth = xml_depth(t)
    gq_order = sorted({n.clause[0] for n in j.nodes.values() if n.kind == "criterion" and n.clause},
                      key=lambda g: (depth.get(g, 999), g))
    colour = {g: PALETTE[i % len(PALETTE)] for i, g in enumerate(gq_order)}

    def half(n):
        nd = j.nodes[n]
        if nd.approves_codes:
            return 62
        return 16 if nd.kind == "criterion" else 28

    svg_e = []
    for a, b in edges:
        (x1, y1), (x2, y2) = xy[a], xy[b]
        x1 += half(a)
        x2 -= half(b)
        dx = max(30, (x2 - x1) * 0.5)
        na = j.nodes[a]
        cls = "e-root" if na.approves_codes else f"e-{_op(na).lower()}"
        svg_e.append(f'<path class="ge {cls}" data-from="{E(a)}" data-to="{E(b)}" '
                     f'd="M{x1:.1f},{y1:.1f} C{x1 + dx:.1f},{y1:.1f} {x2 - dx:.1f},{y2:.1f} {x2:.1f},{y2:.1f}"/>')

    def trunc(s, k):
        return s if len(s) <= k else s[:k - 1] + "…"

    svg_n = []
    for n in topo:
        nd = j.nodes[n]
        x0, y0 = xy[n]
        anchors = " ".join(t.node_primary.get(n, []))
        if nd.kind == "criterion" and nd.clause:
            g, v = nd.clause
            q = t.xml.questions.get(g)
            ctext = choice_text(t, g, v)
            tip = f"GQID {g} · {split_title(q.title)[0] if q else '?'}\n→ {ctext}"
            body = (f'<circle r="16" fill="{colour.get(g, "#64748b")}"/>'
                    f'<text class="gc" y="-1">{E(g)}</text><text class="gv" y="9">{E(v)}</text>'
                    f'<text class="gl" x="22" y="4">{E(trunc(ctext, 40))}</text>')
            kind = "crit"
        elif nd.approves_codes:
            tip = f"Criteria met · approves {', '.join(nd.approves_codes)}"
            body = (f'<rect x="-62" y="-20" width="124" height="40" rx="12"/>'
                    f'<text class="gop" y="-3">APPROVE</text><text class="gsub" y="11">{E(trunc(", ".join(nd.approves_codes), 22))}</text>')
            kind = "root"
        else:
            op = _op(nd)
            word = {"NONE": "NOT", "ATLEAST": f"≥{nd.min_true or 1}"}.get(op, op)
            label = "More choices" if nd.more_choices else (split_title(nd.label)[0] if nd.label else "")
            tip = f"{word} gate · {short_id(n)}" + (f"\n{label}" if label else "") + f"\n{len(nd.children)} parts"
            body = (f'<rect x="-28" y="-12" width="56" height="24" rx="7"/><text class="gop" y="4">{E(word)}</text>'
                    + (f'<text class="gsub2" y="25">{E(trunc(label, 34))}</text>' if label else ""))
            kind = f"gate {op.lower()}{' more' if nd.more_choices else ''}"
        svg_n.append(f'<g class="gn {kind}" data-node="{E(n)}" data-anchors="{E(anchors)}" '
                     f'transform="translate({x0:.1f},{y0:.1f})"><title>{E(tip)}</title>{body}</g>')

    legend = "".join(
        f'<span><i class="lg-dot" style="background:{colour[g]}"></i>{E(g)}</span>' for g in gq_order)
    svg = (f'<div class="graph-wrap"><svg id="pw-svg" data-w="{width:.0f}" data-h="{height:.0f}" '
           f'xmlns="http://www.w3.org/2000/svg"><g id="pw-vp">{"".join(svg_e)}{"".join(svg_n)}</g></svg>'
           f'<div class="g-tools"><button data-act="g-in" title="Zoom in">{icon("add")}</button>'
           f'<button data-act="g-out" title="Zoom out">{icon("remove")}</button>'
           f'<button data-act="g-fit" title="Fit">{icon("fit_screen")}</button></div>'
           f'<div class="g-legend"><span class="lg-t">Questions (GQID)</span>{legend}'
           f'<span class="lg-sep"></span><span><i class="lg-box and"></i>AND</span><span><i class="lg-box or"></i>OR</span>'
           f'<span><i class="lg-box none"></i>NOT</span><span><i class="lg-box root"></i>approve</span></div>'
           f'<div class="g-info" id="pw-ginfo">Click a circle or a gate to see what it checks and where it is in the PDF. '
           f'Drag to pan, scroll to zoom.</div></div>')
    adj = {n: children[n] for n in topo}
    return svg, adj
