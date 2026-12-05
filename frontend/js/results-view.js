import { getRun, listRuns } from './results.js';
import { getActivePerk } from './state.js';

function escapeHtml(str = '') {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

function formatNumber(value, locale = 'de-DE') {
  const num = Number(value);
  if (!Number.isFinite(num)) return '–';
  return num.toLocaleString(locale);
}

/* ==========================================================================
   Generic `details` renderer (topic-agnostic, never assumes fixed fields)
   ========================================================================== */
export function renderGenericValue(value, depth = 0) {
  if (value === null || value === undefined || value === '') {
    const span = document.createElement('span');
    span.className = 'text-muted-token small';
    span.textContent = '–';
    return span;
  }

  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
    const span = document.createElement('span');
    span.className = 'details-scalar';
    span.textContent = String(value);
    return span;
  }

  if (Array.isArray(value)) {
    if (value.length === 0) {
      const empty = document.createElement('span');
      empty.className = 'text-muted-token small';
      empty.textContent = '(leer)';
      return empty;
    }

    const isScalarList = value.every(
      (v) => v === null || ['string', 'number', 'boolean'].includes(typeof v)
    );

    if (isScalarList) {
      const ul = document.createElement('ul');
      ul.className = 'details-list';
      for (const item of value) {
        const li = document.createElement('li');
        li.textContent = String(item);
        ul.appendChild(li);
      }
      return ul;
    }

    const wrapper = document.createElement('div');
    wrapper.className = 'd-flex flex-column gap-1';
    value.forEach((item, index) => {
      const row = document.createElement('div');
      row.className = 'details-array-item';
      const label = document.createElement('span');
      label.className = 'details-array-index';
      label.textContent = `${index + 1}.`;
      row.append(label, renderGenericValue(item, depth + 1));
      wrapper.appendChild(row);
    });
    return wrapper;
  }

  if (typeof value === 'object') {
    const keys = Object.keys(value);
    if (keys.length === 0) {
      const empty = document.createElement('span');
      empty.className = 'text-muted-token small';
      empty.textContent = '(leer)';
      return empty;
    }

    const dl = document.createElement('dl');
    dl.className = depth > 0 ? 'details-object details-object-nested' : 'details-object';
    for (const key of keys) {
      const dt = document.createElement('dt');
      dt.textContent = key;
      const dd = document.createElement('dd');
      dd.appendChild(renderGenericValue(value[key], depth + 1));
      dl.append(dt, dd);
    }
    return dl;
  }

  const fallback = document.createElement('span');
  fallback.textContent = String(value);
  return fallback;
}

export function renderDetails(details) {
  const container = document.createElement('div');
  container.className = 'details-block';
  if (!details || (typeof details === 'object' && Object.keys(details).length === 0)) {
    container.innerHTML = '<span class="text-muted-token small">Keine zusätzlichen Details.</span>';
    return container;
  }
  container.appendChild(renderGenericValue(details));
  return container;
}

/* ==========================================================================
   Summary
   ========================================================================== */
function buildSummaryCard({ label, value, icon, variant, title }) {
  const card = document.createElement('div');
  card.className = `summary-card ${variant || ''}`;
  if (title) card.title = title;
  card.innerHTML = `
    <div class="summary-icon"><i class="bi ${escapeHtml(icon)}"></i></div>
    <div class="summary-value">${escapeHtml(String(value))}</div>
    <div class="summary-label">${escapeHtml(label)}</div>
  `;
  return card;
}

