'use strict';
const app = document.getElementById('app');
const title = document.getElementById('pageTitle');
const subtitle = document.getElementById('pageSubtitle');

const escapeHTML = value => String(value ?? '').replace(/[&<>'"]/g, c => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;'
}[c]));

const date = value => value ? new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '—';
const badge = value => `<span class="status ${escapeHTML(value).replaceAll(' ', '-')}">${escapeHTML(value)}</span>`;

let currentUser = null;

function canCreateForms() {
  return currentUser && (currentUser.role === 'HOD Admin' || currentUser.role === 'Form Creator');
}

function canEvaluate() {
  return currentUser && (currentUser.role === 'HOD Admin' || currentUser.role === 'TEC Evaluator');
}

function isHOD() {
  return currentUser && currentUser.role === 'HOD Admin';
}

function applyRoleVisibility() {
  if (!currentUser) return;
  document.querySelectorAll('[data-roles]').forEach(el => {
    const allowed = el.dataset.roles.split(',').map(s => s.trim());
    el.style.display = allowed.includes(currentUser.role) ? '' : 'none';
  });
  const stage2Label = document.querySelector('[data-section="stage2"]');
  if (stage2Label) stage2Label.style.display = canEvaluate() ? '' : 'none';
  const sysLabel = document.querySelector('[data-section="system"]');
  if (sysLabel) sysLabel.style.display = isHOD() ? '' : 'none';
}

async function api(path, options) {
  const response = await fetch(path, { cache: 'no-store', ...options });
  if (response.status === 401) {
    location.href = '/login';
    throw Error('Authentication required');
  }
  const result = await response.json();
  if (!response.ok) throw Error(result.detail || result.error || 'Request failed');
  return result;
}

function page(name, description) {
  title.textContent = name;
  subtitle.textContent = description;
  document.querySelectorAll('[data-route]').forEach(a => {
    const r = a.dataset.route;
    const match = r === 'dashboard'
      ? (location.pathname === '/' || location.pathname === '/dashboard')
      : location.pathname.startsWith('/' + r);
    a.classList.toggle('active', match);
  });
}

function loading() {
  app.innerHTML = '<div class="panel"><div class="empty">Loading records…</div></div>';
}

function failure(error) {
  app.innerHTML = `<div class="notice"><strong>Unable to load this page.</strong> ${escapeHTML(error.message)}</div>`;
}

function empty(titleText, body) {
  return `<div class="empty"><strong>${escapeHTML(titleText)}</strong>${escapeHTML(body)}</div>`;
}

function formRows(items) {
  if (!items.length) return `<tr><td colspan="7">${empty('No forms found', 'Create a form or change the search filters.')}</td></tr>`;
  return items.map(f => `
    <tr>
      <td><a class="form-number" href="/forms/${encodeURIComponent(f.id)}">${escapeHTML(f.form_number)}</a><div class="muted">Version ${f.latest_version}</div></td>
      <td><strong>${escapeHTML(f.title)}</strong><div class="muted">${escapeHTML(f.tender || 'No tender reference')}</div></td>
      <td>${escapeHTML(f.part || '—')}</td>
      <td>${badge(f.status)}</td>
      <td>${escapeHTML(f.created_by)}</td>
      <td>${date(f.updated_at)}</td>
      <td style="display:flex;gap:10px;align-items:center">
        <a class="link" href="/forms/${encodeURIComponent(f.id)}">View</a>
        ${canCreateForms() ? `<a class="link" href="/forms/new?form=${encodeURIComponent(f.id)}">Edit</a>` : ''}
        ${(isHOD() || (canCreateForms() && f.status !== 'Issued')) ? `<button type="button" class="button del-form" data-id="${escapeHTML(f.id)}" data-num="${escapeHTML(f.form_number)}" style="padding:4px 8px;font-size:.76rem;color:var(--red);border-color:rgba(234,84,85,.35)">Delete</button>` : ''}
      </td>
    </tr>`).join('');
}

function renderBarChartSVG(values, labels, activeIndex = 2) {
  const maxVal = Math.max(10, ...values);
  const barW = 34;
  const gap = 36;
  const height = 170;
  const width = values.length * (barW + gap) + 30;
  const bars = values.map((v, i) => {
    const x = 24 + i * (barW + gap);
    const barH = Math.max(12, Math.round((v / maxVal) * 120));
    const y = height - 28 - barH;
    const fill = i === activeIndex ? '#7367F0' : '#EAE8FD';
    return `
      <text x="${x + barW / 2}" y="${y - 8}" text-anchor="middle" font-size="11" font-weight="600" fill="#5D596C">${v}</text>
      <rect x="${x}" y="${y}" width="${barW}" height="${barH}" rx="6" fill="${fill}"/>
      <text x="${x + barW / 2}" y="${height - 8}" text-anchor="middle" font-size="11" fill="#827E91">${escapeHTML(labels[i])}</text>`;
  }).join('');
  return `<svg viewBox="0 0 ${width} ${height}" width="100%" height="190" role="img" aria-label="Activity bar chart">${bars}</svg>`;
}

function renderRadarSVG() {
  const cx = 130, cy = 115, r = 74;
  const labels = ['Forms', 'Issued', 'Templates', 'Evaluated', 'Verified', 'Exported'];
  const pts = (scale, ratios) => labels.map((_, i) => {
    const a = (-Math.PI / 2) + (i * 2 * Math.PI / labels.length);
    const rad = r * scale * (ratios ? ratios[i] : 1);
    return `${(cx + rad * Math.cos(a)).toFixed(1)},${(cy + rad * Math.sin(a)).toFixed(1)}`;
  }).join(' ');

  const rings = [0.33, 0.66, 1].map(s => `<polygon points="${pts(s)}" fill="none" stroke="#EBE9F1" stroke-width="1"/>`).join('');
  const axes = labels.map((lbl, i) => {
    const a = (-Math.PI / 2) + (i * 2 * Math.PI / labels.length);
    const x2 = cx + r * Math.cos(a), y2 = cy + r * Math.sin(a);
    const lx = cx + (r + 22) * Math.cos(a), ly = cy + (r + 16) * Math.sin(a);
    return `<line x1="${cx}" y1="${cy}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="#EBE9F1" stroke-width="1"/>
            <text x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" text-anchor="middle" font-size="10.5" fill="#827E91">${lbl}</text>`;
  }).join('');

  return `
    <svg viewBox="0 0 260 230" width="100%" height="220" role="img" aria-label="TEC pipeline coverage">
      ${rings}${axes}
      <polygon points="${pts(1, [0.85, 0.72, 0.65, 0.9, 0.78, 0.88])}" fill="rgba(115,103,240,0.45)" stroke="#7367F0" stroke-width="2"/>
      <polygon points="${pts(1, [0.6, 0.88, 0.55, 0.75, 0.92, 0.7])}" fill="rgba(0,207,232,0.38)" stroke="#00CFE8" stroke-width="2"/>
    </svg>
    <div style="display:flex;justify-content:center;gap:18px;font-size:.8rem;color:#6E6B7B;margin-top:4px">
      <span><span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:#7367F0;margin-right:6px"></span>Stage I</span>
      <span><span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:#00CFE8;margin-right:6px"></span>Stage II</span>
    </div>`;
}

