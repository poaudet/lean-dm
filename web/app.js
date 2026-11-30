// web/app.js — Front-end client for lean-dm
const $ = id => document.getElementById(id);
let state = null, busy = false, currentTab = 'led', lastSent = '', abortCtrl = null, streamTimer = null;
const sideDirty = new Set();
const sideSaved = {};
const sideSaving = new Set();
let notesRequest = 0;

// Safe markdown parser
function esc(s) {
  return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function md(t) {
  t = esc(t);
  const lines = t.split('\n');
  let out = '', inList = false;
  for (let l of lines) {
    if (/^#{1,3} /.test(l)) {
      if (inList) { out += '</ul>'; inList = false; }
      const n = l.match(/^#+/)[0].length;
      out += `<h${n}>${l.replace(/^#+ /, '')}</h${n}>`;
    } else if (/^[-*] /.test(l)) {
      if (!inList) { out += '<ul>'; inList = true; }
      out += `<li>${l.slice(2)}</li>`;
    } else if (/^---+$/.test(l)) {
      if (inList) { out += '</ul>'; inList = false; }
      out += '<hr>';
    } else if (l.trim() === '') {
      if (inList) { out += '</ul>'; inList = false; }
    } else {
      if (inList) { out += '</ul>'; inList = false; }
      out += `<p>${l}</p>`;
    }
  }
  if (inList) out += '</ul>';
  return out
    .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
    .replace(/\*(.+?)\*/g, '<i>$1</i>');
}

// Toasts
function toast(msg, type = '') {
  let c = $('toast-container');
  if (!c) {
    c = document.createElement('div');
    c.id = 'toast-container';
    c.className = 'toast-container';
    document.body.appendChild(c);
  }
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = msg;
  c.appendChild(el);
  setTimeout(() => el.classList.add('show'), 10);
  setTimeout(() => {
    el.classList.remove('show');
    setTimeout(() => el.remove(), 250);
  }, 4000);
}

// Log & Messages
function addMsg(cls, text) {
  const d = document.createElement('div');
  d.className = 'msg ' + cls;
  if (cls === 'dm') d.innerHTML = md(text);
  else d.textContent = text;
  $('log').appendChild(d);
  toBottom();
  return d;
}

function toBottom() {
  const l = $('log');
  l.scrollTop = l.scrollHeight;
}

function renderLog(s) {
  const log = $('log');
  log.innerHTML = '';
  if (!s.history || !s.history.length) {
    addMsg('dm', 'New campaign — open with your character concept and the scene you want. This first message is pinned as your character; add the world lore in the Premise panel.');
    return;
  }
  const folded = s.folded || 0;
  const historyStart = s.history_start || 0;
  s.history.forEach((m, idx) => {
    const absoluteIdx = historyStart + idx;
    if (folded > 0 && absoluteIdx === folded) {
      const div = document.createElement('div');
      div.className = 'fold-marker';
      div.textContent = 'folded above into chapters';
      log.appendChild(div);
    }
    const msgEl = addMsg(m.role === 'user' ? 'user' : 'dm', m.content);
    if (m.role !== 'user') addPictureControls(msgEl, absoluteIdx, idx === s.history.length - 1, s);
  });
  toBottom();
}

function addPictureControls(msgEl, index, isLatest, s) {
  const hasPicture = (s.scene_indices || []).indexOf(index) !== -1;
  if (!hasPicture && !(isLatest && s.image_enabled)) return;
  const bar = document.createElement('div');
  bar.className = 'picture-bar';
  const button = document.createElement('button');
  button.className = 'ghost';
  if (hasPicture) {
    button.textContent = 'Show picture';
    button.addEventListener('click', () => showPicture(msgEl, index));
  } else {
    button.textContent = 'Illustrate this scene';
    button.addEventListener('click', () => illustrate(index, button));
  }
  bar.appendChild(button);
  msgEl.appendChild(bar);
}

function illustrate(index, button) {
  button.disabled = true;
  button.textContent = 'Making the picture…';
  const restore = () => { button.disabled = false; button.textContent = 'Illustrate this scene'; };
  fetch('/api/scene/' + index, { method: 'POST' })
    .then(r => r.json().then(d => ({ ok: r.ok, d })))
    .then(({ ok, d }) => {
      if (ok && d.ok) { toast('Picture ready', 'success'); return refresh(true); }
      toast(d.error || 'Could not make the picture', 'err');
      restore();
    })
    .catch(() => { toast('Could not make the picture', 'err'); restore(); });
}

function showPicture(msgEl, index) {
  const open = msgEl.querySelector('.picture-panel');
  if (open) { open.remove(); return; }
  const panel = document.createElement('div');
  panel.className = 'picture-panel';
  const img = document.createElement('img');
  img.src = '/api/scene/' + index + '/image';
  img.alt = 'Picture of this scene';
  img.style.maxWidth = '100%';
  const details = document.createElement('details');
  const summary = document.createElement('summary');
  summary.textContent = 'How this picture was described (read-only)';
  const promptText = document.createElement('pre');
  promptText.style.whiteSpace = 'pre-wrap';
  details.append(summary, promptText);
  const qa = document.createElement('div');
  const askRow = document.createElement('div');
  const question = document.createElement('input');
  question.placeholder = 'Ask about this scene (the picture cannot be changed)';
  question.maxLength = 500;
  question.style.width = '70%';
  const ask = document.createElement('button');
  ask.className = 'ghost';
  ask.textContent = 'Ask';
  askRow.append(question, ask);
  const addQa = (q, a) => {
    const row = document.createElement('p');
    const who = document.createElement('strong');
    who.textContent = q;
    row.append(who, document.createElement('br'), document.createTextNode(a));
    qa.appendChild(row);
  };
  ask.addEventListener('click', () => {
    const text = question.value.trim();
    if (!text) return;
    ask.disabled = true;
    fetch('/api/scene/' + index + '/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: text })
    }).then(r => r.json().then(d => ({ ok: r.ok, d }))).then(({ ok, d }) => {
      if (ok && d.ok) { addQa(text, d.answer); question.value = ''; }
      else toast(d.error || 'Could not get an answer', 'err');
    }).catch(() => toast('Could not get an answer', 'err'))
      .finally(() => { ask.disabled = false; });
  });
  panel.append(img, details, qa, askRow);
  msgEl.appendChild(panel);
  fetch('/api/scene/' + index).then(r => r.json()).then(d => {
    if (!d.scene) return;
    promptText.textContent = d.scene.prompt || '';
    (d.scene.qa || []).forEach(item => addQa(item.q, item.a));
  }).catch(() => {});
}

// Context meter update
function updateMeter(s) {
  const track = $('meter-track'), fill = $('meter-fill'), cached = $('meter-cached');
  if (!track || !fill) return;
  const budget = s.ctx_budget_tok || 350000;
  const est = s.est_tokens || 0;
  const pct = Math.min(100, Math.round((est / budget) * 100));
  fill.style.width = pct + '%';
  if (s.cached && s.prompt_tokens) {
    const cPct = Math.min(100, Math.round((s.cached / budget) * 100));
    cached.style.width = cPct + '%';
  } else {
    cached.style.width = '0%';
  }
}

// Tabs & Sidebar
function setTab(t) {
  if ((sideDirty.size || sheetDirty) && t !== currentTab) {
    toast('Save your sidebar edits before changing tabs', 'err');
    return;
  }
  currentTab = t;
  ['prem', 'sum', 'led', 'notes', 'aud'].forEach(x => {
    const el = $('t-' + x);
    if (el) el.classList.toggle('on', x === t);
  });
  document.querySelectorAll('[data-panel]').forEach(panel => {
    panel.hidden = panel.dataset.panel !== t;
  });
  renderSide();
}

function initSide() {
  const f = $('side-content');
  f.innerHTML = `
    <div data-panel="prem" hidden>
      <h3>Character</h3>
      <textarea id="prem-char" rows="6" style="width:100%" placeholder="Who the player is: name, background, goals, what they carry..."></textarea>
      <button data-action="save-character">Save Character</button>
      <button class="ghost" data-action="library-character">Save to library</button>
      <h3 style="margin-top:16px">Lore</h3>
      <textarea id="prem-lore" rows="10" style="width:100%" placeholder="The world: setting, factions, history, the rules of the place..."></textarea>
      <button data-action="save-lore">Save Lore</button>
      <button class="ghost" data-action="library-lore">Save to library</button>
      <h3 style="margin-top:16px">Character sheet</h3>
      <p class="hint">Pinned fields steer the narration. Unpinned fields stay on this screen only.</p>
      <div id="sheet-editor"></div>
      <h3 style="margin-top:16px">Style Notes</h3>
      <textarea id="style-notes-text" rows="4" style="width:100%" placeholder="Custom writing style instructions..."></textarea>
      <button class="ghost" data-action="save-style">Save Style Notes</button>
    </div>
    <div data-panel="sum" id="summary-content" hidden></div>
    <div data-panel="led">
      <div style="display:flex;gap:6px;flex-wrap:wrap">
        <input id="ledger-search" placeholder="Search entries…" style="flex:1">
        <select id="ledger-filter">
          <option value="all">All kinds</option>
          ${['player','person','place','item','promise','clock','rule','thread'].map(k=>`<option value="${k}">${k}</option>`).join('')}
        </select>
        <button class="ghost" data-action="rebuild">Rebuild</button>
      </div>
      <div id="ledger-items" style="margin-top:10px"></div>
    </div>
    <div data-panel="notes" hidden>
      <div style="display:flex;gap:8px;margin-bottom:8px">
        <button class="ghost" data-action="insert-ooc">Insert // prefix</button>
      </div>
      <div id="notes-items"></div>
    </div>
    <div data-panel="aud" hidden>
      <div style="display:flex;gap:8px;margin-bottom:8px">
        <button class="ghost" data-action="audit">Run Continuity Audit</button>
      </div>
      <div id="audit-content"></div>
    </div>
  `;
}

const SHEET_PINNED_LIMIT = 1500;
let sheetFields = [];
let sheetDirty = false;
let lastSheetJson = null; // null until the first render, so an empty sheet still shows its editor

function sheetPinnedSize() {
  return sheetFields.filter(f => f.pinned).reduce((n, f) => n + f.label.length + f.text.length + 4, 0);
}

function updateSheetStatus() {
  const status = $('sheet-status');
  if (!status) return;
  const size = sheetPinnedSize();
  status.textContent = 'Pinned: ' + size + ' of ' + SHEET_PINNED_LIMIT + ' characters';
  status.style.color = size > SHEET_PINNED_LIMIT ? 'red' : '';
}

function renderSheetEditor() {
  const holder = $('sheet-editor');
  if (!holder) return;
  holder.innerHTML = '';
  sheetFields.forEach((field, index) => {
    const card = document.createElement('div');
    card.style.cssText = 'border:1px solid #444;padding:6px;margin-bottom:6px';
    const label = document.createElement('input');
    label.placeholder = 'Label (e.g. Trait, Goal)';
    label.maxLength = 60;
    label.style.width = '100%';
    label.value = field.label;
    label.addEventListener('input', () => { field.label = label.value; sheetDirty = true; updateSheetStatus(); });
    const text = document.createElement('textarea');
    text.rows = 2;
    text.maxLength = 600;
    text.style.width = '100%';
    text.value = field.text;
    text.addEventListener('input', () => { field.text = text.value; sheetDirty = true; updateSheetStatus(); });
    const pinLabel = document.createElement('label');
    const pin = document.createElement('input');
    pin.type = 'checkbox';
    pin.checked = field.pinned;
    pin.addEventListener('change', () => { field.pinned = pin.checked; sheetDirty = true; renderSheetEditor(); });
    pinLabel.append(pin, ' pinned (steers the narration)');
    const remove = document.createElement('button');
    remove.className = 'ghost';
    remove.textContent = 'Remove';
    remove.addEventListener('click', () => { sheetFields.splice(index, 1); sheetDirty = true; renderSheetEditor(); });
    card.append(label, text, pinLabel, remove);
    holder.appendChild(card);
  });
  const status = document.createElement('p');
  status.id = 'sheet-status';
  const add = document.createElement('button');
  add.className = 'ghost';
  add.textContent = 'Add field';
  add.addEventListener('click', () => { sheetFields.push({ label: '', text: '', pinned: false }); sheetDirty = true; renderSheetEditor(); });
  const save = document.createElement('button');
  save.textContent = 'Save sheet';
  save.addEventListener('click', saveSheet);
  const appearance = document.createElement('button');
  appearance.className = 'ghost';
  appearance.textContent = 'Add appearance';
  appearance.addEventListener('click', () => { sheetFields.push({ label: 'Appearance', text: '', pinned: true }); sheetDirty = true; renderSheetEditor(); });
  holder.append(status, add, appearance, save);
  updateSheetStatus();
}

function saveSheet() {
  if (sheetPinnedSize() > SHEET_PINNED_LIMIT) { toast('Pinned fields are too long', 'err'); return; }
  const fields = sheetFields.map(f => ({ label: f.label.trim(), text: f.text.trim(), pinned: f.pinned }));
  fetch('/api/sheet', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ fields })
  }).then(r => r.json().then(d => ({ ok: r.ok, d }))).then(({ ok, d }) => {
    if (ok && d.ok) {
      sheetDirty = false;
      toast('Character sheet saved', 'success');
      return refresh(false);
    }
    toast(d.error || 'Failed to save the sheet', 'err');
  }).catch(() => toast('Failed to save the sheet', 'err'));
}

