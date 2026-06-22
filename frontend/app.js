/**
 * app.js — Kaggle Manager Frontend
 * Connects to the Flask SSE stream, manages account state,
 * and renders animated account cards with quota gauges + session tables.
 */

// ── Constants ────────────────────────────────────────────────────────
const API_BASE    = '';          // same origin (Flask serves frontend)
const GAUGE_R     = 46;          // SVG circle radius
const GAUGE_CIRC  = 2 * Math.PI * GAUGE_R; // circumference

// ── State ────────────────────────────────────────────────────────────
const state = {
  accounts: {},       // { id: { id, label, username, quota?, sessions, error?, timestamp? } }
  sidebarAccounts: [], // ordered list from GET /api/accounts
  sse: null,
};

// ── DOM refs ─────────────────────────────────────────────────────────
const $connBadge    = document.getElementById('conn-badge');
const $connText     = document.getElementById('conn-text');
const $refreshBtn   = document.getElementById('refresh-btn');
const $refreshIcon  = document.getElementById('refresh-icon');
const $addForm      = document.getElementById('add-account-form');
const $inputLabel   = document.getElementById('input-label');
const $inputUser    = document.getElementById('input-username');
const $inputKey     = document.getElementById('input-apikey');
const $addBtn       = document.getElementById('add-btn');
const $accountList  = document.getElementById('account-list');
const $accountCount = document.getElementById('account-count');
const $main         = document.getElementById('main-content');
const $emptyState   = document.getElementById('empty-state');
const $toasts       = document.getElementById('toast-container');

// ── Utilities ─────────────────────────────────────────────────────────

function initials(label) {
  return label
    .split(/\s+/)
    .slice(0, 2)
    .map(w => w[0]?.toUpperCase() || '')
    .join('') || '?';
}

function formatTime(isoStr) {
  if (!isoStr) return '—';
  try {
    const d = new Date(isoStr);
    if (isNaN(d)) return isoStr;
    const now = new Date();
    const diffMs = now - d;
    const diffM  = Math.floor(diffMs / 60000);
    const diffH  = Math.floor(diffM / 60);
    const diffD  = Math.floor(diffH / 24);
    if (diffM < 1)   return 'just now';
    if (diffM < 60)  return `${diffM}m ago`;
    if (diffH < 24)  return `${diffH}h ago`;
    return `${diffD}d ago`;
  } catch { return isoStr; }
}

function relativeTs(ts) {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  const diffS = Math.floor((Date.now() - d) / 1000);
  if (diffS < 5)   return 'just now';
  if (diffS < 60)  return `${diffS}s ago`;
  if (diffS < 3600) return `${Math.floor(diffS/60)}m ago`;
  return `${Math.floor(diffS/3600)}h ago`;
}

function langIcon(lang) {
  const icons = { python: '🐍', r: '📊', sqlite: '🗃️', julia: '⚡', scala: '🔷', default: '📄' };
  return icons[(lang || '').toLowerCase()] || icons.default;
}

function statusClass(status) {
  const map = { running: 'running', complete: 'complete', error: 'error' };
  return map[status] || 'unknown';
}

function statusLabel(status) {
  const labels = { running: '▶ Running', complete: '✓ Complete', error: '✕ Error', unknown: '– Unknown' };
  return labels[status] || `${status}`;
}

// ── Toast ─────────────────────────────────────────────────────────────

