"""Policy Trace: review InterQual policy JSON and PDF against the source XML.

Run:  uv run python -m policy_viewer --xml policy.xml --json policy.json --pdf policy.pdf
or just  uv run python -m policy_viewer  and open the files from the app.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import ipaddress
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from fastapi import Request
from nicegui import app, events, ui

from . import auth, pathways, views
from .engine import Trace, build_trace, render_pdf_pages

STATIC = Path(__file__).parent / "static"
WORK = Path(tempfile.mkdtemp(prefix="policy_trace_"))  # page images and uploaded copies; removed by the OS
(WORK / "pages").mkdir()
app.add_static_files("/pv-static", STATIC)
app.add_static_files("/pv-pages", WORK / "pages")


@dataclass
class State:
    xml: Path | None = None
    json: Path | None = None
    pdf: Path | None = None
    trace: Trace | None = None
    pages: list[str] | None = None
    error: str | None = None


DEFAULT = State()  # files given on the command line; every new workspace starts from these
STATES: dict[str, State] = {}  # one workspace per signed-in person ("local" when sign-in is off)


def state_for(request: Request) -> tuple[State, str]:
    key = auth.user_key(request)
    if key not in STATES:
        STATES[key] = copy.copy(DEFAULT)
    return STATES[key], key


@app.get("/health", include_in_schema=False)
def health() -> dict:
    return {"status": "ok"}


def load(S: State, xml: Path | None, js: Path | None, pdf: Path | None) -> None:
    S.xml, S.json, S.pdf = xml, js, pdf
    S.trace, S.pages, S.error = None, [], None
    if not (xml and js):
        return
    try:
        S.trace = build_trace(xml, js, pdf)
        if pdf:
            key = hashlib.sha1(pdf.read_bytes()).hexdigest()[:12]
            files = render_pdf_pages(pdf, WORK / "pages" / key)
            S.pages = [f"/pv-pages/{key}/{f.name}" for f in files]
    except Exception as exc:  # shown to the user in the app
        S.trace, S.error = None, f"{type(exc).__name__}: {exc}"


def open_dialog(S: State, key: str) -> None:
    picked: dict[str, Path] = {}
    with ui.dialog() as dlg, ui.card().classes("w-[560px] p-6 gap-3"):
        ui.label("Open a policy").classes("text-lg font-semibold")
        ui.label("Choose the InterQual XML (source of truth), the Decide JSON, and optionally the PDF.").classes(
            "text-sm text-slate-500")

        def slot(kind: str, label: str, accept: str):
            async def handle(e: events.UploadEventArguments):
                target = WORK / "uploads" / key / kind
                target.mkdir(parents=True, exist_ok=True)
                path = target / Path(e.file.name).name
                await e.file.save(path)
                picked[kind] = path
                status.text = f"✓ {path.name}"

            with ui.row().classes("items-center w-full gap-3"):
                ui.label(label).classes("w-14 font-semibold text-sm")
                ui.upload(on_upload=handle, auto_upload=True, max_files=1).props(
                    f'accept="{accept}" flat bordered color="indigo"').classes("flex-1")
            status = ui.label("").classes("text-xs text-emerald-700 -mt-2 ml-16")

        slot("xml", "XML", ".xml")
        slot("json", "JSON", ".json")
        slot("pdf", "PDF", ".pdf")

        def go():
            if "xml" not in picked and not S.xml or "json" not in picked and not S.json:
                ui.notify("The XML and the JSON are required.", type="warning")
                return
            load(S, picked.get("xml", S.xml), picked.get("json", S.json), picked.get("pdf", S.pdf))
            dlg.close()
            ui.navigate.reload()

        with ui.row().classes("w-full justify-end gap-2 mt-2"):
            ui.button("Cancel", on_click=dlg.close).props("flat color=grey")
            ui.button("Trace", on_click=go, icon="compare_arrows").props("unelevated color=indigo")
    dlg.open()


NAV = [("/", "compare_arrows", "Trace", "PDF, JSON and XML side by side"),
       ("/pathways", "alt_route", "Pathways", "Walk the policy step by step")]


def page_shell(active: str, request: Request) -> tuple[Trace | None, State]:
    """Assets, the collapsible side menu and the header shared by every page."""
    v = int(max((STATIC / f).stat().st_mtime for f in ("app.css", "app.js", "paths.js")))  # bust the browser cache
    ui.add_head_html("<script>if (localStorage.getItem('pv.nav') === 'min') "
                     "document.documentElement.classList.add('nav-min');</script>")
    ui.add_head_html(f'<link rel="stylesheet" href="/pv-static/app.css?v={v}">')
    ui.add_head_html(f'<script src="/pv-static/app.js?v={v}"></script>')
    ui.add_head_html(f'<script src="/pv-static/paths.js?v={v}"></script>')
    S, key = state_for(request)
    user = auth.current_user(request)
    links = "".join(
        f'<a href="{href}" class="{"on" if href == active else ""}" title="{views.E(tip)}">'
        f'<span class="material-icons">{ic}</span><span class="lbl">{views.E(name)}</span></a>'
        for href, ic, name, tip in NAV)
    ui.add_body_html(
        '<nav class="pv-nav"><div class="nav-brand"><div class="pv-logo"><span class="material-icons">account_tree</span></div>'
        '<span class="lbl">Policy Trace</span></div>'
        f'<div class="nav-links">{links}</div>'
        + (f'<a class="nav-user" href="/logout" title="Sign out {views.E(user.get("email", ""))}">'
           '<span class="material-icons">logout</span>'
           f'<span class="lbl">Sign out<small>{views.E(user.get("name", ""))}</small></span></a>' if user else "")
        + '<button class="nav-toggle" onclick="PVNav.toggle()" title="Collapse or expand the menu">'
        '<span class="material-icons">chevron_left</span><span class="lbl">Collapse</span></button></nav>')
    t = S.trace

    with ui.element("div").classes("pv-header"):
        with ui.column().classes("gap-0 min-w-0"):
            ui.label(t.xml.title if t else "Policy Trace").classes("pv-title")
            if t:
                lo = t.json.header.get("licensed_origin") or {}
                meta = [f"InterQual {t.xml.release} · subset v{t.xml.subset_version}",
                        f"JSON version {t.json.qset.get('version', '?')}",
                        f"{lo.get('vendor', 'interqual').title()} · {t.json.header.get('payer', '').upper()}",
                        f"{sum(1 for n in t.json.nodes.values() if n.kind == 'criterion')} criteria · {len(t.xml.questions)} questions"]
                ui.html('<div class="pv-meta">' + "".join(f"<span>{views.E(m)}</span>" for m in meta) + "</div>",
                        sanitize=False)
        if t:
            bad = len(t.disagreements)
            cls, txt, ic = (("bad", f"JSON differs from XML on {bad} of {len(t.scenarios)} answer paths", "error")
                            if bad else ("ok", f"JSON matches XML · {len(t.scenarios)}/{len(t.scenarios)} answer paths", "verified"))
            ui.html(f'<div class="pv-verdict {cls}"><span class="material-icons">{ic}</span>{txt}</div>', sanitize=False)
        ui.button("Open files", icon="folder_open", on_click=lambda: open_dialog(S, key)).props(
            "unelevated no-caps color=white text-color=indigo-10").classes("ml-2" if t else "ml-auto")

    if not t:
        with ui.card().classes("welcome p-8 gap-3"):
            ui.label("Trace a policy back to its InterQual XML").classes("text-xl font-semibold")
            ui.label("Open the XML export (the source of truth), the Decide JSON built from it, and optionally the "
                     "PDF rendering. Click anything in one view to see the matching part of the others.").classes(
                "text-slate-600")
            if S.error:
                ui.label(f"Could not read the files: {S.error}").classes("text-red-600 text-sm")
            ui.button("Open files", icon="folder_open", on_click=lambda: open_dialog(S, key)).props("unelevated color=indigo")
    return t, S


def pdf_section(t: Trace, S: State) -> str:
    return (f'<section class="pane" id="pane-pdf"><div class="pane-head"><span class="ph-badge pdf">PDF</span>'
            f'<div><div class="ph-t">Human-readable view</div><div class="ph-s">Reference only · not used by Decide</div></div>'
            f'<div class="zoom"><button onclick="PV.zoom(-0.25)" title="Zoom out"><span class="material-icons pv-ic">remove</span></button>'
            f'<span class="zoom-val" onclick="PV.zoom(0)" title="Fit width">100%</span>'
            f'<button onclick="PV.zoom(0.25)" title="Zoom in"><span class="material-icons pv-ic">add</span></button></div></div>'
            f'<div class="pane-body">{views.pdf_pane(t, S.pages or [])}</div></section>')


@ui.page("/")
def index(request: Request) -> None:
    t, S = page_shell("/", request)
    if not t:
        return

    n_warn = sum(1 for c in t.checks if c.level in ("warn", "error"))
    with ui.element("div").classes("pv-main"):
        ui.html(pdf_section(t, S), sanitize=False)
        ui.html(
            f'<section class="pane" id="pane-json"><div class="pane-head"><span class="ph-badge json">JSON</span>'
            f'<div><div class="ph-t">Decide logic</div><div class="ph-s">{views.E(S.json.name)}</div></div>'
            f'<div class="tabs"><button class="on" data-tab="logic">Logic</button>'
            f'<button data-tab="checks">Checks{f"<b>{n_warn}</b>" if n_warn else ""}</button>'
            f'<button data-tab="coverage">Coverage</button>'
            f'<button data-tab="scenarios">Paths<b>{len(t.scenarios)}</b></button></div></div>'
            f'<div class="pane-body">'
            f'<div class="tabpane tab-logic on"><div class="jtools"><button onclick="PV.expandAll(true)">Expand all</button>'
            f'<button onclick="PV.expandAll(false)">Collapse all</button></div>{views.json_pane(t)}</div>'
            f'<div class="tabpane tab-checks">{views.checks_pane(t)}</div>'
            f'<div class="tabpane tab-coverage">{views.coverage_pane(t)}</div>'
            f'<div class="tabpane tab-scenarios">{views.scenarios_pane(t)}</div>'
            f'</div></section>', sanitize=False)
        ui.html(
            f'<section class="pane" id="pane-xml"><div class="pane-head"><span class="ph-badge xml">XML</span>'
            f'<div><div class="ph-t">InterQual source of truth</div><div class="ph-s">{views.E(S.xml.name)}</div></div></div>'
            f'<div class="pane-body">{views.xml_pane(t)}</div></section>', sanitize=False)

    inspector = ui.html(views.inspector_empty(), sanitize=False).classes("pv-inspector")

    def on_select(e: events.GenericEventArguments) -> None:
        kind, ident = e.args.get("kind"), str(e.args.get("id", ""))
        inspector.set_content(views.inspector(t, kind, ident))

    ui.on("pv_select", on_select)
    data = views.client_data(t, S.pages or []).replace("</", "<\\/")
    ui.add_body_html(f"<script>window.addEventListener('load', () => PV.init({data}));</script>")


@ui.page("/pathways")
def pathways_page(request: Request) -> None:
    t, S = page_shell("/pathways", request)
    if not t:
        return
    model = pathways.build_model(t)
    graph, adj = pathways.graph_svg(t)
    seg = "".join(f'<button data-view="{k}"><span class="material-icons pv-ic">{ic}</span>{lbl}</button>'
                  for k, ic, lbl in [("walk", "directions_walk", "Walkthrough"), ("tree", "account_tree", "Tree"),
                                     ("graph", "hub", "Graph")])
    with ui.element("div").classes("pw-main"):
        ui.html(pdf_section(t, S), sanitize=False)
        ui.html(
            f'<section class="pane" id="pane-pw"><div class="pane-head"><span class="ph-badge path">Pathways</span>'
            f'<div><div class="ph-t" id="pw-head-t">Walk the algorithm</div><div class="ph-s" id="pw-head-s"></div></div>'
            f'<div class="seg">{seg}</div></div>'
            f'<div class="pane-body pw-body">'
            f'<div class="pwview" id="pw-walk"></div>'
            f'<div class="pwview" id="pw-tree">{pathways.tree_html(t, model)}</div>'
            f'<div class="pwview" id="pw-graph">{graph}</div>'
            f'</div></section>', sanitize=False)
    data = json.dumps({**pathways.client_model(t, model), "graph": adj}, separators=(",", ":")).replace("</", "<\\/")
    ui.add_body_html(f"<script>window.addEventListener('load', () => PW.init({data}));</script>")


def main() -> None:
    p = argparse.ArgumentParser(description="Trace InterQual policy JSON and PDF back to the source XML.")
    p.add_argument("--xml", type=Path)
    p.add_argument("--json", type=Path)
    p.add_argument("--pdf", type=Path)
    p.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"),
                   help="address to listen on (default 127.0.0.1; use 0.0.0.0 in a container)")
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8710)))
    p.add_argument("--no-browser", action="store_true", help="do not open a browser tab")
    p.add_argument("--native", action="store_true", help="open in a desktop window (needs pywebview)")
    a = p.parse_args()
    auth.install(app)
    if not auth.enabled() and not _is_loopback(a.host) and os.environ.get("PV_ALLOW_NO_AUTH") != "true":
        raise SystemExit(f"Refusing to listen on {a.host} without sign-in. Set PV_AUTH=azure (see policy_viewer/auth.py), "
                         "or PV_ALLOW_NO_AUTH=true if this network is already protected.")
    load(DEFAULT, a.xml, a.json, a.pdf)
    port = _free_port(a.host, a.port)
    if port != a.port:
        print(f"Port {a.port} is in use (another session?), using {port} instead.")
    print(f"Policy Trace: http://{'localhost' if _is_loopback(a.host) else a.host}:{port}", flush=True)
    ui.run(title="Policy Trace", host=a.host, port=port, reload=False, show=not a.no_browser, native=a.native,
           favicon="🧭", dark=False, reconnect_timeout=30)


def _free_port(host: str, preferred: int) -> int:
    """The preferred port if nobody is using it, otherwise any free one.

    On a shared (multi-session) desktop several people run the app on the same machine.
    """
    import socket

    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1" if host == "localhost" else host, port))
                return s.getsockname()[1]
            except OSError:
                continue
    return preferred


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


if __name__ in {"__main__", "__mp_main__"}:
    main()
