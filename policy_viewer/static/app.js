// Cross-highlighting between the PDF, JSON and XML panes.
window.PV = {
  data: null,
  current: null,

  init(data) {
    this.data = data;
    if (this._wired) return;
    this._wired = true;
    document.addEventListener('click', (ev) => this.onClick(ev));
    document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') this.clear(true); });
  },

  // ---------------------------------------------------------------- events
  onClick(ev) {
    const t = ev.target;
    const chev = t.closest('.chev');
    const goto = t.closest('[data-goto]');
    if (goto) { this.scrollXml(+goto.dataset.goto); return; }
    const pv = t.closest('[data-pv]');
    if (pv) { const [k, ...rest] = pv.dataset.pv.split(':'); this.select(k, rest.join(':'), 'inspector'); return; }
    const tab = t.closest('[data-tab]');
    if (tab) { this.tab(tab.dataset.tab); return; }
    const sf = t.closest('.sf');
    if (sf) { this.filter(sf.dataset.f); return; }
    const row = t.closest('.jrow[data-node]');
    if (row) {
      if (chev) return;                      // let <details> toggle
      ev.preventDefault();
      this.select('node', row.dataset.node, 'json');
      return;
    }
    const xl = t.closest('.xrow');
    if (xl) {
      const line = +xl.dataset.l;
      const hit = this.data.lineIndex.find(([s, e]) => line >= s && line <= e);
      if (hit) this.select('anchor', hit[2], 'xml'); else this.clear(true);
      return;
    }
    const reg = t.closest('.preg');
    if (reg) { this.select('anchor', reg.dataset.anchor, 'pdf'); return; }
    const cov = t.closest('[data-anchor]');
    if (cov) { this.select('anchor', cov.dataset.anchor, 'side'); return; }
    const scn = t.closest('.scn');
    if (scn) { this.select('scn', scn.dataset.scn, 'side'); return; }
    const chk = t.closest('.check.clickable');
    if (chk) { this.select('many', chk.dataset.sel, 'side'); return; }
  },

  // ---------------------------------------------------------------- marking
  clear(notify) {
    document.querySelectorAll('.hl-strong, .hl-soft').forEach((e) => e.classList.remove('hl-strong', 'hl-soft'));
    document.querySelectorAll('.selected').forEach((e) => e.classList.remove('selected'));
    if (notify) { this.current = null; emitEvent('pv_select', { kind: 'none', id: '' }); }
  },
  add(el, level) {
    if (!el) return;
    if (level === 'soft' && el.classList.contains('hl-strong')) return;
    if (level === 'strong') el.classList.remove('hl-soft');
    el.classList.add(level === 'strong' ? 'hl-strong' : 'hl-soft');
  },
  markAnchor(aid, level) {
    const a = this.data.anchors[aid];
    if (!a) return;
    for (const [s, e] of a.xml) for (let l = s; l <= e; l++) this.add(document.getElementById('xl-' + l), level);
    for (const r of a.pdf) this.add(document.querySelector(`.preg[data-reg="${r}"]`), level);
    document.querySelectorAll(`.cov[data-anchor="${CSS.escape(aid)}"], .cov-q[data-anchor="${CSS.escape(aid)}"]`).forEach((e) => this.add(e, level));
  },
  markNode(nid, level) {
    document.querySelectorAll(`.jrow[data-node="${CSS.escape(nid)}"]`).forEach((e) => {
      this.add(e, level);
      if (level === 'strong') for (let d = e.parentElement.closest('details'); d; d = d.parentElement.closest('details')) d.open = true;
    });
  },

  select(kind, id, from) {
    this.clear(false);
    const d = this.data;
    if (kind === 'node') {
      const n = d.nodes[id];
      if (!n) return;
      n.soft.forEach((a) => this.markAnchor(a, 'soft'));
      n.strong.forEach((a) => this.markAnchor(a, 'strong'));
      n.desc.forEach((i) => this.markNode(d.nodeIds[i], 'soft'));
      this.markNode(id, 'strong');
      document.querySelectorAll(`.jrow[data-node="${CSS.escape(id)}"]`).forEach((e) => e.classList.add('selected'));
    } else if (kind === 'anchor') {
      this.markAnchor(id, 'strong');
      (d.anchorSoft[id] || []).forEach((i) => this.markNode(d.nodeIds[i], 'soft'));
      (d.anchorStrong[id] || []).forEach((i) => this.markNode(d.nodeIds[i], 'strong'));
    } else if (kind === 'scn') {
      const s = d.scenarios[id];
      if (!s) return;
      s.soft.forEach((a) => this.markAnchor(a, 'soft'));
      s.strong.forEach((a) => this.markAnchor(a, 'strong'));
      s.nodes.forEach((i) => this.markNode(d.nodeIds[i], 'strong'));
      document.querySelector(`.scn[data-scn="${id}"]`)?.classList.add('selected');
    } else if (kind === 'many') {
      const s = JSON.parse(id);
      s.anchors.forEach((a) => this.markAnchor(a, 'strong'));
      s.nodes.forEach((n) => this.markNode(n, 'strong'));
    }
    this.current = { kind, id };
    if (from !== 'xml') this.reveal('#pane-xml .pane-body', '.xrow.hl-strong');
    if (from !== 'pdf') this.reveal('#pane-pdf .pane-body', '.preg.hl-strong');
    if (from !== 'json' && this.activeTab === 'logic') this.reveal('#pane-json .tab-logic', '.jrow.hl-strong');
    emitEvent('pv_select', { kind, id });
  },

  reveal(containerSel, itemSel) {
    const c = document.querySelector(containerSel);
    const el = c && c.querySelector(itemSel);
    if (!el) return false;
    const cr = c.getBoundingClientRect(), er = el.getBoundingClientRect();
    const opts = { behavior: 'smooth' };
    if (er.top < cr.top + 20 || er.bottom > cr.bottom - 20) opts.top = c.scrollTop + er.top - cr.top - cr.height / 3;
    if (er.left < cr.left || er.right > cr.right) opts.left = c.scrollLeft + er.left - cr.left - 20;
    if ('top' in opts || 'left' in opts) c.scrollTo(opts);
    return true;
  },
  scrollXml(line) {
    const c = document.querySelector('#pane-xml .pane-body');
    const el = document.getElementById('xl-' + line);
    if (!c || !el) return;
    el.classList.add('flash');
    setTimeout(() => el.classList.remove('flash'), 1200);
    c.scrollTo({ top: c.scrollTop + el.getBoundingClientRect().top - c.getBoundingClientRect().top - c.clientHeight / 3, behavior: 'smooth' });
  },

  // ---------------------------------------------------------------- tabs & filters
  activeTab: 'logic',
  tab(name) {
    this.activeTab = name;
    document.querySelectorAll('[data-tab]').forEach((b) => b.classList.toggle('on', b.dataset.tab === name));
    document.querySelectorAll('.tabpane').forEach((p) => p.classList.toggle('on', p.classList.contains('tab-' + name)));
  },
  filter(f) {
    document.querySelectorAll('.sf').forEach((b) => b.classList.toggle('on', b.dataset.f === f));
    document.querySelectorAll('.scn').forEach((r) => {
      r.style.display = f === 'all' || r.classList.contains(f) ? '' : 'none';
    });
  },
  zoomLevel: 1,
  zoom(step) {
    this.zoomLevel = step === 0 ? 1 : Math.min(3, Math.max(1, this.zoomLevel + step));
    document.querySelector('.pdf-pages').style.width = this.zoomLevel * 100 + '%';
    document.querySelector('.zoom-val').textContent = Math.round(this.zoomLevel * 100) + '%';
    const c = document.querySelector('#pane-pdf .pane-body .hl-strong');
    if (c) this.reveal('#pane-pdf .pane-body', '.preg.hl-strong');
  },
  expandAll(open) { document.querySelectorAll('.jtree details').forEach((d) => (d.open = open)); },
};

// Collapsible side menu, remembered between visits.
window.PVNav = {
  toggle() {
    const min = document.documentElement.classList.toggle('nav-min');
    localStorage.setItem('pv.nav', min ? 'min' : '');
  },
};