function showToast(msg, type = 'info') {
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  const icon = { success: '✅', error: '❌', info: 'ℹ️' }[type] || 'ℹ️';
  el.textContent = `${icon} ${msg}`;
  $toasts.appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

// ── Gauge rendering ───────────────────────────────────────────────────

function gaugeOffset(used, total) {
  if (used == null || total == null || total === 0) return GAUGE_CIRC;
  const pct = Math.min(used / total, 1);
  return GAUGE_CIRC * (1 - pct);
}

function gaugePercent(used, total) {
  if (used == null) return null;
  if (total == null || total === 0) return null;
  return Math.round((used / total) * 100);
}

function renderGauge(type, used, total) {
  const cls    = (used == null) ? 'na' : type;
  const pct    = gaugePercent(used, total);
  const offset = gaugeOffset(used, total);
  const label  = type.toUpperCase();
  const usedH  = used != null ? used.toFixed(1) : '?';
  const totalH = total != null ? total : (type === 'gpu' ? 30 : 20);

  const pctStr  = pct != null ? `${pct}%` : 'N/A';
  const unitStr = pct != null ? 'used' : '';
  const detail  = used != null ? `${usedH} / ${totalH}h` : 'Unavailable';

  return `
    <div class="quota-gauge" role="img" aria-label="${label} quota: ${pctStr}">
      <div class="gauge-ring-wrap">
        <svg class="gauge-svg" viewBox="0 0 100 100" aria-hidden="true">
          <circle class="gauge-track" cx="50" cy="50" r="${GAUGE_R}" />
          <circle
            class="gauge-progress ${cls}"
            cx="50" cy="50" r="${GAUGE_R}"
            stroke-dasharray="${GAUGE_CIRC.toFixed(2)}"
            stroke-dashoffset="${offset.toFixed(2)}"
          />
        </svg>
        <div class="gauge-center">
          <div class="gauge-percent ${cls}">${pctStr}</div>
          <div class="gauge-unit">${unitStr}</div>
        </div>
      </div>
      <div class="gauge-info">
        <div class="gauge-name" style="color:var(--${type}-color)">${label} Hours</div>
        <div class="gauge-detail">${detail}</div>
      </div>
    </div>`;
}

// ── Session row rendering ─────────────────────────────────────────────

function renderSessionRow(s) {
  const sc = statusClass(s.status);
  const slug = s.slug || s.ref?.split('/').slice(-1)[0] || '—';
  const accelBadge = s.enable_gpu
    ? `<span class="lang-badge" style="color:var(--gpu-color);border-color:rgba(0,212,255,0.3)">&#9889; GPU</span>`
    : s.enable_tpu
    ? `<span class="lang-badge" style="color:var(--tpu-color);border-color:rgba(168,85,247,0.3)">&#9889; TPU</span>`
    : `<span class="lang-badge">${langIcon(s.language)} ${s.language || '—'}</span>`;
  return `
    <tr>
      <td>
        <div class="kernel-title" title="${s.title}">${s.title || slug}</div>
        <div class="kernel-slug" title="${s.ref || slug}">${slug}</div>
      </td>
      <td>${accelBadge}</td>
      <td>
        <span class="status-badge ${sc}">${statusLabel(s.status)}</span>
      </td>
      <td>
        <span class="last-run" title="${s.last_run_time}">${formatTime(s.last_run_time)}</span>
      </td>
    </tr>`;
}

function renderSessions(sessions) {
  if (!sessions || sessions.length === 0) {
    return `<div class="no-sessions">No recent kernels found for this account.</div>`;
  }
  const rows = sessions.map(renderSessionRow).join('');
  return `
    <div class="sessions-table-wrap">
      <table class="sessions-table" role="table" aria-label="Kernel sessions">
        <thead>
          <tr>
            <th scope="col">Kernel</th>
            <th scope="col">Language</th>
            <th scope="col">Status</th>
            <th scope="col">Last Run</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    </div>`;
}

// ── Account Card rendering ────────────────────────────────────────────

function renderCard(data) {
  const { account_id, label, username, sessions, quota, error, session_error, quota_error, timestamp } = data;
  const init = initials(label);

  const runningCount = (sessions || []).filter(s => s.status === 'running').length;
  const hasRunning = runningCount > 0;

  const runningBadge = hasRunning
    ? `<div class="running-count-badge" role="status" aria-label="${runningCount} running">
         <svg width="8" height="8" viewBox="0 0 8 8" aria-hidden="true"><circle cx="4" cy="4" r="4" fill="currentColor" /></svg>
         ${runningCount} Running
       </div>`
    : '';

  const errorBanner = (error || session_error)
    ? `<div class="card-error-banner" role="alert">
         ⚠️ ${error || session_error}
       </div>`
    : '';

  const quotaHtml = quota
    ? (()=> {
        const refreshDate = quota.quota_refresh_time
          ? new Date(quota.quota_refresh_time).toLocaleDateString('en-US',{month:'short',day:'numeric'})
          : '';
        const subtitle = quota_error
          ? '<span style="color:var(--status-error);font-size:10px">⚠ scraping failed</span>'
          : refreshDate
          ? `<span style="color:var(--text-muted);font-size:10px">resets ${refreshDate}</span>`
          : '';
        return `<div class="quota-section">
         <div class="section-label">Compute Quota &middot; ${subtitle}</div>
         <div class="quota-gauges">
           ${renderGauge('gpu', quota.gpu_used, quota.gpu_total)}
           ${renderGauge('tpu', quota.tpu_used, quota.tpu_total)}
         </div>
       </div>`;
      })()
    : `<div class="quota-section">
         <div class="section-label">Compute Quota</div>
         <div class="quota-gauges">
           ${renderGauge('gpu', null, 30)}
           ${renderGauge('tpu', null, 20)}
         </div>
         <p style="font-size:11px;color:var(--text-muted);margin-top:8px">⏳ Fetching quota…</p>
       </div>`;

  return `
    <article class="account-card${hasRunning ? ' has-running' : ''}" id="card-${account_id}" aria-label="Account: ${label}">
      <div class="card-header">
        <div class="card-avatar" aria-hidden="true">${init}</div>
        <div class="card-info">
          <div class="card-label">${label}</div>
          <div class="card-username">@${username}</div>
          <div class="card-updated">Updated ${relativeTs(timestamp)}</div>
        </div>
        ${runningBadge}
      </div>
      ${errorBanner}
      <div class="card-body">
        ${quotaHtml}
        <div class="sessions-section">
          <div class="section-label">Recent Kernels (${(sessions || []).length})</div>
          ${renderSessions(sessions)}
        </div>
      </div>
    </article>`;
}

// ── Card update (patch existing or insert new) ────────────────────────

function upsertCard(data) {
  const cardId = `card-${data.account_id}`;
  const existing = document.getElementById(cardId);
  const html = renderCard(data);

  if (existing) {
    // Replace content but preserve animation
    const tmp = document.createElement('div');
    tmp.innerHTML = html;
    const newCard = tmp.firstElementChild;
    existing.replaceWith(newCard);
  } else {
    const tmp = document.createElement('div');
    tmp.innerHTML = html;
    $main.appendChild(tmp.firstElementChild);
  }
}

function removeCard(accountId) {
  document.getElementById(`card-${accountId}`)?.remove();
}

// ── Sidebar account list ──────────────────────────────────────────────

function renderSidebarItem(account) {
  const { id, label, username } = account;
  const data = state.accounts[id];
  const sessions = data?.sessions || [];
  const hasRunning = sessions.some(s => s.status === 'running');
  const hasError   = !!data?.error;

  const dotClass = hasRunning ? 'running' : (hasError ? 'error' : '');
  const init = initials(label);

  return `
    <div class="account-item" id="sidebar-${id}" data-id="${id}"
         role="button" tabindex="0" aria-label="Account ${label}">
      <div class="account-avatar" aria-hidden="true">${init}</div>
      <div class="account-info">
        <div class="account-label">${label}</div>
        <div class="account-username">@${username}</div>
      </div>
      <div class="account-status-dot ${dotClass}" aria-hidden="true"></div>
      <button class="account-remove" data-remove-id="${id}" title="Remove account"
              aria-label="Remove account ${label}">×</button>
    </div>`;
}

function refreshSidebar() {
  const count = state.sidebarAccounts.length;
  $accountCount.textContent = count;
  $emptyState.style.display = count === 0 ? 'flex' : 'none';

  $accountList.innerHTML = state.sidebarAccounts.map(renderSidebarItem).join('');
}

// ── Load account list from REST API ──────────────────────────────────

async function loadAccounts() {
  try {
    const resp = await fetch(`${API_BASE}/api/accounts`);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const accounts = await resp.json();
    state.sidebarAccounts = accounts;
    refreshSidebar();
  } catch (e) {
    console.error('Failed to load accounts:', e);
  }
}

// ── Add account ───────────────────────────────────────────────────────

$addForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  const label   = $inputLabel.value.trim();
  const username = $inputUser.value.trim();
  const api_key  = $inputKey.value.trim();

  if (!label || !username || !api_key) return;

  $addBtn.textContent = 'Adding…';
  $addBtn.disabled = true;

  try {
    const resp = await fetch(`${API_BASE}/api/accounts`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ label, username, api_key }),
    });
    if (!resp.ok) {
      const err = await resp.json();
      throw new Error(err.error || `HTTP ${resp.status}`);
    }
    const account = await resp.json();
    state.sidebarAccounts.push({ id: account.id, label: account.label, username: account.username });
    refreshSidebar();

    // Placeholder card while polling kicks in
    state.accounts[account.id] = { account_id: account.id, label, username, sessions: [], timestamp: Date.now()/1000 };
    upsertCard(state.accounts[account.id]);

    $addForm.reset();
    showToast(`Account "${label}" added!`, 'success');
  } catch (err) {
    showToast(`Failed to add account: ${err.message}`, 'error');
  } finally {
    $addBtn.textContent = '+ Add Account';
    $addBtn.disabled = false;
  }
});