export function renderSummary(containerEl, summary = {}) {
  containerEl.innerHTML = '';
  const estimated = summary.cost_estimated === true;
  const cards = [
    { label: 'Items', value: formatNumber(summary.items), icon: 'bi-list-check', variant: '' },
    { label: 'Verified', value: formatNumber(summary.verified), icon: 'bi-check2-circle', variant: 'summary-verified' },
    { label: 'Uncertain', value: formatNumber(summary.uncertain), icon: 'bi-question-circle', variant: 'summary-uncertain' },
    { label: 'Escalated', value: formatNumber(summary.escalated), icon: 'bi-exclamation-octagon', variant: 'summary-escalated' },
    { label: 'Traps', value: formatNumber(summary.traps_found), icon: 'bi-exclamation-triangle', variant: 'summary-traps' },
    { label: 'Tokens', value: formatNumber(summary.tokens), icon: 'bi-cpu', variant: '' },
    {
      label: estimated ? 'Kosten (USD, geschätzt)' : 'Kosten (USD)',
      value: `$${Number(summary.cost_usd || 0).toFixed(4)}`,
      icon: 'bi-currency-dollar',
      variant: '',
      title: estimated
        ? 'Geschätzt aus Token-Preisen (der Anbieter liefert keinen echten Kostenwert). Peak-Preise können abweichen.'
        : 'Vom Anbieter gemeldete Kosten.',
    },
  ];

  for (const card of cards) {
    containerEl.appendChild(buildSummaryCard(card));
  }
}

/* ==========================================================================
   Items view
   ========================================================================== */
const STATUS_ORDER = { escalated: 0, uncertain: 1, verified: 2 };
const STATUS_META = {
  verified: { label: 'Verified', badge: 'status-verified', icon: 'bi-check2-circle' },
  uncertain: { label: 'Uncertain', badge: 'status-uncertain', icon: 'bi-question-circle' },
  escalated: { label: 'Escalated', badge: 'status-escalated', icon: 'bi-exclamation-octagon' },
};

function extractSourceUrl(source) {
  const raw = String(source || '').trim();
  const match = raw.match(/https?:\/\/[^\s<>"')]+/i);
  return match ? match[0] : null;
}

function buildSourceChips(sources) {
  const wrap = document.createElement('div');
  wrap.className = 'd-flex flex-wrap gap-1';

  for (const source of asArray(sources)) {
    const label = String(source || '');
    const url = extractSourceUrl(label);

    if (url) {
      const link = document.createElement('a');
      link.className = 'msg-attachment-chip source-chip source-link';
      link.href = url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.title = url;
      link.appendChild(document.createTextNode(label));
      const icon = document.createElement('i');
      icon.className = 'bi bi-box-arrow-up-right ms-1';
      link.appendChild(icon);
      wrap.appendChild(link);
    } else {
      const chip = document.createElement('span');
      chip.className = 'msg-attachment-chip source-chip';
      chip.textContent = label;
      wrap.appendChild(chip);
    }
  }

  if (wrap.children.length === 0) {
    wrap.innerHTML = '<span class="text-muted-token small">Keine Quellen angegeben.</span>';
  }
  return wrap;
}

function buildStringList(title, values, className) {
  const items = asArray(values).filter((v) => String(v || '').trim());
  if (items.length === 0) return null;

  const block = document.createElement('div');
  block.className = `item-arg-block ${className || ''}`;
  const heading = document.createElement('div');
  heading.className = 'item-arg-title';
  heading.textContent = title;
  block.appendChild(heading);

  const ul = document.createElement('ul');
  ul.className = 'details-list';
  for (const entry of items) {
    const li = document.createElement('li');
    li.textContent = String(entry);
    ul.appendChild(li);
  }
  block.appendChild(ul);
  return block;
}

function buildStatusFilter(items) {
  const wrap = document.createElement('div');
  wrap.className = 'd-flex flex-wrap align-items-center gap-1 mb-2';

  const counts = { all: items.length, verified: 0, uncertain: 0, escalated: 0 };
  for (const item of items) {
    const key = String(item.status || '').toLowerCase();
    if (key in counts) counts[key] += 1;
  }

  const options = [
    { id: 'all', label: `Alle (${counts.all})` },
    { id: 'escalated', label: `Escalated (${counts.escalated})` },
    { id: 'uncertain', label: `Uncertain (${counts.uncertain})` },
    { id: 'verified', label: `Verified (${counts.verified})` },
  ];

  const buttons = [];
  for (const option of options) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = `filter-chip ${option.id === 'all' ? 'active' : ''}`;
    btn.dataset.filter = option.id;
    btn.textContent = option.label;
    buttons.push(btn);
    wrap.appendChild(btn);
  }

  wrap.addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-filter]');
    if (!btn) return;
    for (const b of buttons) b.classList.toggle('active', b === btn);
    const filter = btn.dataset.filter;
    wrap.dispatchEvent(new CustomEvent('filterchange', { detail: filter, bubbles: true }));
  });

  return wrap;
}

