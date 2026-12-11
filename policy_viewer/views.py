"""HTML for the three panes and the inspector. All interaction is wired in static/app.js."""
from __future__ import annotations

import html
import json
import re

from .engine import Anchor, Trace, norm, short_id

E = html.escape

OP_WORDS = {"AND": "All of", "OR": "Any of", "NONE": "None of", "NOT": "None of", "NOR": "None of"}
LEVEL_ICON = {"ok": "check_circle", "warn": "warning", "error": "error", "info": "info"}


def icon(name: str, cls: str = "") -> str:
    return f'<span class="material-icons pv-ic {cls}">{name}</span>'


# --------------------------------------------------------------------------- client data


def client_data(t: Trace, page_urls: list[str]) -> str:
    node_ids = list(t.json.nodes)
    idx = {n: i for i, n in enumerate(node_ids)}
    strong: dict[str, list[int]] = {}
    soft: dict[str, list[int]] = {}
    for nid, n in t.json.nodes.items():
        if n.kind == "criterion":
            for a in t.node_primary[nid]:
                strong.setdefault(a, []).append(idx[nid])
            for a in t.node_context[nid]:
                soft.setdefault(a, []).append(idx[nid])
        elif n.approves_codes or n.more_choices:
            for a in t.node_primary[nid]:
                if a.startswith(("R:", "CODES")) or (n.more_choices and a.startswith(("A:", "C:"))):
                    strong.setdefault(a, []).append(idx[nid])

    def descendants(nid, acc):
        for c in t.json.nodes.get(nid).children if nid in t.json.nodes else []:
            if c not in acc and c in t.json.nodes:
                acc.add(c)
                descendants(c, acc)
        return acc

    line_index = sorted(
        ([s, e, a.id] for a in t.anchors.values() for s, e in a.xml),
        key=lambda r: (r[1] - r[0], 0 if r[2].startswith(("C:", "A:")) else 1),
    )
    scenarios = {}
    for s in t.scenarios:
        strong_a, soft_a = [], []
        for g, chosen, ri in s.steps:
            soft_a.append(f"Q:{g}")
            strong_a += [f"C:{g}={v}" for v in chosen]
            if ri is not None:
                strong_a.append(f"A:{g}:{ri}")
        if s.xml_outcome.startswith("R:"):
            strong_a.append(s.xml_outcome)
        scenarios[s.id] = {"strong": strong_a, "soft": soft_a, "nodes": sorted(idx[n] for n in s.json_true if n in idx)}

    data = {
        "nodeIds": node_ids,
        "anchors": {a.id: {"xml": a.xml, "pdf": a.pdf, "kind": a.kind} for a in t.anchors.values()},
        "nodes": {nid: {"strong": t.node_primary[nid], "soft": t.node_context[nid],
                        "desc": sorted(idx[d] for d in descendants(nid, set()))} for nid in node_ids},
        "anchorStrong": strong,
        "anchorSoft": soft,
        "lineIndex": line_index,
        "scenarios": scenarios,
        "pages": page_urls,
    }
    return json.dumps(data, separators=(",", ":"))


# --------------------------------------------------------------------------- XML pane

TOKEN = re.compile(
    r'(?P<cdata><!\[CDATA\[|\]\]>)|(?P<pi><\?xml|\?>)|(?P<tag></?[\w:.\-]+|/?>)|(?P<attr>[\w:.\-]+)=(?P<val>"[^"]*")'
)


def colorize(line: str) -> str:
    out, pos = [], 0
    for m in TOKEN.finditer(line):
        out.append(E(line[pos:m.start()]))
        if m.group("cdata"):
            out.append(f'<span class="x-cdata">{E(m.group(0))}</span>')
        elif m.group("pi"):
            out.append(f'<span class="x-pi">{E(m.group(0))}</span>')
        elif m.group("tag"):
            out.append(f'<span class="x-tag">{E(m.group(0))}</span>')
        else:
            out.append(f'<span class="x-attr">{E(m.group("attr"))}</span>=<span class="x-val">{E(m.group("val"))}</span>')
        pos = m.end()
    out.append(E(line[pos:]))
    return "".join(out)