// ── Remove account ────────────────────────────────────────────────────

$accountList.addEventListener('click', async (e) => {
  const removeBtn = e.target.closest('[data-remove-id]');
  if (!removeBtn) return;
  e.stopPropagation();

  const id = removeBtn.dataset.removeId;
  const account = state.sidebarAccounts.find(a => a.id === id);
  if (!account) return;

  try {
    const resp = await fetch(`${API_BASE}/api/accounts/${id}`, { method: 'DELETE' });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);

    state.sidebarAccounts = state.sidebarAccounts.filter(a => a.id !== id);
    delete state.accounts[id];
    removeCard(id);
    refreshSidebar();
    showToast(`Account "${account.label}" removed.`, 'info');
  } catch (err) {
    showToast(`Failed to remove: ${err.message}`, 'error');
  }
});

// ── Refresh all ───────────────────────────────────────────────────────

$refreshBtn.addEventListener('click', async () => {
  $refreshBtn.classList.add('spinning');
  try {
    await fetch(`${API_BASE}/api/refresh`, { method: 'POST' });
    showToast('Refresh triggered!', 'success');
  } catch {
    showToast('Refresh failed — is the server running?', 'error');
  } finally {
    setTimeout(() => $refreshBtn.classList.remove('spinning'), 1500);
  }
});