function buildItemCard(item, index, runId) {
  const statusKey = String(item.status || 'uncertain').toLowerCase();
  const meta = STATUS_META[statusKey] || STATUS_META.uncertain;
  const confidence = Number(item.confidence);
  const confPct = Number.isFinite(confidence) ? Math.round(confidence * 100) : null;

  const wrapper = document.createElement('div');
  wrapper.className = 'result-item';
  wrapper.dataset.status = statusKey;

  const header = document.createElement('button');
  header.type = 'button';
  header.className = 'result-item-header w-100 text-start';
  header.setAttribute('aria-expanded', 'false');
  header.innerHTML = `
    <div class="d-flex align-items-start gap-2 min-w-0">
      <span class="result-item-index">${index + 1}</span>
      <div class="min-w-0 flex-grow-1">
        <div class="d-flex flex-wrap align-items-center gap-2 mb-1">
          <span class="badge ${meta.badge}">
            <i class="bi ${meta.icon} me-1"></i>${meta.label}
          </span>
          <span class="small text-muted-token">${escapeHtml(item.id || '')}</span>
          ${confPct !== null ? `<span class="small text-muted-token">${confPct}% Konfidenz</span>` : ''}
        </div>
        <div class="result-item-question">${escapeHtml(item.question || '(ohne Frage)')}</div>
      </div>
      <i class="bi bi-chevron-down result-item-caret flex-shrink-0"></i>
    </div>
  `;

  const body = document.createElement('div');
  body.className = 'result-item-body d-none';

  const answer = document.createElement('div');
  answer.className = 'item-answer';
  answer.textContent = item.answer || '–';
  body.appendChild(answer);

  const metaRow = document.createElement('div');
  metaRow.className = 'd-flex flex-wrap gap-2 small text-muted-token my-2';
  metaRow.innerHTML = `
    ${item.task_id ? `<span><i class="bi bi-tag me-1"></i>Task: ${escapeHtml(item.task_id)}</span>` : ''}
    ${item.method ? `<span><i class="bi bi-gear me-1"></i>Methode: ${escapeHtml(item.method)}</span>` : ''}
  `;
  if (metaRow.textContent.trim()) body.appendChild(metaRow);

  const sourcesBlock = document.createElement('div');
  sourcesBlock.className = 'mb-2';
  sourcesBlock.innerHTML = '<div class="item-arg-title">Quellen</div>';
  sourcesBlock.appendChild(buildSourceChips(item.sources));
  body.appendChild(sourcesBlock);

  const proBlock = buildStringList('Pro', item.pro, 'item-arg-pro');
  if (proBlock) body.appendChild(proBlock);

  const contraBlock = buildStringList('Contra', item.contra, 'item-arg-contra');
  if (contraBlock) body.appendChild(contraBlock);

  const openBlock = buildStringList('Offene Punkte', item.open_points, 'item-arg-open');
  if (openBlock) body.appendChild(openBlock);

  if (item.critic && typeof item.critic === 'object') {
    const critic = item.critic;
    const statusKey = String(critic.status || 'uncertain').toLowerCase();
    const meta = STATUS_META[statusKey] || STATUS_META.uncertain;
    const criticBlock = document.createElement('div');
    criticBlock.className = 'item-critic-block border rounded-3 p-2 my-2';
    const heading = document.createElement('div');
    heading.className = 'd-flex flex-wrap align-items-center gap-2 mb-1';
    heading.innerHTML = `
      <span class="item-arg-title mb-0"><i class="bi bi-shield-check me-1"></i>Critic</span>
      <span class="badge ${meta.badge}"><i class="bi ${meta.icon} me-1"></i>${escapeHtml(meta.label)}</span>
      ${critic.model ? `<span class="small text-muted-token">${escapeHtml(critic.model)}</span>` : ''}
    `;
    criticBlock.appendChild(heading);
    const criticPro = buildStringList('Critic Pro', critic.pro, 'item-arg-pro');
    if (criticPro) criticBlock.appendChild(criticPro);
    const criticContra = buildStringList('Critic Contra', critic.contra, 'item-arg-contra');
    if (criticContra) criticBlock.appendChild(criticContra);
    const criticRules = buildStringList('Regelverstöße', critic.rule_violations, 'item-arg-contra');
    if (criticRules) criticBlock.appendChild(criticRules);
    const criticOpen = buildStringList('Critic offene Punkte', critic.open_points, 'item-arg-open');
    if (criticOpen) criticBlock.appendChild(criticOpen);
    if (critic.better_answer) {
      const better = document.createElement('div');
      better.className = 'small text-muted-token mt-1';
      better.textContent = `Alternativvorschlag: ${critic.better_answer}`;
      criticBlock.appendChild(better);
    }
    body.appendChild(criticBlock);
  }

  if (item.details && typeof item.details === 'object') {
    const detailsBlock = document.createElement('div');
    detailsBlock.className = 'item-details-block';
    const title = document.createElement('div');
    title.className = 'item-arg-title';
    title.innerHTML = '<i class="bi bi-braces me-1"></i>Details';
    detailsBlock.append(title, renderDetails(item.details));
    body.appendChild(detailsBlock);
  }

  if (runId && item.id) {
    const verifyWrap = document.createElement('div');
    verifyWrap.className = 'mt-3';

    const verifyBtn = document.createElement('button');
    verifyBtn.type = 'button';
    verifyBtn.className = 'btn btn-sm btn-surface d-flex align-items-center gap-1';
    verifyBtn.innerHTML = '<i class="bi bi-shield-check"></i>Antwort erneut prüfen';

    const verifyResult = document.createElement('div');
    verifyResult.className = 'mt-2 small';
    verifyResult.hidden = true;

    verifyBtn.addEventListener('click', async () => {
      body.classList.remove('d-none');
      wrapper.classList.add('open');
      header.setAttribute('aria-expanded', 'true');
      verifyBtn.disabled = true;
      verifyBtn.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Prüfe …';
      verifyResult.hidden = true;
      try {
        const perk = getActivePerk();
        const verifyPayload = { run_id: runId, item_id: item.id };
        if (perk) {
          verifyPayload.preset_id = perk.id;
          verifyPayload.endpoint = perk.url || '';
          verifyPayload.api_key = perk.apiKey || '';
          verifyPayload.model = perk.criticModel || perk.model || '';
          verifyPayload.critic_model = perk.criticModel || '';
        }

        const resp = await fetch('/api/verify', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(verifyPayload),
        });
        const data = await resp.json();
        if (!resp.ok || data.error) throw new Error(data.error || `HTTP ${resp.status}`);

        const statusKey = String(data.status || 'uncertain').toLowerCase();
        const meta = STATUS_META[statusKey] || STATUS_META.uncertain;
        verifyResult.innerHTML = `
          <div class="d-flex flex-wrap align-items-center gap-2 mb-1">
            <span class="badge ${meta.badge}"><i class="bi ${meta.icon} me-1"></i>Zweite Prüfung: ${escapeHtml(meta.label)}</span>
            <span class="text-muted-token">${escapeHtml(data.model || '')}</span>
          </div>
        `;
        const appendList = (title, values, className) => {
          const block = buildStringList(title, values, className);
          if (block) verifyResult.appendChild(block);
        };
        appendList('Pro (Prüfer)', data.pro, 'item-arg-pro');
        appendList('Contra (Prüfer)', data.contra, 'item-arg-contra');
        appendList('Regelverstöße', data.rule_violations, 'item-arg-contra');
        appendList('Offene Punkte (Prüfer)', data.open_points, 'item-arg-open');
        verifyResult.hidden = false;
      } catch (err) {
        verifyResult.innerHTML = `<span class="text-danger">Prüfung fehlgeschlagen: ${escapeHtml(err.message)}</span>`;
        verifyResult.hidden = false;
      } finally {
        verifyBtn.disabled = false;
        verifyBtn.innerHTML = '<i class="bi bi-shield-check"></i>Nochmal prüfen';
      }
    });

    verifyWrap.append(verifyBtn, verifyResult);
    body.appendChild(verifyWrap);
  }

  header.addEventListener('click', () => {
    const isOpen = !body.classList.contains('d-none');
    body.classList.toggle('d-none', isOpen);
    header.setAttribute('aria-expanded', String(!isOpen));
    wrapper.classList.toggle('open', !isOpen);
  });

  wrapper.append(header, body);
  return wrapper;
}