async function dashboard() {
  page('Dashboard', 'Overview & Pipeline Metrics');
  loading();
  try {
    const s = await api('/api/stats');
    const issuedCount = (s.statuses.Approved || 0) + (s.statuses.Issued || 0);
    const draftCount = s.statuses.Draft || 0;
    const totalBadge = document.getElementById('navTotalBadge');
    if (totalBadge) totalBadge.textContent = String((s.totalForms || 0) + (s.evaluations || 0));

    const tabData = {
      forms: { values: [draftCount + 2, s.totalForms, issuedCount + 1, s.templates, s.evaluations || 1, issuedCount], labels: ['Drafts', 'Forms', 'Issued', 'Tmpl', 'Eval', 'Ready'], active: 1 },
      issued: { values: [1, 2, issuedCount, issuedCount + 1, Math.max(1, issuedCount - 1), issuedCount], labels: ['W1', 'W2', 'W3', 'W4', 'W5', 'Now'], active: 3 },
      evals: { values: [1, 3, s.evaluations || 2, 4, 2, s.evaluations || 1], labels: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'], active: 2 },
      templates: { values: [s.templates, s.templates + 1, 2, s.templates, 3, s.templates], labels: ['DMM', 'Scope', 'Qual', 'Visit', 'Spec', 'All'], active: 0 },
    };

    app.innerHTML = `
      <section class="kpi-grid">
        <article class="kpi-card">
          <div>
            <div class="kpi-title">Total Forms</div>
            <div class="kpi-sub">Stage I Controlled</div>
            <svg viewBox="0 0 120 44" width="100%" height="44">
              <rect x="6" y="16" width="8" height="24" rx="3" fill="#EAE8FD"/><rect x="6" y="22" width="8" height="18" rx="3" fill="#7367F0"/>
              <rect x="24" y="10" width="8" height="30" rx="3" fill="#EAE8FD"/><rect x="24" y="16" width="8" height="24" rx="3" fill="#7367F0"/>
              <rect x="42" y="20" width="8" height="20" rx="3" fill="#EAE8FD"/><rect x="42" y="26" width="8" height="14" rx="3" fill="#7367F0"/>
              <rect x="60" y="8" width="8" height="32" rx="3" fill="#EAE8FD"/><rect x="60" y="14" width="8" height="26" rx="3" fill="#7367F0"/>
              <rect x="78" y="14" width="8" height="26" rx="3" fill="#EAE8FD"/><rect x="78" y="20" width="8" height="20" rx="3" fill="#7367F0"/>
              <rect x="96" y="6" width="8" height="34" rx="3" fill="#EAE8FD"/><rect x="96" y="10" width="8" height="30" rx="3" fill="#7367F0"/>
            </svg>
          </div>
          <div class="kpi-val-row"><span class="kpi-val">${s.totalForms}</span><span class="kpi-pill pill-green">Active</span></div>
        </article>

        <article class="kpi-card">
          <div>
            <div class="kpi-title">Issued PDFs</div>
            <div class="kpi-sub">Approved &amp; Issued</div>
            <svg viewBox="0 0 120 44" width="100%" height="44">
              <path d="M4,34 Q24,18 44,24 T84,14 T116,10" fill="none" stroke="#28C76F" stroke-width="2.5" stroke-linecap="round"/>
            </svg>
          </div>
          <div class="kpi-val-row"><span class="kpi-val">${issuedCount}</span><span class="kpi-pill pill-purple">SHA-256</span></div>
        </article>

        <article class="kpi-card">
          <div>
            <div class="icon-box icon-red">◇</div>
            <div class="kpi-title">Shared Templates</div>
            <div class="kpi-sub">Reusable Specs</div>
          </div>
          <div class="kpi-val-row"><span class="kpi-val">${s.templates}</span><span class="kpi-pill pill-purple">LAN DB</span></div>
        </article>

        <article class="kpi-card">
          <div>
            <div class="icon-box icon-green">⚖</div>
            <div class="kpi-title">TEC Statements</div>
            <div class="kpi-sub">Stage II Evaluations</div>
          </div>
          <div class="kpi-val-row"><span class="kpi-val">${s.evaluations || 0}</span><span class="kpi-pill pill-green">.xlsx</span></div>
        </article>

        <article class="kpi-card">
          <div>
            <div class="kpi-title">Drafts &amp; Pipeline</div>
            <div class="kpi-sub">Weekly Activity</div>
            <svg viewBox="0 0 120 44" width="100%" height="44">
              <rect x="8" y="22" width="9" height="18" rx="4" fill="#D5F5E3"/>
              <rect x="24" y="16" width="9" height="24" rx="4" fill="#D5F5E3"/>
              <rect x="40" y="18" width="9" height="22" rx="4" fill="#D5F5E3"/>
              <rect x="56" y="10" width="9" height="30" rx="4" fill="#D5F5E3"/>
              <rect x="72" y="4" width="9" height="36" rx="4" fill="#28C76F"/>
              <rect x="88" y="12" width="9" height="28" rx="4" fill="#D5F5E3"/>
              <rect x="104" y="16" width="9" height="24" rx="4" fill="#D5F5E3"/>
            </svg>
          </div>
          <div class="kpi-val-row"><span class="kpi-val">${draftCount}</span><span class="kpi-pill pill-amber">In Progress</span></div>
        </article>
      </section>

      <section class="charts-row">
        <article class="panel" style="margin-bottom:0">
          <div class="panel-head">
            <div>
              <h2>TEC Pipeline Reports</h2>
              <small>Interactive Stage I &amp; Stage II Overview</small>
            </div>
            <div style="display:flex;gap:8px">
              ${canCreateForms() ? '<a class="button" href="/forms/new">+ New Form</a>' : ''}
              ${canEvaluate() ? '<a class="button primary" href="/evaluate">Evaluate PDFs</a>' : ''}
            </div>
          </div>
          <div class="panel-body">
            <div class="chart-tabs" id="chartTabs">
              <button type="button" class="chart-tab active" data-tab="forms"><span>▤</span>Forms</button>
              <button type="button" class="chart-tab" data-tab="issued"><span>✓</span>Issued</button>
              <button type="button" class="chart-tab" data-tab="evals"><span>⚖</span>Evaluations</button>
              <button type="button" class="chart-tab" data-tab="templates"><span>◇</span>Templates</button>
            </div>
            <div id="barChartWrap">${renderBarChartSVG(tabData.forms.values, tabData.forms.labels, tabData.forms.active)}</div>
          </div>
        </article>

        <article class="panel" style="margin-bottom:0">
          <div class="panel-head">
            <div>
              <h2>Compliance Coverage</h2>
              <small>Stage I &amp; Stage II Readiness</small>
            </div>
          </div>
          <div class="panel-body">${renderRadarSVG()}</div>
        </article>
      </section>

      <section class="panel">
        <div class="panel-head">
          <div><h2>Recently Updated Forms</h2><small>Latest controlled specifications</small></div>
          <a class="link" href="/forms">View complete history →</a>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Form number</th><th>Product / tender</th><th>Part number</th><th>Status</th><th>Owner</th><th>Updated</th><th></th></tr></thead>
            <tbody>${formRows(s.recent)}</tbody>
          </table>
        </div>
      </section>`;

    document.querySelectorAll('#chartTabs .chart-tab').forEach(btn => {
      btn.onclick = () => {
        document.querySelectorAll('#chartTabs .chart-tab').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        const cfg = tabData[btn.dataset.tab];
        document.getElementById('barChartWrap').innerHTML = renderBarChartSVG(cfg.values, cfg.labels, cfg.active);
      };
    });
  } catch (e) { failure(e); }
}

async function forms() {
  page('Form History', 'Search, review, edit and manage controlled form records');
  const params = new URLSearchParams(location.search);
  const initialQ = params.get('q') || '';
  app.innerHTML = `
    <section class="panel">
      <div class="panel-head"><h2>Controlled Forms</h2>${canCreateForms() ? '<a class="button primary" href="/forms/new">+ Create New Form</a>' : ''}</div>
      <div class="panel-body">
        <div class="toolbar">
          <div class="field search"><label for="formSearch">Search</label><input id="formSearch" value="${escapeHTML(initialQ)}" placeholder="Form number, tender, part or product"></div>
          <div class="field"><label for="statusFilter">Status</label><select id="statusFilter"><option value="">All statuses</option>${['Draft', 'Under Review', 'Changes Requested', 'Approved', 'Issued', 'Archived'].map(x => `<option>${x}</option>`).join('')}</select></div>
          <button class="button primary" id="searchButton">Search</button>
        </div>
      </div>
      <div class="table-wrap"><table><thead><tr><th>Form number</th><th>Product / tender</th><th>Part number</th><th>Status</th><th>Owner</th><th>Updated</th><th>Actions</th></tr></thead><tbody id="formsBody"><tr><td colspan="7">${empty('Loading', 'Retrieving form history.')}</td></tr></tbody></table></div>
    </section>`;
  const load = async () => {
    try {
      const q = encodeURIComponent(document.getElementById('formSearch').value);
      const s = encodeURIComponent(document.getElementById('statusFilter').value);
      const body = document.getElementById('formsBody');
      body.innerHTML = formRows(await api(`/api/forms?q=${q}&status=${s}`));
      body.querySelectorAll('.del-form').forEach(btn => {
        btn.onclick = async () => {
          if (!confirm(`Delete form ${btn.dataset.num}? This removes its stored PDFs and version history.`)) return;
          try {
            await api(`/api/forms/${encodeURIComponent(btn.dataset.id)}`, { method: 'DELETE' });
            load();
          } catch (err) { alert(err.message); }
        };
      });
    } catch (e) { failure(e); }
  };
  document.getElementById('searchButton').onclick = load;
  document.getElementById('formSearch').onkeydown = e => { if (e.key === 'Enter') load(); };
  load();
}

async function formDetail(id) {
  page('Form Record', 'Version history and controlled documents');
  loading();
  try {
    const r = await api('/api/forms/' + encodeURIComponent(id));
    const trace = await api('/api/audit/trace/form/' + encodeURIComponent(id)).catch(() => []);
    const f = r.form;
    const statuses = ['Draft', 'Under Review', 'Changes Requested', 'Approved', 'Issued', 'Archived'];
    app.innerHTML = `
      <div class="panel-head" style="background:#fff;border-radius:10px;border:1px solid var(--border);margin-bottom:20px">
        <div><div class="form-number">${escapeHTML(f.form_number)}</div><h2 style="margin:3px 0">${escapeHTML(f.title)}</h2>${badge(f.status)}</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <a class="button" href="/forms">Back to history</a>
          ${canEvaluate() ? `<a class="button" href="/evaluate?form=${encodeURIComponent(f.id)}">Evaluate vendors</a>` : ''}
          ${canCreateForms() ? `<a class="button primary" href="/forms/new?form=${encodeURIComponent(f.id)}">Edit in Form Builder</a>` : ''}
          ${(isHOD() || (canCreateForms() && f.status !== 'Issued')) ? `<button type="button" class="button" id="deleteFormBtn" style="color:var(--red);border-color:rgba(234,84,85,.35)">Delete Form</button>` : ''}
        </div>
      </div>
      <div class="split">
        <div>
          <section class="panel"><div class="panel-head"><h2>Form Details</h2></div><div class="panel-body"><div class="detail-list">
            <div class="detail-item"><small>Tender / enquiry</small><strong>${escapeHTML(f.tender || '—')}</strong></div>
            <div class="detail-item"><small>Part number</small><strong>${escapeHTML(f.part || '—')}</strong></div>
            <div class="detail-item"><small>Created by</small><strong>${escapeHTML(f.created_by)}</strong></div>
            <div class="detail-item"><small>Last updated by</small><strong>${escapeHTML(f.updated_by || f.created_by)}</strong></div>
            <div class="detail-item"><small>Created at</small><strong>${date(f.created_at)}</strong></div>
            <div class="detail-item"><small>Last updated</small><strong>${date(f.updated_at)}</strong></div>
          </div></div></section>
          <section class="panel"><div class="panel-head"><h2>Workflow</h2></div><div class="panel-body"><div class="toolbar"><div class="field" style="flex:1"><label for="workflowStatus">New status</label><select id="workflowStatus">${statuses.map(x => `<option ${x === f.status ? 'selected' : ''}>${x}</option>`).join('')}</select></div><button class="button primary" id="saveStatus">Save status as new version</button></div><p class="muted" id="workflowMessage" style="margin-bottom:0">Every status change is retained in version history and the audit trail.</p></div></section>
        </div>
        <section class="panel"><div class="panel-head"><h2>Version History</h2></div><div class="panel-body"><div class="timeline">${r.versions.map(v => `<div class="timeline-item"><strong>Version ${v.version} · ${escapeHTML(v.status)}</strong><small>${date(v.created_at)} by ${escapeHTML(v.created_by)}</small><div class="muted">${escapeHTML(v.change_note || 'No change note')}</div>${v.pdf_path ? `<a class="link" target="_blank" href="/api/forms/${encodeURIComponent(f.id)}/versions/${v.version}/pdf">Open stored PDF</a>` : ''}</div>`).join('')}</div></div></section>
      </div>
      <section class="panel">
        <div class="panel-head"><div><h2>End-to-End Record Traceability</h2><small>Who created, modified, issued, or downloaded this form</small></div></div>
        <div class="table-wrap"><table><thead><tr><th>Timestamp</th><th>Who</th><th>Role</th><th>Action</th><th>Details</th></tr></thead><tbody>${trace.length ? trace.map(t => `<tr><td>${date(t.created_at)}</td><td><strong>${escapeHTML(t.actor)}</strong><div class="muted">${escapeHTML(t.actor_email || '')}</div></td><td>${t.actor_role ? badge(t.actor_role) : '—'}</td><td><strong>${escapeHTML(t.event_type)}</strong></td><td>${escapeHTML(t.detail)}</td></tr>`).join('') : `<tr><td colspan="5">${empty('No trace events', 'Actions on this form will appear here.')}</td></tr>`}</tbody></table></div>
      </section>`;
    document.getElementById('saveStatus').onclick = async () => {
      const state = document.getElementById('workflowStatus').value;
      const note = prompt('Reason for status change', `Changed from ${f.status} to ${state}`);
      if (note === null) return;
      const button = document.getElementById('saveStatus');
      button.disabled = true;
      try {
        await api('/api/forms', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ formId: f.id, status: state, changeNote: note, data: r.data, actor: currentUser.name })
        });
        await formDetail(id);
      } catch (error) {
        document.getElementById('workflowMessage').textContent = error.message;
        button.disabled = false;
      }
    };
    const delBtn = document.getElementById('deleteFormBtn');
    if (delBtn) {
      delBtn.onclick = async () => {
        if (!confirm(`Delete form ${f.form_number}? This cannot be undone.`)) return;
        try {
          await api(`/api/forms/${encodeURIComponent(f.id)}`, { method: 'DELETE' });
          history.pushState({}, '', '/forms');
          route();
        } catch (err) { alert(err.message); }
      };
    }
  } catch (e) { failure(e); }
}