function renderSide() {
  if (!state) return;
  const incomingSheet = JSON.stringify(state.sheet || []);
  if (!sheetDirty && incomingSheet !== lastSheetJson) {
    lastSheetJson = incomingSheet;
    sheetFields = JSON.parse(incomingSheet);
    renderSheetEditor();
  }
  for (const [id, value] of [['prem-char', state.character || ''], ['prem-lore', state.lore || ''], ['style-notes-text', state.style_notes || '']]) {
    const el = $(id);
    if (!sideDirty.has(id) && document.activeElement !== el) {
      el.value = value;
      sideSaved[id] = value;
    }
  }
  if (!$('summary-content').contains(document.activeElement)) {
    $('summary-content').innerHTML = md(state.summary || '(empty — the narrator sees the full history; chapters start when it passes the fold budget)');
  }
  if (!$('audit-content').contains(document.activeElement)) {
    $('audit-content').innerHTML = md(state.audit || '(none yet — press “run audit”)');
  }
  renderLedgerTab();
  if (currentTab === 'notes') renderNotesTab();
}

function renderLedgerTab() {
  const L = state.ledger || [];
  const filterKind = $('ledger-filter').value;
  const search = $('ledger-search').value.toLowerCase();

  const container = $('ledger-items');
  if (container.contains(document.activeElement)) return;
  container.innerHTML = '';
  const filtered = L.filter(e => {
    if (filterKind !== 'all' && (e.kind || 'thread') !== filterKind) return false;
    if (search && !(e.name||'').toLowerCase().includes(search) && !(e.state||'').toLowerCase().includes(search)) return false;
    return true;
  });

  if (!filtered.length) {
    container.innerHTML = '<p style="color:var(--text-muted)">(No matching ledger entries)</p>';
    return;
  }

  filtered.forEach(e => {
    const item = document.createElement('div');
    item.style.padding = '8px';
    item.style.border = '1px solid var(--border)';
    item.style.borderRadius = '8px';
    item.style.marginBottom = '6px';
    item.style.background = 'var(--bg)';
    item.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center">
        <b>${esc(e.name || e.id)}</b>
        <span style="font-size:0.75em;color:var(--text-muted)">${esc(e.kind || 'thread')}${e.pinned ? ' 📌' : ''}</span>
      </div>
      <div style="font-size:0.85em;margin:4px 0">${esc(e.state || '')}</div>
      <div style="display:flex;gap:4px;font-size:0.75em">
        <button class="ghost" style="padding:2px 6px" data-action="pin-ledger" data-id="${esc(e.id)}" data-pinned="${!e.pinned}">${e.pinned ? 'Unpin' : 'Pin'}</button>
        <button class="ghost" style="padding:2px 6px" data-action="delete-ledger" data-id="${esc(e.id)}">Delete</button>
      </div>
    `;
    container.appendChild(item);
  });
}

function renderNotesTab(force = false) {
  const request = ++notesRequest;
  fetch('/api/notes').then(r => r.json()).then(data => {
    if (request !== notesRequest || currentTab !== 'notes') return;
    if (!force && $('notes-items').contains(document.activeElement)) return;
    const notes = data.notes || [];
    let h = '';
    if (data.routing === false) {
      h += '<div style="padding:10px;border:1px solid #b58900;border-radius:8px;margin-bottom:10px;font-size:0.85em">'
        + '<strong>OOC note routing is off.</strong> Messages starting with // are sent to the story as normal play, '
        + 'not answered here. Turn it on in <a href="/config">Settings</a> (Notes).</div>';
    }
    if (!notes.length) {
      h += '<p style="color:var(--text-muted)">(No OOC notes yet. Use //, ooc:, or note to dm: in the chat input.)</p>';
    } else {
      notes.slice().reverse().forEach(n => {
        h += `
          <div style="padding:10px;border:1px solid var(--border);border-radius:8px;margin-bottom:8px;background:var(--bg)">
            <div style="font-weight:600;font-size:0.85em;color:var(--accent-light)">${esc(n.q)}</div>
            <div style="font-size:0.85em;margin:6px 0">${esc(n.a)}</div>
            <div style="display:flex;justify-content:space-between;align-items:center;margin-top:6px">
              <span style="font-size:0.75em;color:var(--text-muted)">${new Date((n.ts || 0) * 1000).toLocaleTimeString()}</span>
              ${n.canon ? '<span style="font-size:0.75em;color:var(--success)">✓ Canon</span>' : `<button class="ghost" style="padding:3px 8px;font-size:0.75em" data-action="make-canon" data-id="${esc(n.id)}">Make Canon</button>`}
            </div>
          </div>
        `;
      });
    }
    $('notes-items').innerHTML = h;
  }).catch(() => toast('Failed to load notes', 'err'));
}

function insertOOC() {
  const i = $('in');
  i.value = '// ' + i.value.replace(/^(\/\/|ooc:|note to dm:)\s*/i, '');
  i.focus();
}

function makeCanon(id) {
  fetch('/api/notes/' + encodeURIComponent(id) + '/canon', { method: 'POST' }).then(r => r.json()).then(d => {
    if (d.ok) {
      toast('Made canon successfully', 'success');
      return refresh(false).then(() => {
        if (currentTab === 'notes') renderNotesTab(true);
      });
    } else {
      toast(d.error || 'Failed to make canon', 'err');
    }
  }).catch(() => toast('Failed to make canon', 'err'));
}

function updateSideDirty(id) {
  if (sideSaving.has(id) || $(id).value !== sideSaved[id]) sideDirty.add(id);
  else sideDirty.delete(id);
}

function saveCanonPart(id, endpoint, label) {
  if (sideSaving.has(id)) return;
  const text = $(id).value;
  sideSaving.add(id);
  updateSideDirty(id);
  fetch(endpoint, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text })
  }).then(r => r.json()).then(d => {
    if (d.ok) {
      sideSaved[id] = text;
      toast(label + ' saved', 'success');
      return refresh(false);
    }
    else toast(d.error || 'Failed to save', 'err');
  }).catch(() => toast('Failed to save ' + label.toLowerCase(), 'err')).finally(() => {
    sideSaving.delete(id);
    updateSideDirty(id);
  });
}

function saveCharacter() { saveCanonPart('prem-char', '/api/character', 'Character'); }
function saveLore() { saveCanonPart('prem-lore', '/api/lore', 'Lore'); }

function saveToLibrary(kind, id) {
  const text = $(id).value.trim();
  if (!text) { toast('Nothing to save', 'err'); return; }
  const name = (prompt('Save this ' + kind + ' to the library as:') || '').trim();
  if (!name) return;
  const send = overwrite => fetch('/api/library', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ kind, name, text, overwrite })
  }).then(r => r.json().then(d => ({ status: r.status, d })));
  const finish = ({ d }) => {
    if (d.ok) toast('Saved to library as ' + d.name, 'success');
    else toast(d.error || 'Failed to save to the library', 'err');
  };
  send(false).then(res => {
    if (res.status === 409 && confirm('A ' + kind + ' named "' + name + '" is already in the library. Overwrite it?')) {
      return send(true).then(finish);
    }
    finish(res);
  }).catch(() => toast('Failed to save to the library', 'err'));
}

function saveStyleNotes() {
  if (sideSaving.has('style-notes-text')) return;
  const notes = $('style-notes-text').value;
  sideSaving.add('style-notes-text');
  updateSideDirty('style-notes-text');
  fetch('/api/config?scope=campaign', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ changes: { style_notes: notes } })
  }).then(r => r.json()).then(d => {
    if (d.ok) {
      sideSaved['style-notes-text'] = notes;
      toast('Style notes saved', 'success');
      return refresh(false);
    }
    else toast('Failed to save style notes', 'err');
  }).catch(() => toast('Failed to save style notes', 'err')).finally(() => {
    sideSaving.delete('style-notes-text');
    updateSideDirty('style-notes-text');
  });
}

function pinLedger(id, pinned) {
  fetch('/api/ledger', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action: 'pin', id, pinned })
  }).then(r => r.json()).then(d => {
    if (d.ok) refresh(false);
  });
}

function deleteLedger(id) {
  if (!confirm('Delete ledger entry ' + id + '?')) return;
  fetch('/api/ledger', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action: 'delete', id })
  }).then(r => r.json()).then(d => {
    if (d.ok) refresh(false);
  });
}

// Refresh state
function refresh(full = true) {
  return fetch('/api/state').then(r => r.json()).then(s => {
    state = s;
    $('tn').textContent = s.turns || 0;
    $('ctx').textContent = s.ctx || '';
    $('warn').textContent = s.configured ? '' : '⚠ not configured — open ⚙ config';
    if (s.auth_warning) {
      $('auth-warn-banner').style.display = 'block';
      $('auth-warn-banner').textContent = s.auth_warning;
    } else {
      $('auth-warn-banner').style.display = 'none';
    }

    // Arc chip
    const chip = $('arc-chip');
    if (chip) {
      if (s.arc_chip) {
        chip.style.display = 'inline-block';
        chip.textContent = s.arc_chip;
      } else {
        chip.style.display = 'none';
      }
    }

    // Quick controls sync
    if ($('qc-diff') && s.difficulty) $('qc-diff').value = s.difficulty;
    if ($('qc-preset') && s.style_presets) {
      $('qc-preset').innerHTML = s.style_presets.map(n => '<option value="' + n + '">' + (n === 'none' ? 'preset: none' : n) + '</option>').join('');
    }
    if ($('qc-preset') && s.style_preset) $('qc-preset').value = s.style_preset;

    // Undo / Retry guards
    const btnUndo = $('btn-undo'), btnRetry = $('btn-retry');
    if (btnUndo) {
      btnUndo.disabled = (s.can_undo === false);
      btnUndo.title = s.undo_blocked_reason || '';
    }
    if (btnRetry) {
      btnRetry.disabled = (s.can_retry === false);
      btnRetry.title = s.retry_blocked_reason || '';
    }

    // Retry shorter button: show when overlong or shape not ok
    const btnRetryShorter = $('btn-retry-shorter');
    if (btnRetryShorter) {
      const show = s.overlong || s.shape_ok === false;
      btnRetryShorter.style.display = show ? 'inline-block' : 'none';
      btnRetryShorter.title = show ? 'Retry with a shorter reply (0.7x budget)' : '';
    }

    const j = s.job;
    $('job').textContent = j && j.running ? ('⏳ ' + j.name + '…') : (j && j.name ? (j.name + ': ' + j.msg) : '');
    updateMeter(s);
    if (full) renderLog(s);
    renderSide();
  });
}

// Sending turns with SSE streaming
function send() {
  const i = $('in'), t = i.value.trim();
  if (!t || busy) return;
  busy = true;
  lastSent = t;
  i.value = '';
  i.style.height = '44px';

  const u = addMsg('user', t);
  const w = addMsg('dm', '…');
  $('btn-stop').style.display = 'inline-flex';

  abortCtrl = new AbortController();
  let fullText = '';
  let oocTurn = false;     // OOC answers are not in history; keep them on screen
  let committed = false;   // set once the server reports the exchange is saved
  let stageEl = document.createElement('span');
  stageEl.style.fontSize = '0.85em';
  stageEl.style.color = 'var(--text-muted)';
  w.innerHTML = '';
  w.appendChild(stageEl);

  let startT = Date.now();
  streamTimer = setInterval(() => {
    const sec = ((Date.now() - startT) / 1000).toFixed(1);
    $('timer-label').textContent = sec + 's';
  }, 100);

  fetch('/api/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: t }),
    signal: abortCtrl.signal
  }).then(res => {
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    function readChunk() {
      reader.read().then(({ done, value }) => {
        if (done) {
          finishTurn(oocTurn);
          return;
        }
        buffer += decoder.decode(value, { stream: true });
        const parts = buffer.split('\n\n');
        buffer = parts.pop();
        for (let part of parts) {
          if (!part.startsWith('data: ')) continue;
          const dataStr = part.slice(6).trim();
          if (dataStr === '[DONE]') {
            finishTurn(oocTurn);
            return;
          }
          try {
            const data = JSON.parse(dataStr);
            if (data.stage) {
              stageEl.textContent = '⏳ ' + data.stage + '…';
              if (data.stage === 'recording') {
                committed = true;                       // exchange is already on disk
                $('btn-stop').style.display = 'none';   // stopping now cannot undo it
              }
            } else if (data.error) {
              u.remove();
              w.textContent = '[error: ' + data.error + (committed ? '' : ' — nothing saved; move restored]');
              if (!committed) i.value = t;
              cleanup();
              if (committed) refresh();
              return;
            } else if (data.chunk) {
              if (data.ooc) oocTurn = true;
              if (stageEl.parentNode) stageEl.remove();
              fullText += data.chunk;
              w.innerHTML = md(fullText);
              toBottom();
            }
          } catch (e) {}
        }
        readChunk();
      }).catch(err => {
        if (committed) {              // saved server-side: trust the server, not the optimistic UI
          toast('Connection dropped after the turn was saved - reloading', 'err');
          cleanup();
          refresh();
          return;
        }
        if (err.name === 'AbortError') {
          u.remove();
          w.textContent = '[stopped — nothing was saved]';
          i.value = t;
        } else {
          u.remove();
          w.textContent = '[error: ' + err.message + ' — nothing saved; move restored]';
          i.value = t;
        }
        cleanup();
      });
    }
    readChunk();
  }).catch(err => {
    u.remove();
    w.textContent = '[network error: ' + err.message + ']';
    i.value = t;
    cleanup();
  });
}

function finishTurn(keepLog) {
  cleanup();
  refresh(!keepLog);
}

function cleanup() {
  busy = false;
  $('btn-stop').style.display = 'none';
  clearInterval(streamTimer);
  $('timer-label').textContent = '';
  abortCtrl = null;
}

function stopTurn() {
  if (abortCtrl) abortCtrl.abort();
}

function undo() {
  if (busy) return;
  busy = true;
  fetch('/api/undo', { method: 'POST' }).then(r => r.json()).then(d => {
    if (d.error) { toast(d.error, 'err'); return; }
    $('in').value = d.text || '';
    toast('Undone last turn', 'success');
    return refresh();
  }).finally(() => { busy = false; });
}

function retry() {
  if (busy) return;
  busy = true;
  const w = addMsg('dm', '…');
  fetch('/api/retry', { method: 'POST' }).then(r => r.json()).then(d => {
    if (d.error) w.textContent = '[error: ' + d.error + ']';
    else refresh();
  }).catch(() => { w.textContent = '[network error]'; }).finally(() => { busy = false; });
}

function retryShorter() {
  if (busy) return;
  busy = true;
  const w = addMsg('dm', '…');
  fetch('/api/retry', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ shorter: true })
  }).then(r => r.json()).then(d => {
    if (d.error) w.textContent = '[error: ' + d.error + ']';
    else refresh();
  }).catch(() => { w.textContent = '[network error]'; }).finally(() => { busy = false; });
}

function act(path) {
  fetch(path, { method: 'POST' }).then(r => r.json()).then(d => {
    if (d.error) toast(d.error, 'err');
    else toast('Job started', 'success');
    return refresh(false);
  });
}

// Quick control handlers
function updateQuickControl(field, val) {
  fetch('/api/config?scope=campaign', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ changes: { [field]: val } })
  }).then(r => r.json()).then(d => {
    if (d.ok) toast('Updated ' + field, 'success');
    else toast('Failed to update', 'err');
  });
}

// Input auto-grow and keyboard shortcuts
window.addEventListener('DOMContentLoaded', () => {
  initSide();
  document.addEventListener('click', e => {
    const tab = e.target.closest('[data-tab]');
    if (tab) { setTab(tab.dataset.tab); return; }
    const button = e.target.closest('[data-action]');
    if (!button) return;
    const actions = {
      undo, retry, send, stop: stopTurn,
      'retry-shorter': retryShorter,
      'save-character': saveCharacter, 'save-lore': saveLore, 'save-style': saveStyleNotes,
      'library-character': () => saveToLibrary('character', 'prem-char'),
      'library-lore': () => saveToLibrary('lore', 'prem-lore'),
      rebuild: () => act('/api/rebuild'), audit: () => act('/api/audit'),
      'insert-ooc': insertOOC, 'make-canon': () => makeCanon(button.dataset.id),
      'pin-ledger': () => pinLedger(button.dataset.id, button.dataset.pinned === 'true'),
      'delete-ledger': () => deleteLedger(button.dataset.id)
    };
    if (actions[button.dataset.action]) actions[button.dataset.action]();
  });
  document.addEventListener('input', e => {
    if (e.target.id === 'ledger-search' && state) renderLedgerTab();
    if (e.target.id === 'prem-char' || e.target.id === 'prem-lore' || e.target.id === 'style-notes-text') {
      updateSideDirty(e.target.id);
    }
  });
  document.addEventListener('change', e => {
    if (e.target.id === 'ledger-filter' && state) renderLedgerTab();
    if (e.target.dataset.control) updateQuickControl(e.target.dataset.control, e.target.value);
  });
  $('side-content').addEventListener('focusout', e => {
    if ((e.target.id === 'prem-char' || e.target.id === 'prem-lore' || e.target.id === 'style-notes-text') && !sideDirty.has(e.target.id)) {
      renderSide();
    } else if (e.target.closest('#ledger-items, #notes-items, #summary-content, #audit-content')) {
      queueMicrotask(() => renderSide());
    }
  });
  const inp = $('in');
  if (inp) {
    inp.addEventListener('keydown', e => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        send();
      } else if (e.key === 'ArrowUp' && inp.value === '' && lastSent) {
        inp.value = lastSent;
      }
    });
    inp.addEventListener('input', () => {
      inp.style.height = '44px';
      inp.style.height = Math.min(140, inp.scrollHeight) + 'px';
    });
  }

  // Drawer mobile toggle
  const drawerBtn = $('drawer-toggle');
  if (drawerBtn) {
    drawerBtn.addEventListener('click', () => {
      $('side').classList.toggle('open');
      $('drawer-overlay').classList.toggle('open');
    });
  }
  const overlay = $('drawer-overlay');
  if (overlay) {
    overlay.addEventListener('click', () => {
      $('side').classList.remove('open');
      overlay.classList.remove('open');
    });
  }

  setTab('led');
  refresh();
  setInterval(() => {
    if (!busy && state && state.job && state.job.running) refresh(false);
  }, 5000);
});