def xml_pane(t: Trace) -> str:
    marks: dict[int, tuple[str, str]] = {}
    for cov in t.coverage:
        a = t.anchors.get(cov["anchor"])
        if a and a.xml:
            tip = cov["why"]
            marks[a.xml[0][0]] = (cov["status"], tip)
    rows = []
    for i, line in enumerate(t.xml.text.splitlines(), 1):
        indent = len(line) - len(line.lstrip(" "))
        st, tip = marks.get(i, ("", ""))
        mk = f'<span class="mk {st}" title="{E(tip)}"></span>' if st else '<span class="mk"></span>'
        rows.append(
            f'<div class="xrow" id="xl-{i}" data-l="{i}"><span class="ln">{i}</span>{mk}'
            f'<span class="code" style="padding-left:{min(indent, 28)}ch">{colorize(line.lstrip(" ")) or "&nbsp;"}</span></div>'
        )
    return f'<div class="xml-code">{"".join(rows)}</div>'


# --------------------------------------------------------------------------- PDF pane


def pdf_pane(t: Trace, page_urls: list[str]) -> str:
    if not t.pdf:
        return '<div class="empty">No PDF loaded. The PDF is optional: it is a reading aid only.</div>'
    parts = []
    for pn, (url, (w, h)) in enumerate(zip(page_urls, t.pdf.pages)):
        regs = []
        for r in t.pdf.regions.values():
            if r.page != pn:
                continue
            x0, y0, x1, y1 = r.rect
            style = f"left:{x0 / w * 100:.3f}%;top:{y0 / h * 100:.3f}%;width:{(x1 - x0) / w * 100:.3f}%;height:{(y1 - y0) / h * 100:.3f}%"
            regs.append(f'<div class="preg" data-reg="{r.id}" data-anchor="{E(r.anchor)}" style="{style}" title="{E(r.text[:140])}"></div>')
        parts.append(
            f'<div class="pdf-page" style="aspect-ratio:{w}/{h}"><img src="{url}" alt="page {pn + 1}" draggable="false">'
            f'{"".join(regs)}<span class="pg">Page {pn + 1}</span></div>'
        )
    return f'<div class="pdf-pages">{"".join(parts)}</div>'


# --------------------------------------------------------------------------- JSON pane


def _status(t: Trace, nid: str) -> str:
    levels = {c.level for c in t.node_checks.get(nid, [])}
    return "error" if "error" in levels else "warn" if "warn" in levels else "ok"


def criterion_parts(t: Trace, nid: str) -> tuple[str, str]:
    n = t.json.nodes[nid]
    q = t.xml.questions.get(n.clause[0]) if n.clause else None
    text = norm(n.question).rstrip("?")
    if q and text.startswith(q.title):
        return q.title, text[len(q.title):].strip()
    return "", text


def gate_title(t: Trace, nid: str) -> str:
    n = t.json.nodes[nid]
    op = (n.op or "AND").upper()
    if n.approves_codes:
        return "Criteria met when all of these hold"
    if n.more_choices:
        return "“More choices” chosen — none of the listed circumstances apply"
    if op in ("NONE", "NOT", "NOR") and len(n.children) == 1 and n.children[0] in t.json.nodes:
        stem, choice = criterion_parts(t, n.children[0])
        return f"NOT: {choice}"
    return OP_WORDS.get(op, op)


