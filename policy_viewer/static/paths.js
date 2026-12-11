// Pathways page: walk the XML state machine, browse it as a tree, or see the JSON logic as a graph.
window.PW = {
  m: null,
  view: 'walk',
  st: { sp: null, path: [], cur: null, draft: {}, done: null },

  init(m) {
    this.m = m;
    this.walkedKey = 'pw.walked.' + m.subset;
    document.addEventListener('click', (ev) => this.onClick(ev));
    document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') this.clearHl(); });
    this.wireGraph();
    this.renderWalk();
    this.refreshWalked();
    this.setView(localStorage.getItem('pw.view') || 'walk');
  },

  esc(s) { return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); },
  ic(n, cls = '') { return `<span class="material-icons pv-ic ${cls}">${n}</span>`; },

  // ---------------------------------------------------------------- views
  setView(v) {
    this.view = v;
    localStorage.setItem('pw.view', v);
    document.querySelectorAll('[data-view]').forEach((b) => b.classList.toggle('on', b.dataset.view === v));
    document.querySelectorAll('.pwview').forEach((p) => p.classList.toggle('on', p.id === 'pw-' + v));
    const head = { walk: ['Walkthrough', 'From the XML · answer each question to follow the algorithm'],
                   tree: ['Tree of pathways', 'From the XML · every route from each starting point to a decision'],
                   graph: ['Logic graph', 'From the JSON · one circle per criterion, one box per AND / OR / NOT'] }[v];
    document.getElementById('pw-head-t').textContent = head[0];
    document.getElementById('pw-head-s').textContent = head[1];
    if (v === 'graph' && !this.g.fitted) { this.g.fitted = true; requestAnimationFrame(() => this.fit()); }
  },

  onClick(ev) {
    const t = ev.target;
    const view = t.closest('[data-view]');
    if (view) { this.setView(view.dataset.view); return; }
    const act = t.closest('[data-act]');
    if (act) { this.act(act.dataset.act, act); ev.preventDefault(); return; }
    const reg = t.closest('.preg');
    if (reg) { this.pdfClick(reg.dataset.anchor); return; }
    const ch = t.closest('.wchoice');
    if (ch) { this.toggleChoice(ch.dataset.g, ch.dataset.v); return; }
    const row = t.closest('#pw-tree .trow');
    if (row) {
      if (t.closest('.chev')) return;
      if (row.tagName === 'SUMMARY' && !row.classList.contains('sp-row')) ev.preventDefault();
      this.selectRow(row);
      return;
    }
    const gn = t.closest('.gn');
    if (gn && !this.g.moved) { this.selectGraphNode(gn.dataset.node); return; }
  },

  act(a, el) {
    const s = this.st;
    if (a === 'start') this.start(+el.dataset.sp);
    else if (a === 'next') this.next();
    else if (a === 'back-to') this.backTo(+el.dataset.i);
    else if (a === 'undo') this.backTo(s.path.length - 1);
    else if (a === 'restart') this.start(s.sp);
    else if (a === 'home') { s.sp = null; this.clearHl(); this.renderWalk(); }
    else if (a === 'tree-open') document.querySelectorAll('#pw-tree details').forEach((d) => (d.open = true));
    else if (a === 'tree-close') document.querySelectorAll('#pw-tree details').forEach((d) => (d.open = d.classList.contains('sp') ? false : true));
    else if (a === 'reset-walked') { localStorage.removeItem(this.walkedKey); this.refreshWalked(); this.renderWalk(); }
    else if (a === 'g-in') this.zoomBy(1.25);
    else if (a === 'g-out') this.zoomBy(0.8);
    else if (a === 'g-fit') this.fit();
  },

  // ---------------------------------------------------------------- highlighting
  clearHl() {
    document.querySelectorAll('.hl-strong, .hl-soft').forEach((e) => e.classList.remove('hl-strong', 'hl-soft'));
    document.querySelectorAll('.selected').forEach((e) => e.classList.remove('selected'));
    document.querySelectorAll('.g-sel, .g-desc, .g-dim').forEach((e) => e.classList.remove('g-sel', 'g-desc', 'g-dim'));
  },
  markPdf(anchors, level) {
    for (const a of anchors) for (const r of this.m.anchors[a] || []) {
      const el = document.querySelector(`.preg[data-reg="${r}"]`);
      if (!el) continue;
      if (level === 'soft' && el.classList.contains('hl-strong')) continue;
      el.classList.remove('hl-soft');
      el.classList.add(level === 'strong' ? 'hl-strong' : 'hl-soft');
    }
  },
  revealPdf() { PV.reveal('#pane-pdf .pane-body', '.preg.hl-strong') || PV.reveal('#pane-pdf .pane-body', '.preg.hl-soft'); },

  selectRow(row) {
    this.clearHl();
    row.classList.add('selected');
    const an = (row.dataset.anchors || '').split(' ').filter(Boolean);
    this.markPdf(an, 'strong');
    this.revealPdf();
  },

  pdfClick(aid) {
    this.clearHl();
    this.markPdf([aid], 'strong');
    const has = (el) => (el.dataset.anchors || '').split(' ').includes(aid);
    if (this.view === 'tree') {
      let first = null;
      document.querySelectorAll('#pw-tree .trow[data-anchors]').forEach((r) => {
        if (!has(r)) return;
        r.classList.add('hl-strong');
        for (let d = r.closest('details'); d; d = d.parentElement.closest('details')) d.open = true;
        first = first || r;
      });
      if (first) PV.reveal('#pane-pw .pw-body', '#pw-tree .trow.hl-strong');
    } else if (this.view === 'graph') {
      const hits = [...document.querySelectorAll('.gn')].filter(has);
      if (hits.length) {
        document.querySelectorAll('.gn, .ge').forEach((e) => e.classList.add('g-dim'));
        hits.forEach((h) => { h.classList.remove('g-dim'); h.classList.add('g-sel'); });
        this.info(`${hits.length} JSON node${hits.length > 1 ? 's' : ''} use this part of the PDF.`);
      } else this.info('No JSON node cites this part of the PDF.');
    }
  },

  // ---------------------------------------------------------------- XML routing (mirrors engine._cond_holds)
  cond([op, val], chosen) {
    const vals = val.split(','), n = chosen.length;
    switch (op) {
      case 'EQ': return n === 1 && chosen[0] === val;
      case 'NE': return !(n === 1 && chosen[0] === val);
      case 'IN': return n === 1 && vals.includes(chosen[0]);
      case 'CHOICE': return vals.every((v) => chosen.includes(v));
      case 'NOTCHOICE': return !vals.some((v) => chosen.includes(v));
    }
    const k = parseInt(val, 10) || 0;
    return ({ NUMCHOICEGE: n >= k, NUMCHOICEGT: n > k, NUMCHOICELE: n <= k, NUMCHOICELT: n < k, NUMCHOICEEQ: n === k, NUMCHOICENE: n !== k })[op] ?? false;
  },
  route(g, chosen) { return this.m.questions[g].routes.find((r) => r.conds.every((c) => this.cond(c, chosen))) || null; },
  // JSON logic (mirrors pathways.evaluate)
  ev(e, ans) {
    if ('q' in e) return (ans[e.q] || []).includes(e.v);
    const vals = e.kids.map((k) => this.ev(k, ans));
    return ({ AND: vals.every(Boolean), OR: vals.some(Boolean), NONE: !vals.some(Boolean),
              ATLEAST: vals.filter(Boolean).length >= (e.k || 1) })[e.op] ?? false;
  },

  // ---------------------------------------------------------------- walkthrough
  start(i) {
    Object.assign(this.st, { sp: i, path: [], cur: this.m.start, draft: {}, done: null });
    this.autoForced();
    this.renderWalk();
  },
  forced() { return this.m.startingPoints[this.st.sp].forced; },
  autoForced() {
    const s = this.st, f = this.forced();
    while (s.cur && f[s.cur]) this.record(s.cur, f[s.cur].slice(), true);
  },
  record(g, chosen, forced) {
    const s = this.st;
    const r = this.route(g, chosen);
    const tgt = r ? r.target : 'STOP';
    s.path.push({ g, chosen, ri: r ? r.i : null, tgt, forced: !!forced });
    const seen = s.path.some((p) => 'Q:' + p.g === tgt);
    if (tgt.startsWith('Q:') && !seen && this.m.questions[tgt.slice(2)]) { s.cur = tgt.slice(2); s.done = null; }
    else { s.cur = null; s.done = tgt; this.markWalked(); }
  },
  toggleChoice(g, v) {
    const q = this.m.questions[g], d = this.st.draft;
    let cur = d[g] || [];
    if (q.type !== 'MULT') cur = [v];
    else {
      const ch = q.choices.find((c) => c.v === v);
      if (ch.x) cur = cur.includes(v) ? [] : [v];
      else {
        cur = cur.filter((x) => !q.choices.find((c) => c.v === x).x);
        cur = cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v];
      }
    }
    d[g] = cur;
    this.renderWalk();
  },
  next() {
    const s = this.st, g = s.cur, chosen = s.draft[g] || [];
    if (!g || !chosen.length) return;
    this.record(g, chosen, false);
    this.autoForced();
    this.renderWalk();
  },
  backTo(i) {
    const s = this.st;
    while (i >= 0 && s.path[i] && s.path[i].forced) i--;   // starting-point answers are fixed
    if (i < 0) { this.start(s.sp); return; }
    const p = s.path[i];
    s.path = s.path.slice(0, i);
    s.draft[p.g] = p.chosen.slice();
    s.cur = p.g;
    s.done = null;
    this.renderWalk();
  },
  leafKey() {
    const s = this.st, sp = this.m.startingPoints[s.sp];
    const segs = s.path.map((p) => {
      const q = this.m.questions[p.g];
      return q.type !== 'MULT' && !sp.grouped ? `${p.g}=${p.chosen[0]}` : `${p.g}#${p.ri === null ? 'x' : p.ri}`;
    });
    return `${s.sp}:${segs.join('/')}`;
  },
  walked() { try { return new Set(JSON.parse(localStorage.getItem(this.walkedKey) || '[]')); } catch { return new Set(); } },
  markWalked() {
    const w = this.walked();
    w.add(this.leafKey());
    localStorage.setItem(this.walkedKey, JSON.stringify([...w]));
    this.refreshWalked();
  },
  refreshWalked() {
    const w = this.walked();
    document.querySelectorAll('#pw-tree [data-leaf]').forEach((el) => el.classList.toggle('walked', w.has(el.dataset.leaf)));
    document.querySelectorAll('#pw-tree .walked-count').forEach((el) => {
      const sp = this.m.startingPoints[+el.dataset.sp];
      const n = sp.leaves.filter((l) => w.has(l.key)).length;
      el.innerHTML = `${n} / ${sp.leaves.length} walked`;
      el.classList.toggle('done', n === sp.leaves.length);
    });
  },

  jsonResult() {
    const ans = {};
    for (const p of this.st.path) ans[p.g] = p.chosen;
    const codes = new Set();
    for (const r of this.m.jsonRoots) if (this.ev(r.expr, ans)) r.codes.forEach((c) => codes.add(c));
    return [...codes].sort();
  },

  renderWalk() {
    const el = document.getElementById('pw-walk');
    const s = this.st, m = this.m, E = (x) => this.esc(x);
    if (s.sp === null) {
      const w = this.walked();
      const cards = m.startingPoints.map((sp) => {
        const n = sp.leaves.filter((l) => w.has(l.key)).length;
        const codes = sp.codes.map((c) => `<span class="code-chip">${E(c)}</span>`).join('');
        const pre = sp.prereq.length ? `<div class="spc-pre">${this.ic('subdirectory_arrow_right')}after ${sp.prereq.map(([g]) => 'GQID ' + g).join(', ')}</div>` : '';
        return `<button class="sp-card" data-act="start" data-sp="${sp.id}">
          <span class="spn">${sp.id + 1}</span>
          <div class="spc-body"><div class="spc-q">${E(sp.sub)}${sp.gqid ? ` · GQID ${E(sp.gqid)}` : ''}</div>
          <div class="spc-t">${E(sp.title)}</div>${pre}
          <div class="spc-meta">${sp.leaves.length} outcome${sp.leaves.length === 1 ? '' : 's'} · ${sp.met} criteria met${codes ? ' · approves ' + codes : ''}</div></div>
          <div class="spc-prog ${n === sp.leaves.length ? 'done' : ''}">${n}/${sp.leaves.length}<small>walked</small></div>
          ${this.ic('chevron_right', 'spc-go')}</button>`;
      }).join('');
      el.innerHTML = `<div class="walk"><div class="walk-intro"><b>Choose a starting point.</b> Each is a distinct way into the policy, chosen
        from the clinical context. You will then answer one question at a time, exactly as the XML routes it, until you reach a decision.</div>
        <div class="sp-cards">${cards}</div></div>`;
      return;
    }
    const sp = m.startingPoints[s.sp];
    const steps = s.path.map((p, i) => {
      const q = m.questions[p.g];
      const ans = p.chosen.map((v) => q.choices.find((c) => c.v === v)?.t || v);
      const route = p.ri !== null ? q.routes[p.ri].text : 'no rule matches';
      return `<div class="wdone ${p.forced ? 'is-forced' : ''}" ${p.forced ? '' : `data-act="back-to" data-i="${i}"`} title="${p.forced ? 'Starting point' : 'Change this answer'}">
        <span class="wnum">${i + 1}</span><div class="wd-body"><div class="wd-q"><span class="gq">GQID ${E(p.g)}</span>${E(q.title)}</div>
        <div class="wd-a">${ans.map((a) => `<span class="wans">${E(a)}</span>`).join('')}${p.forced ? '<span class="forced">starting point</span>' : ''}</div>
        <div class="wd-r">${this.ic('call_split')}XML rule: ${E(route)} → ${E(m.targets[p.tgt])}</div></div>
        ${p.forced ? '' : this.ic('edit', 'wd-edit')}</div>`;
    }).join('');
    let body = '';
    if (s.cur) {
      const g = s.cur, q = m.questions[g], d = s.draft[g] || [];
      const choices = q.choices.map((c) => {
        const on = d.includes(c.v);
        const note = on && q.notes[c.v] ? `<div class="wnote">${this.ic('sticky_note_2')}${E(q.notes[c.v])}</div>` : '';
        const box = q.type === 'MULT' ? (on ? 'check_box' : 'check_box_outline_blank') : (on ? 'radio_button_checked' : 'radio_button_unchecked');
        return `<div class="wchoice ${on ? 'on' : ''}" data-g="${E(g)}" data-v="${E(c.v)}">${this.ic(box, 'wbox')}
          <div><div>${E(c.t)}${c.x ? ' <span class="excl">only on its own</span>' : ''}</div>${note}</div><span class="cv">${E(c.v)}</span></div>`;
      }).join('');
      const rules = q.routes.map((r) => `<li>${E(r.text)} → <b>${E(m.targets[r.target])}</b></li>`).join('');
      body = `<div class="wcard"><div class="wnum big">${s.path.length + 1}</div>
        <div class="wc-head"><span class="gq">GQID ${E(g)}</span><div class="wc-t">${E(q.title)}</div><div class="wc-h">${E(q.hint)}</div></div>
        <div class="wchoices">${choices}</div>
        <details class="wrules"><summary>${this.ic('rule')}How the XML routes this question</summary><ul>${rules}</ul></details>
        <div class="wc-foot">${s.path.some((p) => !p.forced) ? `<button class="btn-ghost" data-act="undo">${this.ic('arrow_back')}Back</button>` : ''}
        <button class="btn-primary" data-act="next" ${d.length ? '' : 'disabled'}>Continue${this.ic('arrow_forward')}</button></div></div>`;
    } else if (s.done) {
      const tgt = s.done, rec = tgt.startsWith('R:') ? m.recs[tgt.slice(2)] : null;
      const xmlCodes = rec && rec.met ? rec.codes.slice().sort() : [];
      const jsonCodes = this.jsonResult();
      const agree = JSON.stringify(xmlCodes) === JSON.stringify(jsonCodes);
      const cls = rec ? (rec.met ? 'met' : 'notmet') : 'stop';
      const title = rec ? (rec.met ? 'Criteria met' : 'Criteria not met') : (tgt === 'STOP' ? 'No XML rule matches' : 'Loops back');
      const codes = xmlCodes.map((c) => `<span class="code-chip">${E(c)}</span>`).join('');
      body = `<div class="wdecision ${cls}">${this.ic(rec ? (rec.met ? 'verified' : 'do_not_disturb_on') : 'pan_tool', 'wdi')}
        <div><div class="wdec-t">${title}</div><div class="wdec-s">${rec ? `GRID ${E(tgt.slice(2))} · ${E(rec.name)}` : E(m.targets[tgt] || '')}</div>
        ${codes ? `<div class="wdec-c">Approves ${codes}</div>` : ''}
        <div class="wjson ${agree ? 'ok' : 'bad'}">${this.ic(agree ? 'done_all' : 'error')}${agree
          ? `The JSON gives the same result for these answers${jsonCodes.length ? ' (approves ' + E(jsonCodes.join(', ')) + ')' : ' (nothing approved)'}.`
          : `The JSON gives a different result: ${jsonCodes.length ? 'approves ' + E(jsonCodes.join(', ')) : 'nothing approved'}.`}</div></div></div>
        <div class="wc-foot"><button class="btn-ghost" data-act="undo">${this.ic('arrow_back')}Change last answer</button>
        <button class="btn-ghost" data-act="restart">${this.ic('replay')}Walk this starting point again</button>
        <button class="btn-primary" data-act="home">${this.ic('alt_route')}Other starting points</button></div>`;
    }
    const n = sp.leaves.filter((l) => this.walked().has(l.key)).length;
    el.innerHTML = `<div class="walk"><div class="wtop"><button class="btn-link" data-act="home">${this.ic('arrow_back')}Starting points</button>
      <span class="spn">${sp.id + 1}</span><div class="wtop-t">${E(sp.title)}</div><span class="wprog">${n}/${sp.leaves.length} outcomes walked</span></div>
      <div class="wsteps">${steps}</div>${body}</div>`;
    this.highlightWalk();
  },

  highlightWalk() {
    this.clearHl();
    const s = this.st, strong = [], soft = [];
    for (const p of s.path) {
      soft.push('Q:' + p.g);
      p.chosen.forEach((v) => strong.push(`C:${p.g}=${v}`));
      if (p.ri !== null) strong.push(`A:${p.g}:${p.ri}`);
    }
    if (s.cur) {
      strong.length = 0;
      soft.length = 0;
      soft.push('Q:' + s.cur);
      (s.draft[s.cur] || []).forEach((v) => strong.push(`C:${s.cur}=${v}`));
      if (!strong.length) strong.push('Q:' + s.cur);
    } else if (s.done && s.done.startsWith('R:')) strong.push(s.done);
    this.markPdf(soft, 'soft');
    this.markPdf(strong, 'strong');
    this.revealPdf();
  },

  // ---------------------------------------------------------------- graph
  g: { x: 0, y: 0, k: 1, fitted: false, moved: false },
  applyG() { document.getElementById('pw-vp')?.setAttribute('transform', `translate(${this.g.x},${this.g.y}) scale(${this.g.k})`); },
  fit() {
    const svg = document.getElementById('pw-svg');
    if (!svg) return;
    const w = +svg.dataset.w, h = +svg.dataset.h, cw = svg.clientWidth, ch = svg.clientHeight;
    if (!cw || !ch) return;
    const k = Math.min(cw / w, ch / h) * 0.96;
    Object.assign(this.g, { k, x: (cw - w * k) / 2, y: (ch - h * k) / 2 });
    this.applyG();
  },
  zoomBy(f, cx, cy) {
    const svg = document.getElementById('pw-svg');
    if (cx === undefined) { cx = svg.clientWidth / 2; cy = svg.clientHeight / 2; }
    const k = Math.min(4, Math.max(0.15, this.g.k * f));
    this.g.x = cx - (cx - this.g.x) * (k / this.g.k);
    this.g.y = cy - (cy - this.g.y) * (k / this.g.k);
    this.g.k = k;
    this.applyG();
  },
  wireGraph() {
    const svg = document.getElementById('pw-svg');
    if (!svg) return;
    svg.addEventListener('wheel', (e) => {
      e.preventDefault();
      const r = svg.getBoundingClientRect();
      this.zoomBy(e.deltaY < 0 ? 1.12 : 1 / 1.12, e.clientX - r.left, e.clientY - r.top);
    }, { passive: false });
    let drag = null;
    svg.addEventListener('mousedown', (e) => { drag = { x: e.clientX, y: e.clientY, gx: this.g.x, gy: this.g.y }; this.g.moved = false; });
    window.addEventListener('mousemove', (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) { this.g.moved = true; svg.classList.add('panning'); }
      this.g.x = drag.gx + dx; this.g.y = drag.gy + dy;
      this.applyG();
    });
    window.addEventListener('mouseup', () => { drag = null; svg.classList.remove('panning'); setTimeout(() => (this.g.moved = false), 0); });
    svg.addEventListener('click', (e) => { if (!e.target.closest('.gn') && !this.g.moved) { this.clearHl(); this.info(); } });
  },
  info(html) {
    const el = document.getElementById('pw-ginfo');
    if (el) el.innerHTML = html || 'Click a circle or a gate to see what it checks and where it is in the PDF. Drag to pan, scroll to zoom.';
  },
  selectGraphNode(nid) {
    this.clearHl();
    const adj = this.m.graph, desc = new Set(), stack = [nid];
    while (stack.length) for (const c of adj[stack.pop()] || []) if (!desc.has(c)) { desc.add(c); stack.push(c); }
    const keep = new Set([nid, ...desc]);
    document.querySelectorAll('.gn').forEach((n) => {
      const id = n.dataset.node;
      n.classList.add(id === nid ? 'g-sel' : desc.has(id) ? 'g-desc' : 'g-dim');
    });
    document.querySelectorAll('.ge').forEach((e) => {
      if (!(keep.has(e.dataset.from) && keep.has(e.dataset.to))) e.classList.add('g-dim');
    });
    const el = document.querySelector(`.gn[data-node="${CSS.escape(nid)}"]`);
    const an = (el?.dataset.anchors || '').split(' ').filter(Boolean);
    this.markPdf(an, 'strong');
    this.revealPdf();
    const tip = el?.querySelector('title')?.textContent || nid;
    this.info(`<b>${this.esc(tip).replace(/\n/g, '</b><br>')}${tip.includes('\n') ? '' : '</b>'}`
      + `<div class="gi-sub">${desc.size ? `Combines ${desc.size} node${desc.size > 1 ? 's' : ''} below it · ` : ''}`
      + `${an.length ? 'highlighted in the PDF' : 'not in the PDF'}</div>`);
  },
};