// ── SSE connection ─────────────────────────────────────────────────────

function setConnStatus(status) {
  $connBadge.className = `conn-badge ${status}`;
  $connText.textContent = {
    connecting: 'Connecting…',
    connected:  'Live',
    error:      'Disconnected',
  }[status] || status;
}

let sseRetryDelay = 1000;
let sseRetryTimer = null;

function connectSSE() {
  if (state.sse) {
    state.sse.close();
    state.sse = null;
  }

  setConnStatus('connecting');
  const es = new EventSource(`${API_BASE}/api/stream`);
  state.sse = es;

  es.onopen = () => {
    setConnStatus('connected');
    sseRetryDelay = 1000; // reset backoff
  };

  es.onmessage = (event) => {
    let data;
    try { data = JSON.parse(event.data); } catch { return; }
    handleSSEMessage(data);
  };

  es.onerror = () => {
    setConnStatus('error');
    es.close();
    state.sse = null;
    // Exponential backoff reconnect
    clearTimeout(sseRetryTimer);
    sseRetryTimer = setTimeout(() => {
      sseRetryDelay = Math.min(sseRetryDelay * 2, 30000);
      connectSSE();
    }, sseRetryDelay);
  };
}

function handleSSEMessage(data) {
  if (!data || !data.type) return;

  if (data.type === 'account_update' || data.type === 'account_error') {
    const id = data.account_id;
    // Merge with existing state (preserve quota if not in new message)
    const prev = state.accounts[id] || {};
    state.accounts[id] = {
      ...prev,
      ...data,
      quota: data.quota ?? prev.quota,
    };
    upsertCard(state.accounts[id]);
    refreshSidebar();

  } else if (data.type === 'account_removed') {
    const id = data.account_id;
    delete state.accounts[id];
    removeCard(id);
    state.sidebarAccounts = state.sidebarAccounts.filter(a => a.id !== id);
    refreshSidebar();
  }
}

// ── Relative timestamp ticker (update "X ago" every 30s) ─────────────

function tickTimestamps() {
  document.querySelectorAll('.card-updated').forEach(el => {
    const card = el.closest('.account-card');
    if (!card) return;
    const id = card.id.replace('card-', '');
    const data = state.accounts[id];
    if (data?.timestamp) {
      el.textContent = `Updated ${relativeTs(data.timestamp)}`;
    }
  });
}

setInterval(tickTimestamps, 30_000);

// ── Init ──────────────────────────────────────────────────────────────

(async function init() {
  await loadAccounts();
  connectSSE();
})();