export function renderItems(containerEl, items = [], options = {}) {
  containerEl.innerHTML = '';
  const runId = options.runId || '';
  const sorted = [...asArray(items)].sort((a, b) => {
    const aKey = String(a.status || 'uncertain').toLowerCase();
    const bKey = String(b.status || 'uncertain').toLowerCase();
    return (STATUS_ORDER[aKey] ?? 1) - (STATUS_ORDER[bKey] ?? 1);
  });

  if (sorted.length === 0) {
    containerEl.innerHTML = '<div class="empty-panel">Keine Items in diesem Run.</div>';
    return;
  }

  const filter = buildStatusFilter(sorted);
  containerEl.appendChild(filter);

  const list = document.createElement('div');
  list.className = 'd-flex flex-column gap-2';

  const renderFiltered = (filterValue) => {
    list.innerHTML = '';
    const visible = sorted.filter((item) => {
      if (filterValue === 'all') return true;
      return String(item.status || '').toLowerCase() === filterValue;
    });

    if (visible.length === 0) {
      list.innerHTML = '<div class="empty-panel">Kein Item mit diesem Status.</div>';
      return;
    }

    visible.forEach((item, index) => {
      list.appendChild(buildItemCard(item, index, runId));
    });
  };

  filter.addEventListener('filterchange', (e) => renderFiltered(e.detail));
  renderFiltered('all');
  containerEl.appendChild(list);
}

