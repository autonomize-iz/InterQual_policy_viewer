"""Trace engine: links an InterQual XML subset to its Decide JSON and its PDF rendering.

The XML is the source of truth. Everything is keyed by *anchors*:

    Q:<gqid>            a question (its <Question> routing block and its <QuestionDef>)
    C:<gqid>=<value>    one answer choice of a question
    A:<gqid>:<n>        the n-th routing rule (GO action) of a question
    N:<note cid>        a note (its <NoteDef> and every place that attaches it)
    R:<grid>            a recommendation (outcome) and its codes
    CODES               the codes declared on the criteria subset

Each anchor knows its XML line ranges and its PDF regions. JSON nodes are mapped
onto anchors through their ``clause_id`` citations (``...:<gqid>=<value>``).
"""
from __future__ import annotations

import html
import itertools
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

CCU_NS = "{http://mckesson/mhs/ccu}"


def norm(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("​", "")).strip()


def strip_tags(text: str | None) -> str:
    text = re.sub(r"<li[^>]*>", " • ", text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return norm(html.unescape(text))


# --------------------------------------------------------------------------- XML


@dataclass
class Choice:
    value: str
    text: str
    exclusive: bool


@dataclass
class Condition:
    op: str
    value: str


@dataclass
class Route:
    index: int
    action_id: str
    conditions: list[Condition]
    result_type: str  # QUES | TRT
    target: str  # gqid or grid

    def describe(self) -> str:
        parts = []
        for c in self.conditions:
            parts.append(OP_TEXT.get(c.op, "{op} {v}").format(op=c.op, v=c.value.replace(",", ", ")))
        return " and ".join(parts) or "always"


OP_TEXT = {
    "EQ": "answer is {v}",
    "IN": "answer is one of {v}",
    "NE": "answer is not {v}",
    "CHOICE": "{v} chosen",
    "NOTCHOICE": "{v} not chosen",
    "NUMCHOICEGE": "{v} or more chosen",
    "NUMCHOICEGT": "more than {v} chosen",
    "NUMCHOICELE": "{v} or fewer chosen",
    "NUMCHOICELT": "fewer than {v} chosen",
    "NUMCHOICEEQ": "exactly {v} chosen",
    "NUMCHOICENE": "not exactly {v} chosen",
}


@dataclass
class Question:
    gqid: str
    qn: str
    cid: str
    title: str
    qtype: str  # RADIO | MULT
    choices: list[Choice]
    routes: list[Route]
    notes: list[tuple[str, str]]  # (choice value, note cid)

    def choice(self, value: str) -> Choice | None:
        return next((c for c in self.choices if c.value == value), None)


@dataclass
class Recommendation:
    grid: str
    cid: str
    name: str
    edns: bool  # "Y" = criteria not met
    codes: list[tuple[str, str, str]]  # (code, description, type)

    @property
    def met(self) -> bool:
        return not self.edns


@dataclass
class Anchor:
    id: str
    kind: str
    label: str
    xml: list[tuple[int, int]] = field(default_factory=list)  # 1-based inclusive line ranges
    pdf: list[str] = field(default_factory=list)  # PDF region ids


@dataclass
class XmlPolicy:
    path: Path
    text: str
    subset_cid: str
    title: str
    release: str
    subset_version: str
    cpt: list[str]
    hcpcs: list[str]
    questions: dict[str, Question]
    start: str
    recs: dict[str, Recommendation]
    notes: dict[str, str]
    subset_notes: list[str]


def load_xml(path: Path) -> XmlPolicy:
    raw = path.read_text(encoding="utf-8")
    outer = ET.fromstring(raw.encode("utf-8"))
    module = outer.find(f".//{CCU_NS}module")
    inner_src = module.text if module is not None and module.text and module.text.strip() else raw
    root = ET.fromstring(inner_src.strip().encode("utf-8"))
    subset_meta = outer.find(f".//{CCU_NS}subset")
    cs = root.find("CriteriaSubset")

    qdefs = {qd.get("QuestionCID"): qd for qd in root.iter("QuestionDef")}
    notes = {nd.get("NoteCID"): strip_tags(nd.findtext("NoteText")) for nd in root.iter("NoteDef")}

    subset_notes = []
    for act in cs.findall("Actions/Action"):
        for res in act.findall("Result"):
            if res.get("NoteCID"):
                subset_notes.append(res.get("NoteCID"))

    questions: dict[str, Question] = {}
    for qel in cs.iter("Question"):
        qd = qdefs.get(qel.get("QuestionCID"))
        choices = [
            Choice(c.get("InternalValue"), norm(html.unescape(c.get("ExternalText", ""))), c.get("Exclusive") == "Y")
            for c in (qd.iter("Choice") if qd is not None else [])
        ]
        routes, qnotes = [], []
        for act in qel.findall("Actions/Action"):
            if act.get("ActionType") == "NOTE":
                for res in act.findall("Result"):
                    qnotes.append((res.get("ChoiceInternalValue"), res.get("NoteCID")))
                continue
            if act.get("EvalWhen") != "GO":
                continue
            res = act.find("Result")
            target = res.get("GQID") if res.get("ResultType") == "QUES" else res.get("GRID")
            routes.append(Route(
                index=len(routes),
                action_id=act.get("ID"),
                conditions=[Condition(c.get("Operator"), c.get("ConstantValue")) for c in act.findall("Condition")],
                result_type=res.get("ResultType"),
                target=target,
            ))
        questions[qel.get("GQID")] = Question(
            gqid=qel.get("GQID"), qn=qel.get("QN"), cid=qel.get("QuestionCID"),
            title=norm(qd.get("Title")) if qd is not None else "?",
            qtype=qd.get("QuestionType") if qd is not None else "RADIO",
            choices=choices, routes=routes, notes=qnotes,
        )

    rdefs = {rd.get("RecommendationCID"): rd for rd in root.iter("RecommendationDef")}
    recs = {}
    for rel in cs.iter("Recommendation"):
        rd = rdefs.get(rel.get("RecommendationCID"))
        recs[rel.get("GRID")] = Recommendation(
            grid=rel.get("GRID"), cid=rel.get("RecommendationCID"),
            name=norm(rd.findtext("Description") or rd.get("Name")) if rd is not None else "?",
            edns=rd is not None and rd.get("EDNS") == "Y",
            codes=[(c.get("ID"), c.get("Desc"), c.get("Type")) for c in (rd.iter("Code") if rd is not None else [])],
        )

    def split(v):
        return [x for x in (v or "").split(",") if x]

    return XmlPolicy(
        path=path, text=raw,
        subset_cid=cs.get("ID"),
        title=norm(cs.get("Desc")),
        release=(subset_meta.get("version") if subset_meta is not None else root.get("VersionCID")) or "",
        subset_version=(subset_meta.get("subsetVersionCID") if subset_meta is not None else root.get("SubsetVersionCID")) or "",
        cpt=split(cs.get("CPTCodes")), hcpcs=split(cs.get("HCPCCodes")),
        questions=questions,
        start=next(iter(questions)),
        recs=recs, notes=notes, subset_notes=subset_notes,
    )


def _block_end(lines: list[str], i: int, tag: str) -> int:
    """Index of the line closing the element <tag> that opens on line i (0-based)."""
    if re.search(rf"<{tag}\b[^>]*/>\s*$", lines[i]):
        return i
    depth = 0
    for j in range(i, len(lines)):
        depth += len(re.findall(rf"<{tag}\b(?![^>]*/>)", lines[j]))
        depth -= lines[j].count(f"</{tag}>")
        if depth <= 0:
            return j
    return i


def _find(lines, pattern, lo=0, hi=None):
    hi = len(lines) if hi is None else hi
    rx = re.compile(pattern)
    for i in range(lo, hi):
        if rx.search(lines[i]):
            return i
    return None


def xml_anchors(x: XmlPolicy) -> dict[str, Anchor]:
    lines = x.text.splitlines()
    anchors: dict[str, Anchor] = {}

    def add(aid, kind, label, rng):
        a = anchors.setdefault(aid, Anchor(aid, kind, label))
        if rng is not None:
            a.xml.append((rng[0] + 1, rng[1] + 1))
        return a

    cs = _find(lines, r"<CriteriaSubset\b")
    add("CODES", "codes", "Codes on the criteria subset", (cs, cs) if cs is not None else None)
    for cid in x.subset_notes:
        a = add(f"N:{cid}", "note", "Policy note", None)
        i = _find(lines, rf'NoteCID="{cid}"', 0, _find(lines, r"<Sections>") or len(lines))
        if i is not None:
            a.xml.append((i + 1, i + 1))

    for q in x.questions.values():
        qa = add(f"Q:{q.gqid}", "question", f"GQID {q.gqid}: {q.title}", None)
        qs = _find(lines, rf'<Question GQID="{q.gqid}"')
        if qs is not None:
            qe = _block_end(lines, qs, "Question")
            qa.xml.append((qs + 1, qe + 1))
            # routing rules, in order
            pos, n = qs, 0
            while True:
                ai = _find(lines, r"<Action\b", pos + 1, qe)
                if ai is None:
                    break
                ae = _block_end(lines, ai, "Action")
                if 'EvalWhen="GO"' in lines[ai]:
                    r = q.routes[n] if n < len(q.routes) else None
                    add(f"A:{q.gqid}:{n}", "route", f"GQID {q.gqid} rule: {r.describe() if r else '?'}", (ai, ae))
                    n += 1
                else:
                    for k in range(ai, ae + 1):
                        m = re.search(r'ChoiceInternalValue="(\w+)" NoteCID="([\w-]+)"', lines[k])
                        if m:
                            add(f"N:{m.group(2)}", "note", "Note", (k, k))
                pos = ae
        ds = _find(lines, rf'<QuestionDef\b[^>]*QuestionCID="{q.cid}"')
        if ds is not None:
            de = _block_end(lines, ds, "QuestionDef")
            qa.xml.append((ds + 1, de + 1))
            for c in q.choices:
                ci = _find(lines, rf'<Choice\b[^>]*InternalValue="{c.value}"', ds, de + 1)
                add(f"C:{q.gqid}={c.value}", "choice", f"GQID {q.gqid} choice {c.value}: {c.text}",
                    (ci, ci) if ci is not None else None)

    for cid in x.notes:
        i = _find(lines, rf'<NoteDef\b[^>]*NoteCID="{cid}"')
        if i is not None:
            add(f"N:{cid}", "note", "Note", (i, _block_end(lines, i, "NoteDef")))

    for a in anchors.values():
        if a.kind == "note":
            txt = x.notes.get(a.id[2:], "")
            a.label = f"Note: {txt[:70]}{'…' if len(txt) > 70 else ''}"
    for r in x.recs.values():
        ra = add(f"R:{r.grid}", "outcome", f"{'Criteria met' if r.met else 'Criteria not met'}: {r.name}", None)
        i = _find(lines, rf'<Recommendation\b[^>]*GRID="{r.grid}"')
        if i is not None:
            ra.xml.append((i + 1, _block_end(lines, i, "Recommendation") + 1))
        i = _find(lines, rf'<RecommendationDef\b[^>]*RecommendationCID="{r.cid}"')
        if i is not None:
            ra.xml.append((i + 1, _block_end(lines, i, "RecommendationDef") + 1))
    return anchors


# --------------------------------------------------------------------------- PDF


@dataclass
class PdfRegion:
    id: str
    anchor: str
    page: int
    rect: list[float]
    text: str


@dataclass
class PdfDoc:
    path: Path
    pages: list[tuple[float, float]]  # (width, height) in points
    regions: dict[str, PdfRegion]


BULLETS = {"●", "○", "■", "▪", "•", ""}


def load_pdf(path: Path, x: XmlPolicy) -> PdfDoc:
    import pymupdf

    doc = pymupdf.open(path)
    pages = [(p.rect.width, p.rect.height) for p in doc]
    items: list[dict] = []  # each: anchor, lines[(page, bbox, text)]
    cur: dict | None = None
    q: Question | None = None
    route_n = 0
    in_recs = False
    rec_order = list(x.recs)
    last_choice = None
    subset_note_iter = iter(x.subset_notes)

    def start(anchor):
        nonlocal cur
        cur = {"anchor": anchor, "lines": []}
        items.append(cur)

    for p in doc:
        for b in p.get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                t = norm("".join(s["text"] for s in ln["spans"]))
                if t in BULLETS:
                    continue
                bold = bool(ln["spans"][0]["flags"] & 16)
                x0 = ln["bbox"][0]
                entry = (p.number, list(ln["bbox"]), t)
                m = re.match(r"GQID (\d+)\b", t)
                if m and m.group(1) in x.questions:
                    q, route_n, last_choice, in_recs = x.questions[m.group(1)], 0, None, False
                    start(f"Q:{q.gqid}")
                elif t == "Recommendations" and bold:
                    in_recs, q, cur = True, None, None
                elif in_recs and re.match(r"Criteria (not )?met", t):
                    start(f"R:{rec_order.pop(0)}" if rec_order else "R:?")
                elif t.startswith("Note:"):
                    cid = None
                    if q is None:
                        cid = next(subset_note_iter, None)
                    elif last_choice is not None:
                        cid = next((n for v, n in q.notes if v == last_choice), None)
                    start(f"N:{cid}" if cid else "N:?")
                elif q is not None and "→" in t:
                    start(f"A:{q.gqid}:{route_n}")
                    route_n += 1
                elif q is not None and (cm := re.match(r"(\w+): ", t)) and q.choice(cm.group(1)) and route_n == 0:
                    last_choice = cm.group(1)
                    start(f"C:{q.gqid}={last_choice}")
                elif bold or x0 < 100:
                    cur = None  # section heading or page text: not part of any item
                    if bold and not m:
                        q = None
                    continue
                if cur is not None:
                    cur["lines"].append(entry)

    regions: dict[str, PdfRegion] = {}
    for it in items:
        by_page: dict[int, list] = {}
        for pg, bbox, t in it["lines"]:
            by_page.setdefault(pg, []).append((bbox, t))
        for pg, lst in by_page.items():
            rid = f"p{len(regions)}"
            rect = [min(b[0] for b, _ in lst) - 22, min(b[1] for b, _ in lst) - 1.5,
                    max(b[2] for b, _ in lst) + 3, max(b[3] for b, _ in lst) + 1.5]
            regions[rid] = PdfRegion(rid, it["anchor"], pg, rect, " ".join(t for _, t in lst))
    return PdfDoc(path, pages, regions)


def render_pdf_pages(path: Path, out_dir: Path, zoom: float = 2.0) -> list[Path]:
    import pymupdf

    out_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for p in pymupdf.open(path):
        f = out_dir / f"page{p.number + 1}.png"
        p.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(f)
        files.append(f)
    return files


# --------------------------------------------------------------------------- JSON


@dataclass
class JsonNode:
    id: str
    kind: str  # criterion | gate
    op: str | None
    label: str | None
    question: str | None
    children: list[str]
    clause: tuple[str, str] | None  # (gqid, value)
    clause_subset: str | None
    one_of: str | None
    guidance: list[str]
    guidance_notes: list[tuple[str, str]]
    more_choices: str | None
    approves_codes: list[str]
    min_true: int | None
    raw: dict


@dataclass
class JsonPolicy:
    path: Path
    raw: dict
    qset: dict
    header: dict
    nodes: dict[str, JsonNode]
    roots: dict[str, str]
    met: list[dict]
    not_met: list[dict]


def _find_qset(obj):
    if isinstance(obj, dict):
        if "qset" in obj and isinstance(obj["qset"], dict) and "nodes" in obj["qset"]:
            return obj["qset"]
        if "nodes" in obj and "roots" in obj:
            return obj
        for v in obj.values():
            r = _find_qset(v)
            if r:
                return r
    return None


def load_json(path: Path) -> JsonPolicy:
    raw = json.loads(path.read_text(encoding="utf-8"))
    qset = _find_qset(raw)
    if qset is None:
        raise ValueError("No question set (qset with nodes/roots) found in the JSON file")
    nodes = {}
    for nid, n in qset["nodes"].items():
        clause, subset = None, None
        for c in n.get("citations") or []:
            m = re.search(r":([0-9a-f-]{36}):(\w+)=(\w+)$", c.get("clause_id") or "")
            if m:
                subset, clause = m.group(1), (m.group(2), m.group(3))
                break
        nodes[nid] = JsonNode(
            id=nid, kind=n.get("kind"), op=n.get("op"), label=n.get("label"), question=n.get("question"),
            children=list(n.get("children") or []), clause=clause, clause_subset=subset,
            one_of=n.get("one_of"), guidance=list(n.get("guidance") or []),
            guidance_notes=[(g.get("choice_value"), g.get("note_cid")) for g in n.get("guidance_notes") or []],
            more_choices=n.get("more_choices"), approves_codes=list(n.get("approves_codes") or []),
            min_true=n.get("min_true"), raw=n,
        )
    header = qset.get("header") or {}
    outcomes = header.get("outcomes") or {}
    return JsonPolicy(path, raw, qset, header, nodes, dict(qset.get("roots") or {}),
                      list(outcomes.get("met") or []), list(outcomes.get("not_met") or []))


def short_id(nid: str) -> str:
    return nid.rsplit(".", 1)[-1]


# --------------------------------------------------------------------------- simulation


@dataclass
class Scenario:
    id: int
    steps: list[tuple[str, tuple[str, ...], int | None]]  # (gqid, chosen values, route index)
    xml_outcome: str  # "R:<grid>" or "STOP"
    xml_codes: list[str]
    json_codes: list[str]
    json_true: set[str]

    @property
    def agree(self) -> bool:
        return sorted(self.xml_codes) == sorted(self.json_codes)

    @property
    def answers(self) -> dict[str, set[str]]:
        return {g: set(v) for g, v, _ in self.steps}


def _answers_for(q: Question):
    if q.qtype == "MULT":
        normal = [c.value for c in q.choices if not c.exclusive]
        for r in range(1, len(normal) + 1):
            yield from itertools.combinations(normal, r)
        for c in q.choices:
            if c.exclusive:
                yield (c.value,)
    else:
        for c in q.choices:
            yield (c.value,)


def _cond_holds(c: Condition, chosen: tuple[str, ...]) -> bool:
    vals = c.value.split(",")
    n = len(chosen)
    op = c.op
    if op == "EQ":
        return len(chosen) == 1 and chosen[0] == c.value
    if op == "NE":
        return not (len(chosen) == 1 and chosen[0] == c.value)
    if op == "IN":
        return len(chosen) == 1 and chosen[0] in vals
    if op == "CHOICE":
        return all(v in chosen for v in vals)
    if op == "NOTCHOICE":
        return not any(v in chosen for v in vals)
    k = int(c.value) if c.value.isdigit() else 0
    return {
        "NUMCHOICEGE": n >= k, "NUMCHOICEGT": n > k, "NUMCHOICELE": n <= k,
        "NUMCHOICELT": n < k, "NUMCHOICEEQ": n == k, "NUMCHOICENE": n != k,
    }.get(op, False)


def json_eval(j: JsonPolicy, answers: dict[str, set[str]]) -> set[str]:
    """Return the ids of every JSON node that evaluates true for these answers."""
    memo: dict[str, bool] = {}

    def ev(nid: str) -> bool:
        if nid in memo:
            return memo[nid]
        n = j.nodes.get(nid)
        if n is None:
            val = False
        elif n.kind == "criterion":
            val = bool(n.clause and n.clause[1] in answers.get(n.clause[0], ()))
        else:
            vals = [ev(c) for c in n.children]
            op = (n.op or "AND").upper()
            if op == "AND":
                val = all(vals)
            elif op == "OR":
                val = any(vals)
            elif op in ("NONE", "NOT", "NOR"):
                val = not any(vals)
            elif op in ("ATLEAST", "AT_LEAST", "MIN"):
                val = sum(vals) >= (n.min_true or 1)
            else:
                val = all(vals)
        memo[nid] = val
        return val

    for r in j.roots.values():
        ev(r)
    for nid in j.nodes:
        ev(nid)
    return {k for k, v in memo.items() if v}


def simulate(x: XmlPolicy, j: JsonPolicy, limit: int = 20000) -> list[Scenario]:
    out: list[Scenario] = []

    def walk(gqid: str, steps: list):
        if len(out) >= limit:
            return
        q = x.questions.get(gqid)
        if q is None or any(s[0] == gqid for s in steps):
            finish(steps, "STOP")
            return
        for chosen in _answers_for(q):
            route = next((r for r in q.routes if all(_cond_holds(c, chosen) for c in r.conditions)), None)
            st = steps + [(gqid, chosen, route.index if route else None)]
            if route is None:
                finish(st, "STOP")
            elif route.result_type == "QUES":
                walk(route.target, st)
            else:
                finish(st, f"R:{route.target}")

    def finish(steps, outcome):
        answers = {g: set(v) for g, v, _ in steps}
        true = json_eval(j, answers)
        json_codes = sorted({c for r in j.roots.values() if r in true for c in j.nodes[r].approves_codes})
        rec = x.recs.get(outcome[2:]) if outcome.startswith("R:") else None
        xml_codes = sorted(c[0] for c in rec.codes) if rec and rec.met else []
        out.append(Scenario(len(out), steps, outcome, xml_codes, json_codes, true))

    walk(x.start, [])
    return out


# --------------------------------------------------------------------------- the trace


@dataclass
class Check:
    level: str  # ok | warn | error | info
    title: str
    detail: str = ""
    anchors: list[str] = field(default_factory=list)
    nodes: list[str] = field(default_factory=list)


@dataclass
class Trace:
    xml: XmlPolicy
    json: JsonPolicy
    pdf: PdfDoc | None
    anchors: dict[str, Anchor]
    node_primary: dict[str, list[str]]
    node_context: dict[str, list[str]]
    anchor_nodes: dict[str, list[str]]
    node_checks: dict[str, list[Check]]
    checks: list[Check]
    scenarios: list[Scenario]
    coverage: list[dict]

    @property
    def disagreements(self) -> list[Scenario]:
        return [s for s in self.scenarios if not s.agree]


def build_trace(xml_path: Path, json_path: Path, pdf_path: Path | None) -> Trace:
    x = load_xml(xml_path)
    j = load_json(json_path)
    anchors = xml_anchors(x)
    pdf = load_pdf(pdf_path, x) if pdf_path else None
    if pdf:
        for r in pdf.regions.values():
            a = anchors.get(r.anchor)
            if a is None:
                a = anchors[r.anchor] = Anchor(r.anchor, "unmatched", f"PDF text with no XML match: {r.text[:60]}")
            a.pdf.append(r.id)

    # ---- JSON node -> anchors
    primary: dict[str, list[str]] = {}
    context: dict[str, list[str]] = {}
    node_checks: dict[str, list[Check]] = {}

    def criterion_anchors(n: JsonNode):
        g, v = n.clause
        q = x.questions.get(g)
        prim = [f"C:{g}={v}"]
        ctx = [f"Q:{g}"] + [f"N:{cid}" for _, cid in n.guidance_notes]
        if q and q.qtype != "MULT":
            ctx += [f"A:{g}:{r.index}" for r in q.routes
                    if any(c.op in ("EQ", "IN") and v in c.value.split(",") for c in r.conditions)]
        return prim, ctx

    def visit(nid: str, seen=()):
        if nid in primary:
            return primary[nid], context[nid]
        n = j.nodes.get(nid)
        prim, ctx = [], []
        if n is None:
            pass
        elif n.kind == "criterion" and n.clause:
            prim, ctx = criterion_anchors(n)
        else:
            negated = (n.op or "").upper() in ("NONE", "NOT", "NOR")
            for c in n.children:
                if c in seen:
                    continue
                p, cx = visit(c, seen + (nid,))
                if negated:
                    ctx += p + cx
                else:
                    prim += p
                    ctx += cx
            if n.more_choices:
                g = n.more_choices.rsplit(":", 1)[-1]
                q = x.questions.get(g)
                if q:
                    for r in q.routes:
                        for c in r.conditions:
                            if c.op == "CHOICE":
                                prim += [f"C:{g}={c.value}", f"A:{g}:{r.index}"]
            if n.approves_codes:
                for r in x.recs.values():
                    if r.met and {c[0] for c in r.codes} == set(n.approves_codes):
                        prim.append(f"R:{r.grid}")
                prim.append("CODES")
        prim = list(dict.fromkeys(a for a in prim if a in anchors))
        ctx = list(dict.fromkeys(a for a in ctx if a in anchors and a not in prim))
        primary[nid], context[nid] = prim, ctx
        return prim, ctx

    for nid in j.nodes:
        visit(nid)

    anchor_nodes: dict[str, list[str]] = {}
    for nid, n in j.nodes.items():
        if n.kind == "criterion":
            for a in primary[nid] + context[nid]:
                anchor_nodes.setdefault(a, []).append(nid)
        elif n.approves_codes or n.more_choices:
            for a in primary[nid]:
                if a.startswith(("R:", "CODES")) or (n.more_choices and a.startswith(("A:", "C:"))):
                    anchor_nodes.setdefault(a, []).append(nid)

    # ---- per-node checks
    for nid, n in j.nodes.items():
        cl: list[Check] = []
        if n.kind == "criterion":
            if not n.clause:
                cl.append(Check("error", "No XML citation", "This criterion has no clause_id pointing into the XML."))
            else:
                g, v = n.clause
                q = x.questions.get(g)
                c = q.choice(v) if q else None
                if n.clause_subset and n.clause_subset != x.subset_cid:
                    cl.append(Check("error", "Cites a different InterQual subset", n.clause_subset))
                if not q or not c:
                    cl.append(Check("error", "Citation not found in XML", f"GQID {g}, choice {v} does not exist."))
                else:
                    cl.append(Check("ok", "Citation found in XML", f"GQID {g} (QN {q.qn}), choice {v}"))
                    expected = f"{q.title} {c.text}?"
                    if norm(n.question) == norm(expected):
                        cl.append(Check("ok", "Wording matches the XML"))
                    else:
                        cl.append(Check("warn", "Wording differs from the XML",
                                        f"JSON: {n.question}\nXML:  {expected}"))
                    if q.qtype == "RADIO" and not n.one_of:
                        cl.append(Check("warn", "XML question is choose-one, but JSON has no one_of group"))
                    elif q.qtype == "MULT" and n.one_of:
                        cl.append(Check("warn", "XML question is choose-all, but JSON marks it one_of"))
                    else:
                        cl.append(Check("ok", f"Question type matches ({'choose one' if q.qtype == 'RADIO' else 'choose all that apply'})"))
                    xml_notes = [cid for cv, cid in q.notes if cv == v]
                    json_notes = [cid for _, cid in n.guidance_notes]
                    if sorted(xml_notes) != sorted(json_notes):
                        cl.append(Check("warn", "Notes differ from the XML",
                                        f"XML notes on this choice: {xml_notes or 'none'}; JSON: {json_notes or 'none'}"))
                    for text, cid in zip(n.guidance, json_notes):
                        if norm(text) != norm(x.notes.get(cid, "")):
                            cl.append(Check("warn", "Note text differs from the XML",
                                            f"JSON: {text}\nXML:  {x.notes.get(cid)}"))
                    if xml_notes and sorted(xml_notes) == sorted(json_notes):
                        cl.append(Check("ok", "Notes match the XML"))
                    if pdf is not None:
                        a = anchors.get(f"C:{g}={v}")
                        if a and a.pdf:
                            ptxt = re.sub(r"^\w+: ", "", pdf.regions[a.pdf[0]].text)
                            if norm(ptxt) == norm(c.text):
                                cl.append(Check("ok", "Found in the PDF with the same wording"))
                            else:
                                cl.append(Check("warn", "PDF wording differs", f"PDF: {ptxt}\nXML: {c.text}"))
                        else:
                            cl.append(Check("warn", "Not found in the PDF"))
        node_checks[nid] = cl

    # ---- scenarios
    scenarios = simulate(x, j)

    # ---- coverage of XML choices
    coverage = []
    for q in x.questions.values():
        for c in q.choices:
            aid = f"C:{q.gqid}={c.value}"
            cited = [nid for nid in anchor_nodes.get(aid, []) if j.nodes[nid].kind == "criterion"
                     and j.nodes[nid].clause == (q.gqid, c.value)]
            outcomes = {s.xml_outcome for s in scenarios if c.value in s.answers.get(q.gqid, ())}
            met_reachable = any(o.startswith("R:") and x.recs[o[2:]].met for o in outcomes if o[2:] in x.recs)
            if cited:
                status, why = "ok", "Cited by the JSON"
            elif c.exclusive and any(n.more_choices and n.more_choices.endswith(f":{q.gqid}") for n in j.nodes.values()):
                status, why = "ok", "Represented as a “More choices” gate"
            elif not met_reachable:
                status, why = "info", "Not in the JSON: in the XML this answer never leads to criteria met"
            else:
                status, why = "warn", "Not in the JSON, but in the XML it can lead to criteria met"
            pdf_found = bool(anchors.get(aid) and anchors[aid].pdf) if pdf else None
            coverage.append(dict(anchor=aid, gqid=q.gqid, qn=q.qn, value=c.value, question=q.title, choice=c.text,
                                 status=status, why=why, nodes=cited, pdf=pdf_found))

    # ---- policy-level checks
    checks: list[Check] = []
    lo = j.header.get("licensed_origin") or {}
    gid = j.qset.get("guideline_id") or j.header.get("policy_number") or ""
    if x.subset_cid in gid:
        checks.append(Check("ok", "Same InterQual subset", x.subset_cid, ["CODES"]))
    else:
        checks.append(Check("error", "JSON points to a different subset", f"JSON: {gid}\nXML: {x.subset_cid}", ["CODES"]))
    if lo:
        same = str(lo.get("release")) == x.release and str(lo.get("subset_version")) == x.subset_version
        checks.append(Check("ok" if same else "warn", "Release and subset version",
                            f"JSON: {lo.get('release')} v{lo.get('subset_version')} · XML: {x.release} v{x.subset_version}"))
    if norm(j.header.get("title")) == x.title:
        checks.append(Check("ok", "Title matches", x.title))
    else:
        checks.append(Check("warn", "Title differs", f"JSON: {j.header.get('title')}\nXML: {x.title}"))

    for cid in x.subset_notes:
        js = norm(j.header.get("summary"))
        lvl = "ok" if js == norm(x.notes.get(cid)) else "warn"
        checks.append(Check(lvl, "Policy summary matches the XML note" if lvl == "ok" else "Policy summary differs from the XML note",
                            "" if lvl == "ok" else f"JSON: {js}\nXML: {x.notes.get(cid)}", [f"N:{cid}"]))

    reached = {s.xml_outcome for s in scenarios}
    for m in j.met:
        grid = (m.get("rid") or "").rsplit(":R", 1)[-1]
        r = x.recs.get(grid)
        if not r:
            checks.append(Check("error", f"Met outcome {m.get('rid')} has no XML recommendation"))
            continue
        same_codes = sorted(m.get("codes") or []) == sorted(c[0] for c in r.codes)
        checks.append(Check("ok" if same_codes and r.met else "warn",
                            f"Criteria met → GRID {grid}: {r.name}",
                            f"Codes: JSON {', '.join(m.get('codes') or [])} · XML {', '.join(c[0] for c in r.codes)}",
                            [f"R:{grid}"], [n for n in j.roots.values()]))
    for m in j.not_met:
        grid = (m.get("rid") or "").rsplit(":R", 1)[-1]
        r = x.recs.get(grid)
        checks.append(Check("ok" if r and r.edns else "warn", f"Criteria not met → GRID {grid}: {r.name if r else '?'}",
                            "", [f"R:{grid}"]))
    for r in x.recs.values():
        if f"R:{r.grid}" not in reached:
            checks.append(Check("info", f"GRID {r.grid} is never reached in the XML",
                                f"“{r.name}” (codes {', '.join(c[0] for c in r.codes) or 'none'}) has no route leading to it, "
                                "so the JSON correctly leaves it out.", [f"R:{r.grid}"]))
    approved = {c for n in j.nodes.values() for c in n.approves_codes}
    declared = set(x.cpt + x.hcpcs)
    extra = sorted(declared - approved)
    if extra:
        checks.append(Check("info", "Codes on the subset that the JSON never approves",
                            f"{', '.join(extra)} are listed on the XML subset but only belong to outcomes that are never "
                            "reached or are not met.", ["CODES"]))
    if pdf is not None:
        missing = [a for a in anchors.values()
                   if a.kind in ("question", "choice", "route", "note", "outcome") and a.xml and not a.pdf]
        if missing:
            checks.append(Check("warn", f"{len(missing)} XML item(s) are not shown in the PDF",
                                "\n".join(f"• Note: {x.notes.get(a.id[2:], '')}" if a.kind == "note" else f"• {a.label}"
                                          for a in missing), [a.id for a in missing]))
        else:
            checks.append(Check("ok", "Every XML question, choice, rule, note and outcome appears in the PDF"))
        for a in anchors.values():
            if a.kind == "route" and a.pdf:
                g, i = a.id[2:].split(":")
                r = x.questions[g].routes[int(i)]
                ptxt = pdf.regions[a.pdf[0]].text.split("→")[0]
                if norm(ptxt) != norm(r.describe()):
                    checks.append(Check("warn", f"PDF rule for GQID {g} reads differently from the XML",
                                        f"PDF: {ptxt}\nXML: {r.describe()}", [a.id]))
    stops = [s for s in scenarios if s.xml_outcome == "STOP"]
    if stops:
        checks.append(Check("warn", f"{len(stops)} answer combinations have no route in the XML",
                            "The flow stops for a medical reviewer in these cases."))

    bad = [s for s in scenarios if not s.agree]
    if bad:
        checks.insert(0, Check("error", f"JSON and XML disagree on {len(bad)} of {len(scenarios)} answer combinations",
                               "Open the Scenarios tab and filter to disagreements."))
    else:
        checks.insert(0, Check("ok", f"JSON and XML agree on all {len(scenarios)} answer combinations",
                               "Every possible way of answering the XML flow was run through both the XML routing and "
                               "the JSON logic; each gives the same approved codes."))
    cov_warn = [c for c in coverage if c["status"] == "warn"]
    checks.insert(1, Check("warn" if cov_warn else "ok",
                           f"{sum(c['status'] == 'ok' for c in coverage)} of {len(coverage)} XML answer choices are in the JSON",
                           f"{sum(c['status'] == 'info' for c in coverage)} others only lead to criteria not met."
                           + (f" {len(cov_warn)} can lead to met but are missing." if cov_warn else "")))
    crit_bad = [nid for nid, cl in node_checks.items() if any(c.level in ("warn", "error") for c in cl)]
    checks.insert(2, Check("warn" if crit_bad else "ok",
                           f"{sum(1 for n in j.nodes.values() if n.kind == 'criterion') - len(crit_bad)} of "
                           f"{sum(1 for n in j.nodes.values() if n.kind == 'criterion')} JSON criteria match the XML exactly",
                           "", [], crit_bad))

    return Trace(x, j, pdf, anchors, primary, context, anchor_nodes, node_checks, checks, scenarios, coverage)