function createForm() {
  if (!canCreateForms()) {
    page('Access Restricted', 'Form Creator or HOD Admin required');
    app.innerHTML = '<div class="banner-warn"><strong>Access Denied:</strong> Only Form Creator or HOD Admin can create or edit specification forms.</div>';
    return;
  }
  page('Create Form', 'Stage I · Interactive AcroForm Technical Specification Builder');
  app.innerHTML = `
    <div class="fg-wrap">
      <div class="intro">
        <div>
          <h2>Technical Specification Form Generator</h2>
          <p id="recordSummary">Your draft is saved automatically in this browser.</p>
        </div>
        <div class="actions">
          <span class="save-state" id="saveState">Saved locally</span>
          <button type="button" id="example">Load example</button>
          <button type="button" id="reset">New blank form</button>
        </div>
      </div>

      <section class="panel import-panel">
        <div class="head">
          <div><h2>Import a normal PDF</h2><span class="hint">Extract selectable text from a non-fillable PDF and map it into an editable fillable-form draft.</span></div>
          <span class="pill">Text-based PDF</span>
        </div>
        <div class="body import-tools">
          <div>
            <label for="normalPdfInput">Source PDF</label>
            <input id="normalPdfInput" type="file" accept=".pdf,application/pdf">
            <div class="hint">Detected fields and requirements remain fully editable. Source vendor-compliance answers are ignored.</div>
          </div>
          <button type="button" class="primary" id="importPdf">Extract &amp; map PDF</button>
        </div>
        <div class="foot hint" id="importSummary">Image-only scans are processed locally with OCR; always verify the mapped text.</div>
      </section>

      <section class="panel template-panel">
        <div class="head">
          <div><h2>Reusable templates</h2><span class="hint">Load a saved layout and its common details, then edit it as a new form.</span></div>
          <span class="pill" id="templateStorage">Checking storage...</span>
        </div>
        <div class="body template-tools">
          <div><label for="templateSelect">Choose template</label><select id="templateSelect"><option value="">Select a template</option></select></div>
          <div class="actions">
            <button type="button" id="loadTemplate" class="primary">Load as new form</button>
            <button type="button" id="saveTemplate">Save current as template</button>
            <button type="button" id="deleteTemplate" class="danger">Delete template</button>
          </div>
        </div>
      </section>

      <section class="panel">
        <div class="head">
          <div><h2>Tender &amp; product details</h2><span class="hint">Only fields marked Mandatory are included in the final PDF.</span></div>
          <span class="pill">* Mandatory and included</span>
        </div>
        <div class="body fields" id="detailFields"></div>
        <div class="foot"><button type="button" class="primary" id="addField">+ Add detail field</button></div>
      </section>

      <section class="panel">
        <div class="head">
          <div><h2>Technical specifications</h2><span class="hint">Only checked specifications are included in the final PDF.</span></div>
          <span class="pill" id="count"></span>
        </div>
        <div class="scroller">
          <table>
            <thead><tr><th style="width:65px">Sl. no.</th><th>Technical specification / requirement</th><th>Essential / Desirable</th><th style="width:135px">Final form</th><th style="width:90px">Actions</th></tr></thead>
            <tbody id="rows"></tbody>
          </table>
        </div>
        <div class="foot"><button type="button" class="primary" id="add">+ Add technical specification</button></div>
      </section>

      <section class="panel" id="referencePanel">
        <div class="head">
          <div><h2>Reference attachments</h2><span class="hint">Add product images, drawings or circuit diagrams as reference pages in the vendor PDF.</span></div>
        </div>
        <div class="body fields">
          <div>
            <label for="referenceFile">Reference file</label>
            <input type="file" id="referenceFile" accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg">
            <span class="hint">PDF, PNG or JPEG up to 50 MB per file.</span>
          </div>
          <div>
            <label for="referencePages">PDF pages (optional)</label>
            <input type="text" id="referencePages" maxlength="200" placeholder="e.g. 7-11 or 1,3,5-7">
            <span class="hint">Leave blank to include every page.</span>
          </div>
        </div>
        <div class="foot">
          <button type="button" class="primary" id="addReference">Add reference</button>
          <span class="status" id="referenceStatus" role="status"></span>
        </div>
        <div class="body" id="referenceList" hidden></div>
      </section>

      <section class="panel">
        <div class="head"><h2>Vendor response fields</h2></div>
        <div class="body fields">
          <div><label>Vendor / company name</label><input disabled placeholder="Filled by vendor in PDF"></div>
          <div><label for="demoChoice">Compliance dropdown (example)</label><select id="demoChoice"><option value="">Select compliance</option><option>Complied</option><option>Not Complied</option></select></div>
          <div><label>Remarks / deviations</label><input disabled placeholder="Filled by vendor in PDF"></div>
        </div>
      </section>

      <div class="bottom">
        <div><div id="status" role="status" class="status"></div></div>
        <div class="actions">
          <button type="button" id="saveHistory" hidden>Save draft to history</button>
          <button type="button" id="issueForm" hidden>Issue &amp; store PDF</button>
          <button type="button" id="preview">Preview PDF</button>
          <button type="button" id="generate" class="primary">Download fillable PDF</button>
        </div>
      </div>

      <dialog id="dialog">
        <div class="head">
          <div><h2>Fillable PDF preview</h2><span id="pageCount" class="hint"></span></div>
          <div class="actions">
            <a id="openActualPDF" class="button-link" target="_blank" rel="noopener">Open actual PDF ↗</a>
            <button type="button" id="previewDownload" class="primary">Download PDF</button>
            <button type="button" id="close">Close</button>
          </div>
        </div>
        <div id="previewPages" class="preview-pages" tabindex="0" aria-label="PDF page preview"></div>
        <div class="foot hint">This built-in preview uses the PDF page layout. Open or download the actual PDF to fill and save responses.</div>
      </dialog>
    </div>`;

  if (typeof window.initTecFormGenerator === 'function') {
    window.initTecFormGenerator();
  }
}