def json_pane(t: Trace) -> str:
    j = t.json

    def crit(nid):
        n = j.nodes[nid]
        stem, choice = criterion_parts(t, nid)
        g = f"GQID {n.clause[0]} · {n.clause[1]}" if n.clause else "no citation"
        guid = "".join(f'<div class="guid">{icon("sticky_note_2")}{E(x)}</div>' for x in n.guidance)
        st = _status(t, nid)
        return (
            f'<div class="jrow crit" data-node="{E(nid)}"><span class="st {st}">{icon(LEVEL_ICON[st])}</span>'
            f'<div class="cbody"><div class="cq">{E(stem)}</div><div class="ca">{E(choice)}</div>{guid}</div>'
            f'<span class="ref">{g}</span></div>'
        )

    def node(nid, seen=()):
        n = j.nodes.get(nid)
        if n is None:
            return f'<div class="jrow missing">{icon("error", "err")} Missing node {E(short_id(nid))}</div>'
        if n.kind == "criterion":
            return crit(nid)
        op = (n.op or "AND").upper()
        # a NONE gate over one criterion reads better as a single "not" row
        if op in ("NONE", "NOT", "NOR") and len(n.children) == 1 and j.nodes.get(n.children[0], None) and j.nodes[n.children[0]].kind == "criterion":
            c = j.nodes[n.children[0]]
            stem, choice = criterion_parts(t, c.id)
            g = f"GQID {c.clause[0]} · {c.clause[1]}" if c.clause else ""
            return (f'<div class="jrow crit neg" data-node="{E(nid)}"><span class="st not">{icon("block")}</span>'
                    f'<div class="cbody"><div class="cq">Not chosen</div><div class="ca">{E(choice)}</div></div>'
                    f'<span class="ref">{g}</span></div>')
        kids = "".join(node(c, seen + (nid,)) for c in n.children if c not in seen)
        label = f'<span class="glabel">{E(n.label)}</span>' if n.label and not n.more_choices else ""
        cls = "root" if n.approves_codes else "more" if n.more_choices else op.lower()
        return (
            f'<details open class="gate {cls}"><summary class="jrow gaterow" data-node="{E(nid)}">'
            f'{icon("expand_more", "chev")}<span class="op {cls}">{E(gate_title(t, nid))}</span>{label}'
            f'<span class="nid">{E(short_id(nid))}</span></summary><div class="kids">{kids}</div></details>'
        )

    blocks = []
    for name, rid in j.roots.items():
        codes = j.nodes[rid].approves_codes if rid in j.nodes else []
        chips = "".join(f'<span class="code-chip">{E(c)}</span>' for c in codes)
        blocks.append(
            f'<div class="root-banner">{icon("verified")}<div><div class="rb-t">Approves {chips}</div>'
            f'<div class="rb-s">{E(name)}</div></div></div>{node(rid)}'
        )
    nm = "".join(f'<div class="notmet">{icon("do_not_disturb_on")} Anything else → Criteria not met: {E(m.get("name", ""))}</div>'
                 for m in j.not_met)
    return f'<div class="jtree">{"".join(blocks)}{nm}</div>'


def checks_pane(t: Trace) -> str:
    rows = []
    for i, c in enumerate(t.checks):
        sel = json.dumps({"anchors": c.anchors, "nodes": c.nodes, "title": c.title, "detail": c.detail, "level": c.level})
        clickable = " clickable" if c.anchors or c.nodes else ""
        rows.append(
            f'<div class="check {c.level}{clickable}" data-sel=\'{E(sel)}\'>{icon(LEVEL_ICON[c.level])}'
            f'<div><div class="ct">{E(c.title)}</div>{f"<div class=cd>{E(c.detail)}</div>" if c.detail else ""}</div></div>'
        )
    return f'<div class="checks">{"".join(rows)}</div>'


def coverage_pane(t: Trace) -> str:
    rows, last = [], None
    for c in t.coverage:
        if c["gqid"] != last:
            last = c["gqid"]
            rows.append(f'<div class="cov-q" data-anchor="Q:{c["gqid"]}">GQID {c["gqid"]} · {E(c["question"])}</div>')
        pdf = "" if c["pdf"] is None else (icon("picture_as_pdf", "pdf-ok") if c["pdf"] else icon("picture_as_pdf", "pdf-miss"))
        n = len(c["nodes"])
        rows.append(
            f'<div class="cov {c["status"]}" data-anchor="{c["anchor"]}">{icon(LEVEL_ICON[c["status"]])}'
            f'<span class="cv">{E(c["value"])}</span><div class="cb"><div>{E(c["choice"])}</div>'
            f'<div class="cw">{E(c["why"])}{f" · {n} JSON node" + ("s" if n != 1 else "") if n else ""}</div></div>{pdf}</div>'
        )
    legend = (f'<div class="legend">{icon("check_circle", "ok")} in JSON {icon("info", "info")} leads only to not met '
              f'{icon("warning", "warn")} missing from JSON {icon("picture_as_pdf", "pdf-ok")} found in PDF</div>')
    return f'{legend}<div class="coverage">{"".join(rows)}</div>'


