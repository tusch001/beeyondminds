/**
 * Clean API client for the backend Workspaces endpoints:
 * - GET    /api/workspaces
 * - POST   /api/workspaces
 * - GET    /api/workspaces/<id>
 * - POST   /api/workspaces/<id>/files
 * - DELETE /api/workspaces/<id>/files/<name>
 * - DELETE /api/workspaces/<id>
 */

const TEXT_EXTENSIONS = new Set([
  'csv', 'tsv', 'txt', 'md', 'json', 'jsonl', 'yaml', 'yml',
  'xml', 'html', 'css', 'js', 'ts', 'py', 'sql', 'log', 'ini',
]);

function isLikelyTextFile(file) {
  if (file.type && (file.type.startsWith('text/') || file.type === 'application/json')) {
    return true;
  }
  const ext = (file.name.split('.').pop() || '').toLowerCase();
  return TEXT_EXTENSIONS.has(ext);
}

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || '');
      const base64 = result.includes(',') ? result.split(',')[1] : result;
      resolve(base64);
    };
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

/**
 * Converts browser File objects into API-ready payloads:
 * { name, content } for text files or { name, content_base64 } for binary files.
 * @param {Array<File>} files
 * @returns {Promise<Array<{ name: string, content?: string, content_base64?: string }>>}
 */
export async function serializeFilesForApi(files = []) {
  const results = [];
  for (const file of files) {
    if (!file) continue;
    const name = file.webkitRelativePath || file.name;
    if (isLikelyTextFile(file)) {
      const content = await file.text();
      results.push({ name, content });
    } else {
      const content_base64 = await readFileAsBase64(file);
      results.push({ name, content_base64 });
    }
  }
  return results;
}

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

export function listWorkspaces() {
  return apiRequest('/api/workspaces');
}

export function upsertWorkspace({ id, name, dataset, preset_id, mission }) {
  const body = { id, name };
  if (dataset) body.dataset = dataset;
  if (preset_id) body.preset_id = preset_id;
  if (mission) body.mission = mission;
  return apiRequest('/api/workspaces', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function getWorkspace(id) {
  return apiRequest(`/api/workspaces/${encodeURIComponent(id)}`);
}

export function uploadWorkspaceFiles(id, serializedFiles) {
  return apiRequest(`/api/workspaces/${encodeURIComponent(id)}/files`, {
    method: 'POST',
    body: JSON.stringify({ files: serializedFiles }),
  });
}

export function deleteWorkspaceFile(id, fileName) {
  return apiRequest(
    `/api/workspaces/${encodeURIComponent(id)}/files/${encodeURIComponent(fileName)}`,
    { method: 'DELETE' }
  );
}

export function deleteWorkspace(id) {
  return apiRequest(`/api/workspaces/${encodeURIComponent(id)}`, {
    method: 'DELETE',
  });
}
