import { getRun, listRuns } from './results.js?v=critic-1';
import {
  renderDecisions,
  renderItems,
  renderSummary,
  renderTraps,
} from './results-view.js?v=critic-1';

/**
 * Wires the results viewer (run picker, summary, items, traps, decisions)
 * to the existing DOM. Kept separate from app.js to stay modular.
 */
export function initResultsView() {
  const dom = {
    view: document.getElementById('results-view'),
    runSelect: document.getElementById('run-select'),
    btnRefresh: document.getElementById('btn-refresh-runs'),
    meta: document.getElementById('results-meta'),
    alert: document.getElementById('results-alert'),
    summary: document.getElementById('results-summary'),
    badgeItems: document.getElementById('badge-items'),
    badgeTraps: document.getElementById('badge-traps'),
    badgeDecisions: document.getElementById('badge-decisions'),
    panelItems: document.getElementById('results-panel-items'),
    panelTraps: document.getElementById('results-panel-traps'),
    panelDecisions: document.getElementById('results-panel-decisions'),
    tabs: document.getElementById('results-tabs'),
  };

  let activeRun = null;
  let loadedRuns = [];

  function setAlert(message, variant = 'danger') {
    dom.alert.innerHTML = message
      ? `<div class="alert alert-${variant} py-2 px-3 small mb-3">${message}</div>`
      : '';
  }

  function renderRun(run) {
    activeRun = run;
    const summary = run.summary || {};
    renderSummary(dom.summary, summary);
    renderItems(dom.panelItems, run.items || [], { runId: run.run_id });
    renderTraps(dom.panelTraps, run.traps || []);
    renderDecisions(dom.panelDecisions, run);

    dom.badgeItems.textContent = String(summary.items ?? (run.items || []).length);
    dom.badgeTraps.textContent = String(summary.traps_found ?? (run.traps || []).length);
    dom.badgeDecisions.textContent = String(
      (run.open_questions || []).length + (run.conflicts || []).length
    );

    dom.meta.textContent = `${run.mission || run.run_id || ''} · ${
      run.created ? new Date(run.created).toLocaleString('de-DE') : ''
    }`;
  }

  function renderEmpty(message) {
    activeRun = null;
    dom.summary.innerHTML = '';
    dom.panelItems.innerHTML = `<div class="empty-panel">${message}</div>`;
    dom.panelTraps.innerHTML = '';
    dom.panelDecisions.innerHTML = '';
    dom.badgeItems.textContent = '0';
    dom.badgeTraps.textContent = '0';
    dom.badgeDecisions.textContent = '0';
    dom.meta.textContent = '';
  }

  async function loadRun(runId) {
    if (!runId) {
      renderEmpty('Kein Run ausgewählt.');
      return;
    }
    setAlert('');
    try {
      const run = await getRun(runId);
      renderRun(run);
    } catch (err) {
      renderEmpty('Run konnte nicht geladen werden.');
      setAlert(`Run „${runId}“ konnte nicht geladen werden: ${err.message}`);
    }
  }

  async function refreshRuns() {
    const previous = dom.runSelect.value;
    try {
      const data = await listRuns();
      const runs = Array.isArray(data) ? data : Array.isArray(data?.runs) ? data.runs : [];
      loadedRuns = runs;
      dom.runSelect.innerHTML = '';

      if (runs.length === 0) {
        dom.runSelect.innerHTML = '<option value="">Keine Runs verfügbar</option>';
        renderEmpty('Noch keine Runs vorhanden. Starte zuerst einen Harness-Run.');
        return;
      }

      for (const run of runs) {
        const option = document.createElement('option');
        option.value = run.run_id;
        option.textContent = `${run.run_id}${run.mission ? ` · ${run.mission}` : ''}`;
        dom.runSelect.appendChild(option);
      }

      const keep = runs.some((r) => r.run_id === previous) ? previous : runs[0].run_id;
      dom.runSelect.value = keep;
      await loadRun(keep);
    } catch (err) {
      setAlert(`Runs konnten nicht geladen werden: ${err.message}`);
      renderEmpty('Backend nicht erreichbar.');
    }
  }

  function switchTab(tabName) {
    const mapping = {
      items: dom.panelItems,
      traps: dom.panelTraps,
      decisions: dom.panelDecisions,
    };
    for (const [name, panel] of Object.entries(mapping)) {
      panel.classList.toggle('d-none', name !== tabName);
    }
    for (const btn of dom.tabs.querySelectorAll('button[data-tab]')) {
      btn.classList.toggle('active', btn.dataset.tab === tabName);
    }
  }

  dom.runSelect.addEventListener('change', () => loadRun(dom.runSelect.value));
  dom.btnRefresh.addEventListener('click', refreshRuns);
  dom.tabs.addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-tab]');
    if (btn) switchTab(btn.dataset.tab);
  });

  return {
    refreshRuns,
    show: async () => {
      if (loadedRuns.length === 0) {
        await refreshRuns();
      }
    },
    get activeRun() {
      return activeRun;
    },
  };
}
