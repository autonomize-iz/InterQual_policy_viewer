"""Policy Trace: review InterQual policy JSON and PDF against the source XML.

Run:  uv run python -m policy_viewer --xml policy.xml --json policy.json --pdf policy.pdf
or just  uv run python -m policy_viewer  and open the files from the app.
"""
from __future__ import annotations

import argparse
import os
import hashlib
import tempfile
from dataclasses import dataclass
from pathlib import Path

from nicegui import app, events, ui

from . import views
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


S = State()


def load(xml: Path | None, js: Path | None, pdf: Path | None) -> None:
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


def open_dialog() -> None:
    picked: dict[str, Path] = {}
    with ui.dialog() as dlg, ui.card().classes("w-[560px] p-6 gap-3"):
        ui.label("Open a policy").classes("text-lg font-semibold")
        ui.label("Choose the InterQual XML (source of truth), the Decide JSON, and optionally the PDF.").classes(
            "text-sm text-slate-500")

        def slot(kind: str, label: str, accept: str):
            async def handle(e: events.UploadEventArguments):
                target = WORK / "uploads" / kind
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
            load(picked.get("xml", S.xml), picked.get("json", S.json), picked.get("pdf", S.pdf))
            dlg.close()
            ui.navigate.reload()

        with ui.row().classes("w-full justify-end gap-2 mt-2"):
            ui.button("Cancel", on_click=dlg.close).props("flat color=grey")
            ui.button("Trace", on_click=go, icon="compare_arrows").props("unelevated color=indigo")
    dlg.open()


@ui.page("/")
def index() -> None:
    v = int(max((STATIC / f).stat().st_mtime for f in ("app.css", "app.js")))  # bust the browser cache on change
    ui.add_head_html(f'<link rel="stylesheet" href="/pv-static/app.css?v={v}">')
    ui.add_head_html(f'<script src="/pv-static/app.js?v={v}"></script>')
    t = S.trace

    with ui.element("div").classes("pv-header"):
        ui.html('<div class="pv-logo"><span class="material-icons">account_tree</span></div>', sanitize=False)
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
        ui.button("Open files", icon="folder_open", on_click=open_dialog).props(
            "unelevated no-caps color=white text-color=indigo-10").classes("ml-2" if t else "ml-auto")

    if not t:
        with ui.card().classes("welcome p-8 gap-3"):
            ui.label("Trace a policy back to its InterQual XML").classes("text-xl font-semibold")
            ui.label("Open the XML export (the source of truth), the Decide JSON built from it, and optionally the "
                     "PDF rendering. Click anything in one view to see the matching part of the others.").classes(
                "text-slate-600")
            if S.error:
                ui.label(f"Could not read the files: {S.error}").classes("text-red-600 text-sm")
            ui.button("Open files", icon="folder_open", on_click=open_dialog).props("unelevated color=indigo")
        return

    n_warn = sum(1 for c in t.checks if c.level in ("warn", "error"))
    with ui.element("div").classes("pv-main"):
        ui.html(
            f'<section class="pane" id="pane-pdf"><div class="pane-head"><span class="ph-badge pdf">PDF</span>'
            f'<div><div class="ph-t">Human-readable view</div><div class="ph-s">Reference only · not used by Decide</div></div>'
            f'<div class="zoom"><button onclick="PV.zoom(-0.25)" title="Zoom out"><span class="material-icons pv-ic">remove</span></button>'
            f'<span class="zoom-val" onclick="PV.zoom(0)" title="Fit width">100%</span>'
            f'<button onclick="PV.zoom(0.25)" title="Zoom in"><span class="material-icons pv-ic">add</span></button></div></div>'
            f'<div class="pane-body">{views.pdf_pane(t, S.pages or [])}</div></section>', sanitize=False)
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


def main() -> None:
    p = argparse.ArgumentParser(description="Trace InterQual policy JSON and PDF back to the source XML.")
    p.add_argument("--xml", type=Path)
    p.add_argument("--json", type=Path)
    p.add_argument("--pdf", type=Path)
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8710)))
    p.add_argument("--no-browser", action="store_true", help="do not open a browser tab")
    p.add_argument("--native", action="store_true", help="open in a desktop window (needs pywebview)")
    a = p.parse_args()
    load(a.xml, a.json, a.pdf)
    ui.run(title="Policy Trace", port=a.port, reload=False, show=not a.no_browser, native=a.native,
           favicon="🧭", dark=False, reconnect_timeout=30)


if __name__ in {"__main__", "__mp_main__"}:
    main()