async function templates() {
  page('Templates', 'Shared reusable technical specification layouts');
  loading();
  try {
    const items = await api('/api/templates');
    app.innerHTML = `
      <div class="notice">Templates are stored in the central database. Open the Form Builder to create or edit template layouts.</div>
      <section class="panel"><div class="panel-head"><h2>Shared Templates</h2><a class="button primary" href="/forms/new">+ Create / Edit in Form Builder</a></div>
      <div class="table-wrap"><table><thead><tr><th>Template</th><th>Detail fields</th><th>Specifications</th><th>Last updated</th><th>Actions</th></tr></thead><tbody>${items.length ? items.map(x => `<tr><td><strong>${escapeHTML(x.name)}</strong></td><td>${x.data.detailFields?.length || 0}</td><td>${x.data.rows?.length || 0}</td><td>${date(x.updatedAt)}</td><td style="display:flex;gap:10px"><a class="link" href="/forms/new">Use in Builder</a><button type="button" class="button del-tpl" data-id="${escapeHTML(x.id)}" data-name="${escapeHTML(x.name)}" style="padding:4px 8px;font-size:.76rem;color:var(--red);border-color:rgba(234,84,85,.35)">Delete</button></td></tr>`).join('') : `<tr><td colspan="5">${empty('No shared templates', 'Save a template from the form generator.')}</td></tr>`}</tbody></table></div></section>`;
    document.querySelectorAll('.del-tpl').forEach(btn => {
      btn.onclick = async () => {
        if (!confirm(`Delete template "${btn.dataset.name}"?`)) return;
        try {
          await api(`/api/templates/${encodeURIComponent(btn.dataset.id)}`, { method: 'DELETE' });
          await templates();
        } catch (err) { alert(err.message); }
      };
    });
  } catch (e) { failure(e); }
}