def scenarios_pane(t: Trace) -> str:
    counts = {
        "all": len(t.scenarios),
        "met": sum(1 for s in t.scenarios if s.xml_codes),
        "notmet": sum(1 for s in t.scenarios if not s.xml_codes),
        "bad": len(t.disagreements),
    }
    filt = "".join(
        f'<button class="sf{" on" if k == ("bad" if counts["bad"] else "all") else ""}" data-f="{k}">{lbl} <b>{counts[k]}</b></button>'
        for k, lbl in [("all", "All"), ("met", "Met"), ("notmet", "Not met"), ("bad", "Disagree")]
    )
    rows = []
    for s in t.scenarios:
        met = bool(s.xml_codes)
        tags = ("met" if met else "notmet") + ("" if s.agree else " bad")
        steps = " → ".join(f'<span title="{E(t.xml.questions[g].title)}">{g}:&nbsp;{",".join(v)}</span>' for g, v, _ in s.steps)
        verdict = (f'<span class="agree">{icon("done_all")}JSON agrees</span>' if s.agree
                   else f'<span class="disagree">{icon("error")}JSON gives {", ".join(s.json_codes) or "not met"}</span>')
        out = "Met · " + ", ".join(s.xml_codes) if met else ("No route" if s.xml_outcome == "STOP" else "Not met")
        rows.append(
            f'<div class="scn {tags}" data-scn="{s.id}"><span class="sid">#{s.id + 1}</span>'
            f'<span class="pill {"met" if met else "notmet"}">{E(out)}</span>{verdict}<div class="steps">{steps}</div></div>'
        )
    intro = ('<div class="scn-intro">Every way of answering the XML questions, run through both the XML routing '
             'and the JSON logic. Click one to see its path in all three views.</div>')
    return f'{intro}<div class="sfilters">{filt}</div><div class="scns">{"".join(rows)}</div>'


# --------------------------------------------------------------------------- inspector


def _lines(a: Anchor) -> str:
    return "".join(
        f'<button class="goto" data-goto="{s}">{icon("code")}line{"s" if e > s else ""} {s}{f"–{e}" if e > s else ""}</button>'
        for s, e in a.xml
    )


def _pdf_text(t: Trace, a: Anchor) -> str:
    if not t.pdf or not a.pdf:
        return ""
    r = t.pdf.regions[a.pdf[0]]
    return f'<div class="ins-pdf"><span class="pgtag">p.{r.page + 1}</span>{E(r.text)}</div>'


def _anchor_row(t: Trace, aid: str) -> str:
    a = t.anchors.get(aid)
    if not a:
        return ""
    return (f'<div class="ins-anchor" data-pv="anchor:{E(aid)}"><span class="kind {a.kind}">{a.kind}</span>'
            f'<span class="al">{E(a.label)}</span>{_lines(a)}</div>')


def _checks(cl) -> str:
    return "".join(
        f'<div class="ins-check {c.level}">{icon(LEVEL_ICON[c.level])}<div><b>{E(c.title)}</b>'
        f'{f"<pre>{E(c.detail)}</pre>" if c.detail else ""}</div></div>' for c in cl
    )


def inspector_empty() -> str:
    return ('<div class="ins-empty">'
            f'{icon("touch_app")}<span>Click any question or answer in the <b>PDF</b>, the <b>JSON logic</b> or the <b>XML</b> '
            'to see where it appears in the other two. Use the tabs above the JSON for checks, coverage and every answer path.</span></div>')


