/**
 * API client for harness results:
 * - GET /api/runs
 * - GET /api/runs/<run_id>
 */

async function apiGet(url) {
  const resp = await fetch(url);
  let data = null;
  try {
    data = await resp.json();
  } catch {
    data = null;
  }
  if (!resp.ok) {
    throw new Error((data && data.error) || `HTTP ${resp.status}`);
  }
  return data;
}

export function listRuns() {
  return apiGet('/api/runs');
}

export function getRun(runId) {
  return apiGet(`/api/runs/${encodeURIComponent(runId)}`);
}