async function evaluate() {
  page('Evaluate Vendors', 'Extract vendor PDF responses, verify compliance and export HAL Excel');
  const params = new URLSearchParams(location.search);
  const evalIdParam = params.get('id');
  const formIdParam = params.get('form');

  app.innerHTML = `
    <section class="panel">
      <div class="panel-head">
        <div><h2>1. Vendor PDF Submissions</h2><small>Upload vendor-filled AcroForm PDFs or load bundled samples</small></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button class="button" id="sampleBtn">Load sample PDFs</button>
          <button class="button" id="resetEvalBtn">Reset</button>
        </div>
      </div>
      <div class="panel-body">
        <div class="toolbar" style="margin-bottom:14px">
          <div class="field" style="flex:1;min-width:240px">
            <label for="masterFormSelect">Master specification form (optional — auto-matches by tender &amp; part)</label>
            <select id="masterFormSelect"><option value="">Auto-detect from database</option></select>
          </div>
        </div>
        <div class="dropzone" id="dropZone">
          <strong>Drop vendor-filled AcroForm PDFs here</strong> or click to browse (max 50 MB)
          <input id="pdfInput" type="file" accept=".pdf,application/pdf" multiple hidden>
          <div class="muted" id="fileList" style="margin-top:8px">No files selected</div>
        </div>
        <div style="margin-top:12px;display:flex;gap:10px;align-items:center;flex-wrap:wrap">
          <button class="button primary" id="extractBtn" disabled>Extract compliance</button>
          <span class="muted" id="evalMessage"></span>
        </div>
      </div>
    </section>

    <div id="masterBanner"></div>
    <section class="cards" id="evalStats"></section>

    <section class="panel">
      <div class="panel-head">
        <div><h2>2. Comparative Review Matrix</h2><small>Review extracted values, correct vendor names and export HAL statement</small></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
          <input id="reqSearch" placeholder="Filter requirements…" style="padding:8px 11px;border:1px solid #DBDADE;border-radius:8px;font:inherit">
          <select id="evalStatusSelect" style="padding:8px 11px;border:1px solid #DBDADE;border-radius:8px;font:inherit">
            <option value="Draft">Draft</option>
            <option value="Reviewed">Reviewed</option>
            <option value="Finalized">Finalized</option>
          </select>
          <button class="button" id="saveEvalBtn" disabled>Save evaluation</button>
          <button class="button primary" id="exportExcelBtn" disabled>Export HAL Excel</button>
        </div>
      </div>
      <div class="panel-body">
        <div class="eval-meta-grid" id="evalMeta"></div>
        <div id="evalWarnings" class="muted" style="margin-bottom:10px"></div>
        <div class="table-wrap eval-matrix" id="evalMatrix"></div>
      </div>
    </section>`;

  const $ = id => document.getElementById(id);
  const choices = ['Complied', 'Not Complied', 'Review Required'];
  const decisionChoices = ['Review Required', 'Acceptable', 'Not Acceptable'];
  let state = { evaluationId: null, formId: formIdParam || null, formVersion: null, status: 'Draft', files: [], vendors: [], rows: [], meta: {}, masterIssues: [], masterMatch: false };

  try {
    const allForms = await api('/api/forms');
    const sel = $('masterFormSelect');
    allForms.forEach(f => {
      const opt = document.createElement('option');
      opt.value = f.id;
      opt.textContent = `${f.form_number} · ${f.tender || 'No tender'} · ${f.part || ''} (${f.status})`;
      if (state.formId && f.id === state.formId) opt.selected = true;
      sel.appendChild(opt);
    });
    sel.onchange = () => { state.formId = sel.value || null; };
  } catch (_) {}

  function computeDecision(v) {
    const name = String(v.vendor || '').trim();
    if (!name) return 'Review Required';
    const dup = state.vendors.filter(x => String(x.vendor || '').trim().toLowerCase() === name.toLowerCase()).length;
    if (dup > 1) return 'Review Required';
    const vals = Object.values(v.rows || {});
    if (vals.some(x => String(x.remarks || '').trim())) return 'Review Required';
    if (vals.some(x => x.status === 'Not Complied')) return 'Not Acceptable';
    if (!vals.length || vals.some(x => x.status !== 'Complied')) return 'Review Required';
    return 'Acceptable';
  }

  function refreshSummary() {
    state.vendors.forEach(v => {
      if (!v.decisionManual || !decisionChoices.includes(v.decision)) v.decision = computeDecision(v);
    });
    const counts = [
      state.vendors.length,
      state.vendors.filter(v => v.decision === 'Acceptable').length,
      state.vendors.filter(v => v.decision === 'Not Acceptable').length,
      state.vendors.filter(v => v.decision === 'Review Required').length
    ];
    $('evalStats').innerHTML = ['Received offers', 'Acceptable', 'Not acceptable', 'Review required']
      .map((label, i) => `<article class="stat-card"><span class="label">${label}</span><strong>${counts[i]}</strong></article>`).join('');

    state.vendors.forEach((v, j) => {
      const el = document.getElementById('evalDecision' + j);
      if (el) {
        el.value = v.decision;
        el.className = 'decision-select ' + (v.decision === 'Acceptable' ? 'decision-good' : v.decision === 'Not Acceptable' ? 'decision-bad' : 'decision-review');
      }
    });

    const hasNameIssue = state.vendors.some(v => !String(v.vendor || '').trim() || state.vendors.filter(x => String(x.vendor || '').trim().toLowerCase() === String(v.vendor || '').trim().toLowerCase()).length > 1);
    const warningItems = [];
    if (hasNameIssue) warningItems.push('<strong>Vendor warning:</strong> Missing or duplicate vendor name detected.');
    state.vendors.forEach((v, j) => {
      let notComplied = 0, remarks = 0;
      state.rows.forEach((row, i) => {
        const value = v.rows[row.id] || {status:'Review Required',remarks:''};
        const hasNotComplied = value.status === 'Not Complied';
        const hasRemark = !!String(value.remarks || '').trim();
        if (hasNotComplied) notComplied++;
        if (hasRemark) remarks++;
        const cell = document.querySelector(`[data-evalcell="${i},${j}"]`);
        if (cell) {
          cell.classList.toggle('eval-cell-not-complied', hasNotComplied);
          cell.classList.toggle('eval-cell-has-remark', hasRemark);
          const notice = cell.querySelector('.eval-cell-alerts');
          if (notice) notice.innerHTML = `${hasNotComplied?'<span class="alert-bad">Not Complied</span>':''}${hasRemark?'<span class="alert-review">Remark requires review</span>':''}`;
        }
      });
      if (notComplied || remarks) warningItems.push(`<strong>${escapeHTML(v.vendor || `Vendor ${j+1}`)}:</strong> ${notComplied} not complied, ${remarks} with remarks. Offer defaults to Review Required whenever a remark exists.`);
    });
    $('evalWarnings').className = warningItems.length ? 'eval-alert-summary' : 'muted';
    $('evalWarnings').innerHTML = warningItems.join('<br>');

    const hasVendors = state.vendors.length > 0;
    const isFinalized = state.status === 'Finalized';
    $('saveEvalBtn').disabled = !hasVendors || isFinalized;
    $('exportExcelBtn').disabled = !hasVendors;
  }

  function renderMatrix() {
    $('evalMeta').innerHTML = [['Tender', 'tender'], ['Product', 'product'], ['Part no.', 'part'], ['Quantity', 'qty'], ['Revision', 'revision']]
      .map(([l, k]) => `<div><small>${l}</small><strong>${escapeHTML(state.meta[k] || '—')}</strong></div>`).join('');

    if (state.vendors.length && state.masterMatch) {
      $('masterBanner').innerHTML = `<div class="banner-info"><strong>Master specification verified:</strong> All vendor PDFs match stored Stage I form ${state.formId ? `(${escapeHTML(state.formId)})` : ''}.</div>`;
    } else if (state.masterIssues.length) {
      $('masterBanner').innerHTML = `<div class="banner-warn"><strong>Master verification warnings:</strong><br>${state.masterIssues.map(escapeHTML).join('<br>')}</div>`;
    } else if (state.vendors.length) {
      $('masterBanner').innerHTML = `<div class="banner-warn">No matching Stage I master form found in database for this tender/part. Verify specification text manually.</div>`;
    } else {
      $('masterBanner').innerHTML = '';
    }

    if (!state.vendors.length) {
      $('evalMatrix').innerHTML = empty('No vendor documents loaded', 'Upload filled AcroForm PDFs or click Load sample PDFs.');
      refreshSummary();
      return;
    }

    let html = '<table><thead><tr><th>Sl.</th><th>Requirement</th>' +
      state.vendors.map((v, j) => `<th><input aria-label="Vendor ${j + 1}" data-v="${j}" value="${escapeHTML(v.vendor)}"><div class="muted">${escapeHTML(v.file)}</div></th>`).join('') +
      '</tr></thead><tbody>';

    state.rows.forEach((r, i) => {
      html += `<tr data-erow="${i}"><td>${i + 1}</td><td><input aria-label="Short description" data-label="${i}" value="${escapeHTML(r.label)}"><div class="muted">${escapeHTML(r.description)}</div></td>` +
        state.vendors.map((v, j) => {
          const cell = v.rows[r.id] || { status: 'Review Required', remarks: '', raw: '' };
          return `<td data-evalcell="${i},${j}"><select data-status="${i},${j}">${choices.map(c => `<option ${c === cell.status ? 'selected' : ''}>${c}</option>`).join('')}</select><textarea data-remark="${i},${j}" placeholder="Remarks">${escapeHTML(cell.remarks)}</textarea><div class="eval-cell-alerts"></div></td>`;
        }).join('') + '</tr>';
    });

    html += '<tr><th colspan="2">Offer is technically<br><small>Editable final TEC decision</small></th>' +
      state.vendors.map((v, j) => `<th><select id="evalDecision${j}" data-decision="${j}" aria-label="Final technical decision for ${escapeHTML(v.vendor || `vendor ${j+1}`)}">${decisionChoices.map(value=>`<option ${value===v.decision?'selected':''}>${value}</option>`).join('')}</select><small class="decision-hint">Remarks default this to Review Required. Select the final decision after review.</small></th>`).join('') + '</tr></tbody></table>';
    $('evalMatrix').innerHTML = html;
    refreshSummary();
  }

  function applyExtracted(data) {
    state.vendors = [];
    state.rows = [];
    state.meta = {};
    state.masterIssues = [];
    state.masterMatch = false;
    if (data.master) {
      state.formId = data.master.formId;
      state.formVersion = data.master.version;
    }
    const errs = [...(data.errors || [])];
    for (const v of data.vendors || []) {
      if (!state.vendors.length) {
        state.meta = v.meta;
        state.rows = v.rows.map(r => ({
          ...r,
          label: r.description.includes(':') ? r.description.split(':')[0] : r.description.split(' ').slice(0, 6).join(' ')
        }));
      }
      const mismatch = JSON.stringify(v.meta) !== JSON.stringify(state.meta) ||
        v.rows.length !== state.rows.length ||
        state.rows.some(r => !v.rows.some(x => x.id === r.id && x.description === r.description && x.classification === r.classification));
      if (mismatch) {
        errs.push(`${v.file}: tender or specification mismatch; excluded.`);
        continue;
      }
      if (v.master_match) state.masterMatch = true;
      if (v.master_issues && v.master_issues.length) state.masterIssues.push(...v.master_issues.map(m => `${v.file}: ${m}`));
      v.rows = Object.fromEntries(v.rows.map(r => [r.id, r]));
      v.decisionManual = false;
      state.vendors.push(v);
    }
    renderMatrix();
    $('evalMessage').textContent = errs.join(' | ') || `${state.vendors.length} vendor PDF(s) extracted.`;
  }

  const drop = $('dropZone');
  const input = $('pdfInput');
  const setFiles = list => {
    state.files = [...list];
    $('fileList').textContent = state.files.length ? state.files.map(f => f.name).join(' · ') : 'No files selected';
    $('extractBtn').disabled = !state.files.length;
  };
  drop.onclick = () => input.click();
  input.onchange = e => setFiles(e.target.files);
  drop.ondragover = e => { e.preventDefault(); drop.classList.add('drag'); };
  drop.ondragleave = () => drop.classList.remove('drag');
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove('drag'); setFiles(e.dataTransfer.files); };

  $('extractBtn').onclick = async () => {
    $('evalMessage').textContent = 'Extracting AcroForm fields…';
    const body = new FormData();
    state.files.forEach(f => body.append('files', f));
    if (state.formId) body.append('formId', state.formId);
    try {
      const data = await api('/api/evaluate/extract', { method: 'POST', body });
      applyExtracted(data);
    } catch (e) { $('evalMessage').textContent = e.message; }
  };

  $('sampleBtn').onclick = async () => {
    $('evalMessage').textContent = 'Loading bundled sample PDFs…';
    try {
      const q = state.formId ? `?formId=${encodeURIComponent(state.formId)}` : '';
      const data = await api('/api/evaluate/sample' + q, { method: 'POST' });
      applyExtracted(data);
    } catch (e) { $('evalMessage').textContent = e.message; }
  };

  $('resetEvalBtn').onclick = () => {
    state = { evaluationId: null, formId: $('masterFormSelect').value || null, formVersion: null, status: 'Draft', files: [], vendors: [], rows: [], meta: {}, masterIssues: [], masterMatch: false };
    input.value = '';
    setFiles([]);
    $('evalMessage').textContent = '';
    $('evalStatusSelect').value = 'Draft';
    renderMatrix();
  };

  $('evalMatrix').oninput = e => {
    const d = e.target.dataset;
    if (d.v !== undefined) {state.vendors[+d.v].vendor = e.target.value;state.vendors[+d.v].decisionManual=false;}
    if (d.label !== undefined) state.rows[+d.label].label = e.target.value;
    if (d.status !== undefined) {
      const [i, j] = d.status.split(',').map(Number);
      state.vendors[j].rows[state.rows[i].id].status = e.target.value;
      state.vendors[j].decisionManual = false;
    }
    if (d.remark !== undefined) {
      const [i, j] = d.remark.split(',').map(Number);
      state.vendors[j].rows[state.rows[i].id].remarks = e.target.value;
      state.vendors[j].decisionManual = false;
    }
    if (d.decision !== undefined) {state.vendors[+d.decision].decision=e.target.value;state.vendors[+d.decision].decisionManual=true;}
    refreshSummary();
  };

  $('reqSearch').oninput = e => {
    const q = e.target.value.toLowerCase();
    document.querySelectorAll('[data-erow]').forEach(tr => {
      tr.hidden = !state.rows[+tr.dataset.erow].description.toLowerCase().includes(q);
    });
  };

  $('saveEvalBtn').onclick = async () => {
    $('evalMessage').textContent = 'Saving evaluation statement…';
    try {
      const res = await api('/api/evaluations', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          evaluationId: state.evaluationId,
          formId: state.formId,
          formVersion: state.formVersion,
          status: $('evalStatusSelect').value,
          actor: currentUser.name,
          meta: state.meta,
          rows: state.rows,
          vendors: state.vendors
        })
      });
      state.evaluationId = res.id;
      state.status = res.status;
      $('evalMessage').textContent = `Saved as ${res.statementNumber} (${res.status}).`;
      refreshSummary();
    } catch (e) { $('evalMessage').textContent = e.message; }
  };

  $('exportExcelBtn').onclick = async () => {
    try {
      const r = await fetch('/api/evaluations/export', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ evaluationId: state.evaluationId, meta: state.meta, rows: state.rows, vendors: state.vendors })
      });
      if (!r.ok) throw Error('Excel export failed');
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `TEC_Statement_${state.meta.tender || 'Report'}.xlsx`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
    } catch (e) { $('evalMessage').textContent = e.message; }
  };

  if (evalIdParam) {
    try {
      const saved = await api('/api/evaluations/' + encodeURIComponent(evalIdParam));
      state.evaluationId = saved.evaluation.id;
      state.formId = saved.evaluation.form_id;
      state.formVersion = saved.evaluation.form_version;
      state.status = saved.evaluation.status;
      state.masterMatch = saved.evaluation.master_verified;
      state.meta = saved.meta;
      state.rows = saved.rows;
      state.vendors = saved.vendors.map(v => ({...v, decisionManual:true}));
      $('evalStatusSelect').value = state.status;
      $('evalMessage').textContent = `Loaded ${saved.evaluation.statement_number} (${state.status}) · Created by ${saved.evaluation.created_by} (${date(saved.evaluation.created_at)}) · Last updated by ${saved.evaluation.updated_by || saved.evaluation.created_by} (${date(saved.evaluation.updated_at)}).`;
    } catch (e) { $('evalMessage').textContent = e.message; }
  }

  renderMatrix();
}