def inspector(t: Trace, kind: str, ident: str) -> str:
    if kind == "node" and ident in t.json.nodes:
        n = t.json.nodes[ident]
        if n.kind == "criterion":
            stem, choice = criterion_parts(t, ident)
            head = f'<div class="ins-kicker">JSON criterion · {E(short_id(ident))}</div><div class="ins-title">{E(choice)}</div><div class="ins-sub">{E(stem)}</div>'
        else:
            head = (f'<div class="ins-kicker">JSON logic gate · {E(short_id(ident))} · {E(n.op or "")}</div>'
                    f'<div class="ins-title">{E(gate_title(t, ident))}</div>'
                    f'<div class="ins-sub">{E(n.label or "")} · {len(n.children)} part{"s" if len(n.children) != 1 else ""}</div>')
        prim = t.node_primary.get(ident, [])
        xml_rows = "".join(_anchor_row(t, a) for a in prim[:14])
        if len(prim) > 14:
            xml_rows += f'<div class="more">+ {len(prim) - 14} more highlighted in the XML</div>'
        ctx_rows = "".join(_anchor_row(t, a) for a in t.node_context.get(ident, [])[:6])
        pdf_rows = "".join(_pdf_text(t, t.anchors[a]) for a in prim[:6] if a in t.anchors)
        checks = _checks(t.node_checks.get(ident, [])) or '<div class="muted">Logic gates are verified by the scenario check: every answer path gives the same result in the JSON and the XML.</div>'
        cols = [("In the XML", xml_rows + (f'<div class="ins-h2">Related</div>{ctx_rows}' if ctx_rows else "")),
                ("Checks", checks), ("In the PDF", pdf_rows or '<div class="muted">No PDF text for this item.</div>')]
    elif kind == "anchor" and ident in t.anchors:
        a = t.anchors[ident]
        head = f'<div class="ins-kicker">XML · {E(a.kind)} · {E(ident)}</div><div class="ins-title">{E(a.label)}</div>'
        if a.kind == "note":
            head += f'<div class="ins-sub">{E(t.xml.notes.get(ident[2:], ""))}</div>'
        if a.kind == "route":
            g, i = ident[2:].split(":")
            r = t.xml.questions[g].routes[int(i)]
            dest = f"ask GQID {r.target}" if r.result_type == "QUES" else f"outcome GRID {r.target}: {t.xml.recs[r.target].name}"
            head += f'<div class="ins-sub">When {E(r.describe())} → {E(dest)}</div>'
        nodes = []
        for nid, n in t.json.nodes.items():
            if ident in t.node_primary.get(nid, []) and (
                    n.kind == "criterion" or (n.approves_codes and ident.startswith(("R:", "CODES")))
                    or (n.more_choices and ident.startswith(("A:", "C:")))):
                nodes.append(nid)
        json_rows = "".join(
            f'<div class="ins-node" data-pv="node:{E(nid)}">{icon("account_tree")}<span>'
            f'{E(criterion_parts(t, nid)[1] if t.json.nodes[nid].kind == "criterion" else gate_title(t, nid))}</span>'
            f'<span class="nid">{E(short_id(nid))}</span></div>' for nid in nodes
        )
        if not json_rows:
            cov = next((c for c in t.coverage if c["anchor"] == ident), None)
            json_rows = f'<div class="muted">{E(cov["why"]) if cov else "No JSON node cites this item directly."}</div>'
        cols = [("In the JSON", json_rows), ("XML location", _lines(a) or '<div class="muted">—</div>'),
                ("In the PDF", "".join(_pdf_text(t, a) for _ in [0]) or '<div class="muted">Not shown in the PDF.</div>')]
    elif kind == "scn":
        s = t.scenarios[int(ident)]
        head = (f'<div class="ins-kicker">Answer path #{s.id + 1}</div><div class="ins-title">'
                f'XML: {E("Criteria met · " + ", ".join(s.xml_codes) if s.xml_codes else "Criteria not met")} &nbsp;·&nbsp; '
                f'JSON: {E("approves " + ", ".join(s.json_codes) if s.json_codes else "not met")} '
                f'{icon("done_all", "ok") if s.agree else icon("error", "err")}</div>')
        steps = []
        for g, chosen, ri in s.steps:
            q = t.xml.questions[g]
            ans = "; ".join(q.choice(v).text for v in chosen)
            rule = q.routes[ri].describe() if ri is not None else "no rule matches"
            steps.append(f'<div class="ins-step" data-pv="anchor:Q:{g}"><b>GQID {g}</b> {E(q.title)} '
                         f'<span class="ans">{E(ans)}</span><span class="rule">{E(rule)}</span></div>')
        cols = [("Path through the XML", "".join(steps))]
    elif kind == "many":
        sel = json.loads(ident)
        head = (f'<div class="ins-kicker">Check</div><div class="ins-title">{icon(LEVEL_ICON.get(sel.get("level"), "info"))} '
                f'{E(sel.get("title", ""))}</div><div class="ins-sub" style="white-space:pre-wrap">{E(sel.get("detail", ""))}</div>')
        cols = [("Highlighted in the XML", "".join(_anchor_row(t, a) for a in sel.get("anchors", [])[:20]) or '<div class="muted">—</div>'),
                ("Highlighted in the JSON", "".join(f'<div class="ins-node" data-pv="node:{E(n)}">{icon("account_tree")}{E(short_id(n))}</div>'
                                 for n in sel.get("nodes", [])[:20]) or '<div class="muted">—</div>')]
    else:
        return inspector_empty()
    body = "".join(f'<div class="ins-col"><div class="ins-h">{E(h)}</div>{c}</div>' for h, c in cols)
    return f'<div class="ins"><div class="ins-head">{head}</div><div class="ins-cols n{len(cols)}">{body}</div></div>'
