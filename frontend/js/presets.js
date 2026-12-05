/**
 * API client for the backend preset store (`/api/presets`).
 * Presets are persisted server-side; API keys are only returned masked.
 */

async function apiRequest(url, options = {}) {
  const resp = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  });
  let data = null;
  try {
    data = await resp.json();
  } catch {
    data = null;
  }
  if (resp.status === 401) {
    window.dispatchEvent(new CustomEvent('bm:auth-required'));
  }
  if (!resp.ok) {
    throw new Error((data && data.error) || `HTTP ${resp.status}`);
  }
  return data;
}

export function listPresets() {
  return apiRequest('/api/presets');
}

/**
 * Creates or updates a preset. Omit `api_key`/`critic_api_key` to keep
 * the stored secret unchanged.
 */
export function savePresetRemote(preset) {
  return apiRequest('/api/presets', {
    method: 'POST',
    body: JSON.stringify(preset),
  });
}

export function deletePresetRemote(id) {
  return apiRequest(`/api/presets/${encodeURIComponent(id)}`, {
    method: 'DELETE',
  });
}