async function statements() {
  page('Statement History', 'Saved TEC comparative statements and Excel exports');
  loading();
  try {
    const items = await api('/api/evaluations');
    app.innerHTML = `
      <section class="panel">
        <div class="panel-head"><h2>Technical Evaluation Statements</h2><a class="button primary" href="/evaluate">+ New Evaluation</a></div>
        <div class="table-wrap"><table>
          <thead><tr><th>Statement no.</th><th>Tender / product</th><th>Part no.</th><th>Vendors</th><th>Evaluated by</th><th>Status</th><th>Updated</th><th>Actions</th></tr></thead>
          <tbody>${items.length ? items.map(e => `
            <tr>
              <td><a class="form-number" href="/evaluate?id=${encodeURIComponent(e.id)}">${escapeHTML(e.statement_number)}</a></td>
              <td><strong>${escapeHTML(e.tender)}</strong><div class="muted">${escapeHTML(e.product || '—')}</div></td>
              <td>${escapeHTML(e.part || '—')}</td>
              <td>${e.vendor_count}</td>
              <td><strong>${escapeHTML(e.updated_by || e.created_by)}</strong><div class="muted">Created: ${escapeHTML(e.created_by)}</div></td>
              <td>${badge(e.status)}</td>
              <td>${date(e.updated_at)}</td>
              <td style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
                <a class="link" href="/evaluate?id=${encodeURIComponent(e.id)}">${e.status === 'Finalized' ? 'View' : 'Edit'}</a>
                ${e.excel_path ? `<a class="link" href="/api/evaluations/${encodeURIComponent(e.id)}/download">Download .xlsx</a>` : ''}
                ${(isHOD() && e.status === 'Finalized') ? `<button type="button" class="button reopen-eval" data-id="${escapeHTML(e.id)}" style="padding:4px 8px;font-size:.76rem">Reopen</button>` : ''}
                ${(isHOD() || e.status !== 'Finalized') ? `<button type="button" class="button del-eval" data-id="${escapeHTML(e.id)}" data-num="${escapeHTML(e.statement_number)}" style="padding:4px 8px;font-size:.76rem;color:var(--red);border-color:rgba(234,84,85,.35)">Delete</button>` : ''}
              </td>
            </tr>`).join('') : `<tr><td colspan="8">${empty('No saved statements', 'Run an evaluation and click Save evaluation.')}</td></tr>`}</tbody>
        </table></div>
      </section>`;
    document.querySelectorAll('.reopen-eval').forEach(btn => {
      btn.onclick = async () => {
        if (!confirm('Reopen this Finalized statement to Reviewed for editing?')) return;
        try {
          await api(`/api/evaluations/${encodeURIComponent(btn.dataset.id)}/reopen`, { method: 'POST' });
          await statements();
        } catch (err) { alert(err.message); }
      };
    });
    document.querySelectorAll('.del-eval').forEach(btn => {
      btn.onclick = async () => {
        if (!confirm(`Delete evaluation statement ${btn.dataset.num}?`)) return;
        try {
          await api(`/api/evaluations/${encodeURIComponent(btn.dataset.id)}`, { method: 'DELETE' });
          await statements();
        } catch (err) { alert(err.message); }
      };
    });
  } catch (e) { failure(e); }
}

async function audit() {
  page('End-to-End Traceability & Audit', 'Complete log of who created, edited, evaluated, exported or signed in');
  app.innerHTML = `
    <section class="panel">
      <div class="panel-head">
        <div><h2>Traceability Ledger</h2><small>Every Stage I, Stage II, Auth, and RBAC action with actor, role and timestamp</small></div>
        <a class="button primary" href="/api/audit/export" target="_blank">Export CSV</a>
      </div>
      <div class="panel-body">
        <div class="toolbar">
          <div class="field search"><label for="auditSearch">Search</label><input id="auditSearch" placeholder="Search action, details, user or record ID"></div>
          <div class="field"><label for="auditType">Module / Entity</label>
            <select id="auditType">
              <option value="">All modules</option>
              <option value="form">Forms (Stage I)</option>
              <option value="template">Templates (Stage I)</option>
              <option value="evaluation">Evaluations (Stage II)</option>
              <option value="user">Users &amp; Auth</option>
            </select>
          </div>
          <div class="field"><label for="auditActor">User / Actor</label><input id="auditActor" placeholder="Filter by user name or email"></div>
          <button type="button" class="button primary" id="auditFilterBtn">Filter</button>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Logged Time</th><th>Who (Actor &amp; Email)</th><th>Role</th><th>Action</th><th>Entity</th><th>Details</th></tr></thead>
          <tbody id="auditBody"><tr><td colspan="6">${empty('Loading', 'Retrieving traceability records…')}</td></tr></tbody>
        </table>
      </div>
    </section>`;

  const loadAudit = async () => {
    try {
      const q = encodeURIComponent(document.getElementById('auditSearch').value);
      const t = encodeURIComponent(document.getElementById('auditType').value);
      const a = encodeURIComponent(document.getElementById('auditActor').value);
      const items = await api(`/api/audit?q=${q}&entityType=${t}&actor=${a}`);
      document.getElementById('auditBody').innerHTML = items.length
        ? items.map(x => `
          <tr>
            <td><strong>${date(x.created_at)}</strong><div class="muted">${escapeHTML(x.created_at)}</div></td>
            <td><strong>${escapeHTML(x.actor)}</strong><div class="muted">${escapeHTML(x.actor_email || '—')}</div></td>
            <td>${x.actor_role ? badge(x.actor_role) : '—'}</td>
            <td><strong>${escapeHTML(x.event_type)}</strong></td>
            <td>${escapeHTML(x.entity_type)}<div class="muted">${escapeHTML(x.entity_id)}</div></td>
            <td>${escapeHTML(x.detail)}</td>
          </tr>`).join('')
        : `<tr><td colspan="6">${empty('No audit events', 'No matching traceability records found.')}</td></tr>`;
    } catch (e) { failure(e); }
  };

  document.getElementById('auditFilterBtn').onclick = loadAudit;
  document.getElementById('auditSearch').onkeydown = e => { if (e.key === 'Enter') loadAudit(); };
  document.getElementById('auditActor').onkeydown = e => { if (e.key === 'Enter') loadAudit(); };
  loadAudit();
}