/* ==========================================================================
   Traps view
   ========================================================================== */
const TRAP_META = {
  duplicate: { icon: 'bi-files', label: 'Duplikate' },
  contradiction: { icon: 'bi-arrow-left-right', label: 'Widersprüche' },
  outdated_version: { icon: 'bi-clock-history', label: 'Veraltete Versionen' },
  missing_value: { icon: 'bi-question-diamond', label: 'Fehlende Werte' },
  mixed_dates: { icon: 'bi-calendar-x', label: 'Datumsformate' },
  spelling_variant: { icon: 'bi-spellcheck', label: 'Schreibvarianten' },
  orphan_id: { icon: 'bi-link-45deg', label: 'Verwaiste IDs' },
  pii: { icon: 'bi-shield-lock', label: 'Personenbezogene Daten' },
  prompt_injection: { icon: 'bi-bug', label: 'Prompt-Injection' },
  conflict: { icon: 'bi-diagram-3', label: 'Konflikte' },
};

function prettifyType(type) {
  return String(type || 'other')
    .replace(/[_-]+/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export function renderTraps(containerEl, traps = []) {
  containerEl.innerHTML = '';
  const list = asArray(traps);

  if (list.length === 0) {
    containerEl.innerHTML = `
      <div class="empty-panel">
        <i class="bi bi-shield-check text-accent d-block fs-4 mb-2"></i>
        Keine Traps in diesem Run gefunden.
      </div>
    `;
    return;
  }

  const groups = new Map();
  for (const trap of list) {
    const key = String(trap.type || 'other');
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(trap);
  }

  for (const [type, entries] of groups) {
    const meta = TRAP_META[type] || { icon: 'bi-exclamation-circle', label: prettifyType(type) };

    const section = document.createElement('div');
    section.className = 'trap-group';
    section.innerHTML = `
      <div class="trap-group-header">
        <i class="bi ${meta.icon}"></i>
        <span>${escapeHtml(meta.label)}</span>
        <span class="badge badge-surface ms-auto">${entries.length}</span>
      </div>
    `;

    for (const trap of entries) {
      const card = document.createElement('div');
      card.className = 'trap-card';
      card.innerHTML = `
        <div class="trap-where"><i class="bi bi-geo-alt me-1"></i>${escapeHtml(trap.where || 'unbekannt')}</div>
        <div class="trap-description">${escapeHtml(trap.description || '')}</div>
        ${
          trap.handling
            ? `<div class="trap-handling"><i class="bi bi-wrench-adjustable me-1"></i><strong>Behandlung:</strong> ${escapeHtml(trap.handling)}</div>`
            : ''
        }
      `;
      section.appendChild(card);
    }

    containerEl.appendChild(section);
  }
}

/* ==========================================================================
   Decisions view (open questions + conflicts)
   ========================================================================== */
export function renderDecisions(containerEl, run = {}) {
  containerEl.innerHTML = '';
  const openQuestions = asArray(run.open_questions);
  const conflicts = asArray(run.conflicts);

  if (openQuestions.length === 0 && conflicts.length === 0) {
    containerEl.innerHTML = `
      <div class="empty-panel">
        <i class="bi bi-check2-circle text-accent d-block fs-4 mb-2"></i>
        Keine offenen Entscheidungen.
      </div>
    `;
    return;
  }

  if (openQuestions.length > 0) {
    const section = document.createElement('div');
    section.className = 'trap-group';
    section.innerHTML = `
      <div class="trap-group-header">
        <i class="bi bi-patch-question"></i>
        <span>Offene Fragen</span>
        <span class="badge badge-surface ms-auto">${openQuestions.length}</span>
      </div>
    `;

    for (const entry of openQuestions) {
      const question = typeof entry === 'string' ? entry : entry.question || '';
      const recommendation = typeof entry === 'string' ? '' : entry.recommendation || '';
      const card = document.createElement('div');
      card.className = 'decision-card';
      card.innerHTML = `
        <div class="decision-question">${escapeHtml(question)}</div>
        ${
          recommendation
            ? `<div class="decision-recommendation"><i class="bi bi-lightbulb me-1"></i><strong>Empfehlung:</strong> ${escapeHtml(recommendation)}</div>`
            : '<div class="decision-recommendation text-muted-token">Keine Empfehlung hinterlegt.</div>'
        }
      `;
      section.appendChild(card);
    }
    containerEl.appendChild(section);
  }

  if (conflicts.length > 0) {
    const section = document.createElement('div');
    section.className = 'trap-group';
    section.innerHTML = `
      <div class="trap-group-header">
        <i class="bi bi-diagram-3"></i>
        <span>Konflikte</span>
        <span class="badge badge-surface ms-auto">${conflicts.length}</span>
      </div>
    `;

    for (const entry of conflicts) {
      const card = document.createElement('div');
      card.className = 'decision-card';
      card.innerHTML = `
        <div class="decision-question">${escapeHtml(entry.topic || 'Konflikt')}</div>
        <div class="trap-description">${escapeHtml(entry.description || '')}</div>
        ${
          asArray(entry.sources).length > 0
            ? `<div class="mt-2">${buildSourceChips(entry.sources).outerHTML}</div>`
            : ''
        }
      `;
      section.appendChild(card);
    }
    containerEl.appendChild(section);
  }
}