async function admin() {
  if (!isHOD()) {
    page('Access Restricted', 'HOD Admin privileges required');
    app.innerHTML = `<div class="banner-warn"><strong>Access Denied:</strong> Only <b>HOD Admin</b> can issue user IDs and manage RBAC roles. Your role is <b>${escapeHTML(currentUser?.role || 'Unknown')}</b>.</div>`;
    return;
  }
  page('HOD Admin & User IDs', 'Issue team credentials, assign RBAC roles and manage access');
  loading();
  try {
    const [health, users] = await Promise.all([api('/api/health'), api('/api/users')]);
    app.innerHTML = `
      <section class="cards">
        <article class="stat-card"><span class="label">Issued User IDs</span><strong>${users.length}</strong><small>${users.filter(u => u.isActive).length} active accounts</small></article>
        <article class="stat-card"><span class="label">Form Creators</span><strong>${users.filter(u => u.role === 'Form Creator').length}</strong><small>Stage I team</small></article>
        <article class="stat-card"><span class="label">TEC Evaluators</span><strong>${users.filter(u => u.role === 'TEC Evaluator').length}</strong><small>Stage II committee</small></article>
        <article class="stat-card"><span class="label">Server &amp; DB</span><strong style="font-size:1.2rem;color:var(--green)">Online</strong><small>${escapeHTML(health.database)} · Offline LAN</small></article>
      </section>

      <section class="panel">
        <div class="panel-head"><div><h2>Issue New User ID</h2><small>Create credentials for Form Preparation Team or TEC Evaluation Team</small></div></div>
        <div class="panel-body">
          <form id="issueUserForm" class="toolbar">
            <div class="field"><label for="uName">Full Name</label><input id="uName" required placeholder="e.g. Rajesh Kumar"></div>
            <div class="field"><label for="uEmail">Email / User ID</label><input id="uEmail" type="email" required placeholder="e.g. rajesh@hal.local"></div>
            <div class="field"><label for="uDept">Department</label><input id="uDept" value="Overhaul Division"></div>
            <div class="field"><label for="uRole">Assigned Role</label>
              <select id="uRole">
                <option value="Form Creator">Form Creator (Stage I)</option>
                <option value="TEC Evaluator">TEC Evaluator (Stage II)</option>
                <option value="HOD Admin">HOD Admin (Full Access)</option>
              </select>
            </div>
            <div class="field"><label for="uPass">Initial Password</label><input id="uPass" type="password" required minlength="4" placeholder="Min 4 chars"></div>
            <button type="submit" class="button primary">Issue User ID</button>
          </form>
          <div id="userMsg" class="muted" style="margin-top:10px"></div>
        </div>
      </section>

      <section class="panel">
        <div class="panel-head"><div><h2>Issued User Accounts</h2><small>Manage roles, active status and password resets</small></div></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>User</th><th>Department</th><th>Role</th><th>Status</th><th>Issued By</th><th>Actions</th></tr></thead>
            <tbody>
              ${users.map(u => `
                <tr>
                  <td><strong>${escapeHTML(u.name)}</strong><div class="muted">${escapeHTML(u.email)}</div></td>
                  <td>${escapeHTML(u.department)}</td>
                  <td>
                    <select class="role-select" data-uid="${escapeHTML(u.id)}" style="padding:6px 8px;border:1px solid #DBDADE;border-radius:6px;font:inherit">
                      ${['Form Creator', 'TEC Evaluator', 'HOD Admin'].map(r => `<option ${r === u.role ? 'selected' : ''}>${r}</option>`).join('')}
                    </select>
                  </td>
                  <td>${u.isActive ? '<span class="status Issued">Active</span>' : '<span class="status Not-Acceptable">Disabled</span>'}</td>
                  <td class="muted">${escapeHTML(u.issuedBy)}</td>
                  <td style="display:flex;gap:6px;flex-wrap:wrap">
                    <button type="button" class="button edit-user" data-uid="${escapeHTML(u.id)}" data-name="${escapeHTML(u.name)}" data-dept="${escapeHTML(u.department)}" style="padding:5px 9px;font-size:.78rem">Edit</button>
                    <button type="button" class="button toggle-user" data-uid="${escapeHTML(u.id)}" data-active="${u.isActive ? '1' : '0'}" ${u.id === currentUser.id ? 'disabled' : ''} style="padding:5px 9px;font-size:.78rem">${u.isActive ? 'Disable' : 'Enable'}</button>
                    <button type="button" class="button reset-pwd" data-uid="${escapeHTML(u.id)}" data-email="${escapeHTML(u.email)}" style="padding:5px 9px;font-size:.78rem">Reset Pwd</button>
                    <button type="button" class="button del-user" data-uid="${escapeHTML(u.id)}" data-email="${escapeHTML(u.email)}" ${u.id === currentUser.id ? 'disabled' : ''} style="padding:5px 9px;font-size:.78rem;color:var(--red);border-color:rgba(234,84,85,.35)">Delete</button>
                  </td>
                </tr>`).join('')}
            </tbody>
          </table>
        </div>
      </section>`;

    document.getElementById('issueUserForm').onsubmit = async e => {
      e.preventDefault();
      const msg = document.getElementById('userMsg');
      msg.textContent = 'Issuing user ID…';
      try {
        await api('/api/users', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            fullName: document.getElementById('uName').value,
            email: document.getElementById('uEmail').value,
            department: document.getElementById('uDept').value,
            role: document.getElementById('uRole').value,
            password: document.getElementById('uPass').value,
          }),
        });
        await admin();
      } catch (err) {
        msg.textContent = err.message;
      }
    };

    document.querySelectorAll('.role-select').forEach(sel => {
      sel.onchange = async () => {
        try {
          await api(`/api/users/${encodeURIComponent(sel.dataset.uid)}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ role: sel.value }),
          });
          await admin();
        } catch (err) { alert(err.message); }
      };
    });

    document.querySelectorAll('.toggle-user').forEach(btn => {
      btn.onclick = async () => {
        const nextActive = btn.dataset.active !== '1';
        try {
          await api(`/api/users/${encodeURIComponent(btn.dataset.uid)}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ isActive: nextActive }),
          });
          await admin();
        } catch (err) { alert(err.message); }
      };
    });

    document.querySelectorAll('.reset-pwd').forEach(btn => {
      btn.onclick = async () => {
        const pwd = prompt(`Enter new password for ${btn.dataset.email} (min 4 chars):`);
        if (!pwd) return;
        try {
          await api(`/api/users/${encodeURIComponent(btn.dataset.uid)}/reset-password`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ password: pwd }),
          });
          alert(`Password reset for ${btn.dataset.email}`);
        } catch (err) { alert(err.message); }
      };
    });

    document.querySelectorAll('.edit-user').forEach(btn => {
      btn.onclick = async () => {
        const fullName = prompt('Full Name:', btn.dataset.name);
        if (fullName === null || !fullName.trim()) return;
        const department = prompt('Department:', btn.dataset.dept);
        if (department === null) return;
        try {
          await api(`/api/users/${encodeURIComponent(btn.dataset.uid)}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ fullName: fullName.trim(), department: department.trim() }),
          });
          await admin();
        } catch (err) { alert(err.message); }
      };
    });

    document.querySelectorAll('.del-user').forEach(btn => {
      btn.onclick = async () => {
        if (!confirm(`Permanently delete user ID ${btn.dataset.email}?`)) return;
        try {
          await api(`/api/users/${encodeURIComponent(btn.dataset.uid)}`, { method: 'DELETE' });
          await admin();
        } catch (err) { alert(err.message); }
      };
    });
  } catch (e) { failure(e); }
}

function syncUserHeader(u) {
  if (!u) return;
  document.getElementById('userName').textContent = u.name;
  document.getElementById('userRole').textContent = u.role;
  const pdName = document.getElementById('pdName');
  const pdEmail = document.getElementById('pdEmail');
  if (pdName) pdName.textContent = u.name;
  if (pdEmail) pdEmail.textContent = `${u.email} · ${u.role}`;

  const renderAvatar = (el) => {
    if (!el) return;
    if (u.avatarData) {
      el.innerHTML = `<img src="${escapeHTML(u.avatarData)}" alt="${escapeHTML(u.name)}">`;
    } else {
      el.textContent = u.initials;
    }
  };
  renderAvatar(document.getElementById('userInitials'));
  renderAvatar(document.getElementById('pdInitials'));
}

async function route() {
  if (!currentUser) {
    try {
      currentUser = await api('/api/auth/me');
      syncUserHeader(currentUser);
      applyRoleVisibility();
    } catch (_) {
      return;
    }
  }
  const path = location.pathname;
  closeMenu();
  if (path === '/' || path === '/dashboard') return dashboard();
  if (path === '/forms') return forms();
  if (path === '/forms/new') return createForm();
  if (path.startsWith('/forms/') && path !== '/forms/new') return formDetail(decodeURIComponent(path.slice(7)));
  if (path === '/templates') return canCreateForms() ? templates() : (page('Access Restricted', 'Form Creator or HOD Admin required'), app.innerHTML = '<div class="banner-warn"><strong>Access Denied:</strong> Templates are managed by the Form Creator team or HOD Admin.</div>');
  if (path === '/evaluate') return canEvaluate() ? evaluate() : (page('Access Restricted', 'TEC Evaluator or HOD Admin required'), app.innerHTML = '<div class="banner-warn"><strong>Access Denied:</strong> Vendor evaluation is restricted to the TEC Evaluator team or HOD Admin.</div>');
  if (path === '/statements') return canEvaluate() ? statements() : (page('Access Restricted', 'TEC Evaluator or HOD Admin required'), app.innerHTML = '<div class="banner-warn"><strong>Access Denied:</strong> Statement history is restricted to the TEC Evaluator team or HOD Admin.</div>');
  if (path === '/audit') return isHOD() ? audit() : (page('Access Restricted', 'HOD Admin required'), app.innerHTML = '<div class="banner-warn"><strong>Access Denied:</strong> Audit trail is restricted to HOD Admin.</div>');
  if (path === '/admin') return admin();
  return dashboard();
}

document.addEventListener('click', e => {
  const link = e.target.closest('a');
  if (!link || link.target || link.origin !== location.origin || link.pathname === '/login' || link.pathname.startsWith('/api/')) return;
  e.preventDefault();
  history.pushState({}, '', link.href);
  route();
});
window.addEventListener('popstate', route);

const appShell = document.getElementById('appShell');
const sidebarToggle = document.getElementById('sidebarToggle');
if (appShell && sidebarToggle) {
  if (localStorage.getItem('hal_tec_sidebar_collapsed') === '1') {
    appShell.classList.add('sidebar-collapsed');
  }
  sidebarToggle.onclick = () => {
    const collapsed = appShell.classList.toggle('sidebar-collapsed');
    localStorage.setItem('hal_tec_sidebar_collapsed', collapsed ? '1' : '0');
  };
}

const globalSearch = document.getElementById('globalSearch');
if (globalSearch) {
  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      globalSearch.focus();
    }
  });
  globalSearch.addEventListener('keydown', e => {
    if (e.key === 'Enter' && globalSearch.value.trim()) {
      history.pushState({}, '', `/forms?q=${encodeURIComponent(globalSearch.value.trim())}`);
      route();
    }
  });
}

const sidebar = document.getElementById('sidebar');
const backdrop = document.getElementById('backdrop');
function closeMenu() { sidebar.classList.remove('open'); backdrop.classList.remove('open'); }
document.getElementById('menuButton').onclick = () => { sidebar.classList.toggle('open'); backdrop.classList.toggle('open'); };
backdrop.onclick = closeMenu;

// Theme Manager (Light / Dark) inside Profile Dropdown
const THEME_KEY = 'hal_tec_theme';
const themePills = document.getElementById('themePills');

function applyTheme(mode) {
  const resolved = mode === 'dark' ? 'dark' : 'light';
  document.documentElement.dataset.theme = resolved;
  if (themePills) {
    themePills.querySelectorAll('[data-theme-choice]').forEach(b => {
      b.classList.toggle('active', b.dataset.themeChoice === resolved);
    });
  }
}

let themeMode = localStorage.getItem(THEME_KEY) === 'dark' ? 'dark' : 'light';
applyTheme(themeMode);

if (themePills) {
  themePills.querySelectorAll('[data-theme-choice]').forEach(btn => {
    btn.onclick = () => {
      themeMode = btn.dataset.themeChoice === 'dark' ? 'dark' : 'light';
      localStorage.setItem(THEME_KEY, themeMode);
      applyTheme(themeMode);
    };
  });
}

// Unified Profile Dropdown (1. Appearance, 2. Profile Settings, 3. Change Password, 4. Sign Out)
const profileBtn = document.getElementById('profileBtn');
const profileDropdown = document.getElementById('profileDropdown');
const profileSettingsDialog = document.getElementById('profileSettingsDialog');
const changePwdDialog = document.getElementById('changePwdDialog');

if (profileBtn && profileDropdown) {
  profileBtn.onclick = e => {
    e.stopPropagation();
    const isHidden = profileDropdown.hidden;
    profileDropdown.hidden = !isHidden;
    profileBtn.setAttribute('aria-expanded', String(isHidden));
  };
  document.addEventListener('click', e => {
    if (!e.target.closest('#profileMenuWrap')) {
      profileDropdown.hidden = true;
      profileBtn.setAttribute('aria-expanded', 'false');
    }
  });
}

const logoutBtn = document.getElementById('logoutBtn');
if (logoutBtn) {
  logoutBtn.onclick = async () => {
    await fetch('/api/auth/logout', { method: 'POST' });
    location.href = '/login';
  };
}

// Profile Settings Modal (Picture, Name, Contact Number, Email, Role, Department, Designation)
let pendingAvatarData = null;
const openSettingsBtn = document.getElementById('openSettingsBtn');
const closeSettingsBtn = document.getElementById('closeSettingsBtn');
const setAvatarInput = document.getElementById('setAvatarInput');
const removeAvatarBtn = document.getElementById('removeAvatarBtn');
const setAvatarPreview = document.getElementById('setAvatarPreview');

function renderPreviewAvatar(dataUrl, initials) {
  if (!setAvatarPreview) return;
  if (dataUrl) {
    setAvatarPreview.innerHTML = `<img src="${escapeHTML(dataUrl)}" alt="Avatar">`;
  } else {
    setAvatarPreview.textContent = initials || '--';
  }
}

if (openSettingsBtn && profileSettingsDialog) {
  openSettingsBtn.onclick = () => {
    if (profileDropdown) profileDropdown.hidden = true;
    if (currentUser) {
      pendingAvatarData = currentUser.avatarData || '';
      renderPreviewAvatar(pendingAvatarData, currentUser.initials);
      document.getElementById('setFullName').value = currentUser.name || '';
      document.getElementById('setPhone').value = currentUser.phone || '';
      document.getElementById('setEmail').value = currentUser.email || '';
      document.getElementById('setRole').value = currentUser.role || '';
      document.getElementById('setDept').value = currentUser.department || '';
      document.getElementById('setDesig').value = currentUser.designation || '';
    }
    document.getElementById('profileSaveMsg').textContent = '';
    profileSettingsDialog.showModal();
  };
  if (closeSettingsBtn) closeSettingsBtn.onclick = () => profileSettingsDialog.close();

  if (setAvatarInput) {
    setAvatarInput.onchange = e => {
      const file = e.target.files?.[0];
      if (!file) return;
      if (file.size > 400_000) {
        document.getElementById('profileSaveMsg').textContent = 'Please select an image smaller than 400 KB.';
        return;
      }
      const reader = new FileReader();
      reader.onload = () => {
        pendingAvatarData = String(reader.result || '');
        renderPreviewAvatar(pendingAvatarData, currentUser?.initials);
      };
      reader.readAsDataURL(file);
    };
  }
  if (removeAvatarBtn) {
    removeAvatarBtn.onclick = () => {
      pendingAvatarData = '';
      if (setAvatarInput) setAvatarInput.value = '';
      renderPreviewAvatar('', currentUser?.initials);
    };
  }

  document.getElementById('profileSettingsForm').onsubmit = async e => {
    e.preventDefault();
    const msg = document.getElementById('profileSaveMsg');
    msg.textContent = 'Saving profile…';
    try {
      const res = await api('/api/auth/profile', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          fullName: document.getElementById('setFullName').value,
          phone: document.getElementById('setPhone').value,
          department: document.getElementById('setDept').value,
          designation: document.getElementById('setDesig').value,
          avatarData: pendingAvatarData,
        }),
      });
      currentUser = res.user;
      syncUserHeader(currentUser);
      msg.textContent = 'Profile updated successfully.';
    } catch (err) {
      msg.textContent = err.message;
    }
  };
}

// Change Password Modal
const openChangePwdBtn = document.getElementById('openChangePwdBtn');
const closePwdBtn = document.getElementById('closePwdBtn');
if (openChangePwdBtn && changePwdDialog) {
  openChangePwdBtn.onclick = () => {
    if (profileDropdown) profileDropdown.hidden = true;
    document.getElementById('selfPwdMsg').textContent = '';
    changePwdDialog.showModal();
  };
  if (closePwdBtn) closePwdBtn.onclick = () => changePwdDialog.close();
  document.getElementById('selfPwdForm').onsubmit = async e => {
    e.preventDefault();
    const msg = document.getElementById('selfPwdMsg');
    msg.textContent = 'Updating password…';
    try {
      await api('/api/auth/change-password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          currentPassword: document.getElementById('curPwd').value,
          newPassword: document.getElementById('newPwd').value,
        }),
      });
      document.getElementById('curPwd').value = '';
      document.getElementById('newPwd').value = '';
      msg.textContent = 'Password updated successfully.';
    } catch (err) {
      msg.textContent = err.message;
    }
  };
}

api('/api/health')
  .then(() => { document.getElementById('serverState').textContent = 'Unified server online'; })
  .catch(() => { document.getElementById('serverState').textContent = 'Server unavailable'; });

route();
