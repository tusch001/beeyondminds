import { deletePerk, getAllPerks, savePerk } from './db.js';
import {
  getAuthState,
  login as loginRequest,
  logout as logoutRequest,
  register as registerRequest,
} from './auth.js';
import {
  deletePresetRemote,
  listPresets,
  savePresetRemote,
} from './presets.js';
import {
  renderActivePresetInfo,
  renderFileTypeDropdown,
  renderFolderView,
  renderMessages,
  renderPendingAttachments,
  renderPerks,
  renderSessions,
  renderWorkspaceList,
} from './renderers.js';
import {
  addLLMMessageToActiveSession,
  addMessageToActiveSession,
  addPendingAttachments,
  clearOpenedFolder,
  clearPendingAttachments,
  createSession,
  deleteSession,
  getActivePerk,
  getActiveSession,
  removePendingAttachment,
  selectPerk,
  selectSession,
  selectWorkspace,
  setActiveWorkspace,
  setFolderError,
  setLeftSidebarOpen,
  setOpenedFolder,
  setPerks,
  setRightSidebarOpen,
  setSessionWorkspace,
  setWorkspaceFiles,
  setWorkspaces,
  state,
  subscribe,
} from './state.js';
import {
  deleteWorkspace,
  deleteWorkspaceFile,
  getWorkspace,
  listWorkspaces,
  serializeFilesForApi,
  uploadWorkspaceFiles,
  upsertWorkspace,
} from './workspaces.js';
import { initResultsView } from './results-controller.js?v=critic-2';

// DOM references
const dom = {
  leftSidebarWrapper: document.getElementById('left-sidebar-wrapper'),
  leftSidebar: document.getElementById('left-sidebar'),
  rightSidebarWrapper: document.getElementById('right-sidebar-wrapper'),
  rightSidebar: document.getElementById('right-sidebar'),
  sessionList: document.getElementById('session-list'),
  btnNewSession: document.getElementById('btn-new-session'),
  btnToggleLeft: document.getElementById('btn-toggle-left'),
  btnCollapseLeft: document.getElementById('btn-collapse-left'),
  btnCollapseRight: document.getElementById('btn-collapse-right'),
  btnExportChat: document.getElementById('btn-export-chat'),
  btnViewChat: document.getElementById('btn-view-chat'),
  btnViewResults: document.getElementById('btn-view-results'),
  chatView: document.getElementById('chat-view'),
  resultsViewEl: document.getElementById('results-view'),
  btnOpenFolder: document.getElementById('btn-open-folder'),
  hiddenFolderInput: document.getElementById('hidden-folder-input'),
  workspaceList: document.getElementById('workspace-list'),
  folderContent: document.getElementById('folder-content'),
  currentSessionTitle: document.getElementById('current-session-title'),
  chatScrollContainer: document.getElementById('chat-scroll-container'),
  chatEmptyState: document.getElementById('chat-empty-state'),
  chatList: document.getElementById('chat-list'),
  pendingIndicator: document.getElementById('harness-pending'),
  fileTypeMenu: document.getElementById('file-type-menu'),
  hiddenFileInput: document.getElementById('hidden-file-input'),
  pendingAttachments: document.getElementById('pending-attachments'),
  chatForm: document.getElementById('chat-form'),
  chatInput: document.getElementById('chat-input'),
  btnSend: document.getElementById('btn-send'),
  perkList: document.getElementById('perk-list'),
  activePerkIndicator: document.getElementById('active-perk-indicator'),
  composerPresetInfo: document.getElementById('composer-preset-info'),
  btnAddPerk: document.getElementById('btn-add-perk'),
  perkModalEl: document.getElementById('perkModal'),
  perkModalLabel: document.getElementById('perkModalLabel'),
  perkForm: document.getElementById('perk-form'),
  perkId: document.getElementById('perk-id'),
  perkName: document.getElementById('perk-name'),
  perkUrl: document.getElementById('perk-url'),
  perkUrlDropdown: document.getElementById('perk-url-dropdown'),
  perkModel: document.getElementById('perk-model'),
  perkCriticModel: document.getElementById('perk-critic-model'),
  perkCriticUrl: document.getElementById('perk-critic-url'),
  perkCriticApiKey: document.getElementById('perk-critic-apikey'),
  perkCriticMode: document.getElementById('perk-critic-mode'),
  perkModelOptions: document.getElementById('perk-model-options'),
  perkModelHint: document.getElementById('perk-model-hint'),
  btnLoadModels: document.getElementById('btn-load-models'),
  perkApiKey: document.getElementById('perk-apikey'),
  btnToggleApiKey: document.getElementById('btn-toggle-apikey'),
  perkModeLocal: document.getElementById('perk-mode-local'),
  perkModeExternal: document.getElementById('perk-mode-external'),
  btnDeletePerk: document.getElementById('btn-delete-perk'),
  settingsForm: document.getElementById('settings-form'),
  searchProvider: document.getElementById('search-provider'),
  searchBraveKey: document.getElementById('search-brave-key'),
  searchTavilyKey: document.getElementById('search-tavily-key'),
  searchSearxngUrl: document.getElementById('search-searxng-url'),
  searchStatus: document.getElementById('search-status'),
  settingsStatus: document.getElementById('settings-status'),
  btnAuth: document.getElementById('btn-auth'),
  authButtonLabel: document.getElementById('auth-button-label'),
  authModalEl: document.getElementById('authModal'),
  authTitleText: document.getElementById('auth-title-text'),
  authForm: document.getElementById('auth-form'),
  authUsername: document.getElementById('auth-username'),
  authPassword: document.getElementById('auth-password'),
  authStatus: document.getElementById('auth-status'),
  authHint: document.getElementById('auth-hint'),
  authSignedIn: document.getElementById('auth-signed-in'),
  authUsernameDisplay: document.getElementById('auth-username-display'),
  authTabLogin: document.getElementById('auth-tab-login'),
  authTabRegister: document.getElementById('auth-tab-register'),
  btnAuthSubmit: document.getElementById('btn-auth-submit'),
  btnLogout: document.getElementById('btn-logout'),
};

const perkModal = new bootstrap.Modal(dom.perkModalEl);
const authModal = new bootstrap.Modal(dom.authModalEl);
let selectedFileCategory = null;
let resultsView = null;
let authState = { authenticated: false, user: null, has_users: false };

function switchView(viewName) {
  const isResults = viewName === 'results';

  dom.chatView.classList.toggle('d-none', isResults);
  dom.resultsViewEl.classList.toggle('d-none', !isResults);
  dom.btnViewChat.classList.toggle('active', !isResults);
  dom.btnViewResults.classList.toggle('active', isResults);
  dom.btnViewChat.setAttribute('aria-selected', String(!isResults));
  dom.btnViewResults.setAttribute('aria-selected', String(isResults));

  if (isResults && resultsView) {
    resultsView.show();
  }
}

function formatNow() {
  return new Date().toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
}

function autoResizeTextarea() {
  dom.chatInput.style.height = 'auto';
  dom.chatInput.style.height = `${Math.min(dom.chatInput.scrollHeight, 180)}px`;
}

async function refreshWorkspaces(selectId = null) {
  try {
    const list = await listWorkspaces();
    setWorkspaces(list);
    let target = selectId
      || state.activeWorkspaceId
      || (getActiveSession() && getActiveSession().workspaceId)
      || (list[0] && list[0].id)
      || null;
    if (target && !list.some((w) => w.id === target)) {
      target = list[0] ? list[0].id : null;
    }
    if (target) {
      selectWorkspace(target);
    } else {
      setActiveWorkspace(null);
      setWorkspaceFiles([]);
    }
    await syncActiveWorkspace();
  } catch {
    setWorkspaces([]);
    setActiveWorkspace(null);
    setWorkspaceFiles([]);
  }
}

async function syncActiveWorkspace() {
  const wsId = state.activeWorkspaceId;
  if (!wsId) {
    setActiveWorkspace(null);
    setWorkspaceFiles([]);
    return;
  }
  try {
    const ws = await getWorkspace(wsId);
    if (!ws) {
      setActiveWorkspace(null);
      setWorkspaceFiles([]);
      return;
    }
    setActiveWorkspace(ws);
    setWorkspaceFiles(ws.files || []);
    const session = getActiveSession();
    if (session) setSessionWorkspace(session.id, ws.id);
    if (ws.kind === 'linked' && ws.local_path) {
      setOpenedFolder({
        name: ws.name || ws.local_path,
        path: ws.local_path,
        tree: buildTreeFromEntries(ws.files || []),
      });
    }
  } catch {
    setActiveWorkspace(null);
    setWorkspaceFiles([]);
  }
}

async function handleDeleteWorkspace(ws) {
  if (!ws || !ws.id) return;
  if (!window.confirm(`Workspace „${ws.name || ws.id}“ entfernen? Der lokale Ordner bleibt erhalten.`)) {
    return;
  }
  try {
    await deleteWorkspace(ws.id);
    if (state.activeWorkspaceId === ws.id) {
      selectWorkspace(null);
    }
    await refreshWorkspaces();
  } catch (err) {
    setFolderError(`Workspace konnte nicht entfernt werden: ${err.message}`);
  }
}

function renderAll() {
  renderSessions(dom.sessionList, state, {
    onSelect: (id) => {
      selectSession(id);
      dom.leftSidebarWrapper.classList.remove('is-open');
      syncActiveWorkspace();
    },
    onDelete: (id) => {
      deleteSession(id);
      syncActiveWorkspace();
    },
  });

  renderWorkspaceList(dom.workspaceList, state, {
    onSelect: (id) => {
      selectWorkspace(id);
      syncActiveWorkspace();
    },
    onDelete: (ws) => handleDeleteWorkspace(ws),
  });

  renderFolderView(dom.folderContent, state, {
    onClear: () => clearOpenedFolder(),
    onDeleteFile: async (fileName) => {
      if (!state.activeWorkspaceId) return;
      try {
        await deleteWorkspaceFile(state.activeWorkspaceId, fileName);
        await syncActiveWorkspace();
      } catch {
        setFolderError(`Datei „${fileName}“ konnte nicht gelöscht werden.`);
      }
    },
  });

  renderMessages(
    dom.chatList,
    dom.chatEmptyState,
    dom.currentSessionTitle,
    dom.chatScrollContainer
  );

  renderPendingAttachments(
    dom.pendingAttachments,
    state.pendingAttachments,
    (id) => removePendingAttachment(id)
  );

  renderPerks(dom.perkList, dom.activePerkIndicator, state, {
    onSelect: (id) => selectPerk(id),
    onEdit: (perk) => openPerkModal(perk),
  });

  renderActivePresetInfo(dom.composerPresetInfo, getActivePerk());

  dom.leftSidebarWrapper.classList.toggle('is-collapsed', !state.leftSidebarOpen);
  dom.btnCollapseLeft.setAttribute('aria-expanded', String(state.leftSidebarOpen));
  dom.btnCollapseLeft.title = state.leftSidebarOpen
    ? 'Linke Sidebar einklappen'
    : 'Linke Sidebar ausklappen';

  dom.rightSidebarWrapper.classList.toggle('is-collapsed', !state.rightSidebarOpen);
  dom.btnCollapseRight.setAttribute('aria-expanded', String(state.rightSidebarOpen));
  dom.btnCollapseRight.title = state.rightSidebarOpen
    ? 'Rechte Sidebar einklappen'
    : 'Rechte Sidebar ausklappen';
}

function updateUrlPresetsForMode() {
  const mode = dom.perkModeExternal.checked ? 'external' : 'local';
  const items = dom.perkUrlDropdown.querySelectorAll('li');

  for (const li of items) {
    const btn = li.querySelector('button[data-mode]');
    if (!btn) {
      li.classList.add('d-none'); // Hide divider when filtered
      continue;
    }
    li.classList.toggle('d-none', btn.dataset.mode !== mode);
  }
}

function openPerkModal(perk = null) {
  dom.perkForm.reset();
  dom.perkApiKey.type = 'password';
  dom.btnToggleApiKey.innerHTML = '<i class="bi bi-eye"></i>';
  dom.perkModelOptions.innerHTML = '';
  dom.perkModelHint.textContent = '';
  dom.perkApiKey.placeholder = 'sk-...';
  dom.perkCriticApiKey.placeholder = 'Nur nötig, wenn der Critic einen anderen Anbieter nutzt';

  if (perk) {
    dom.perkModalLabel.textContent = 'Preset bearbeiten';
    dom.perkId.value = perk.id;
    dom.perkName.value = perk.name || '';
    dom.perkUrl.value = perk.url || '';
    dom.perkModel.value = perk.model || '';
    dom.perkCriticModel.value = perk.criticModel || '';
    dom.perkCriticUrl.value = perk.criticUrl || '';
    dom.perkCriticApiKey.value = perk.criticApiKey || '';
    dom.perkCriticMode.value = perk.criticMode || 'inherit';
    dom.perkApiKey.value = perk.apiKey || '';
    dom.perkModeLocal.checked = perk.mode !== 'external';
    dom.perkModeExternal.checked = perk.mode === 'external';
    dom.btnDeletePerk.classList.remove('d-none');

    if (perk.hasApiKey && !perk.apiKey) {
      dom.perkApiKey.placeholder = '•••• gespeichert – leer lassen = beibehalten';
    }
    if (perk.hasCriticApiKey && !perk.criticApiKey) {
      dom.perkCriticApiKey.placeholder = '•••• gespeichert – leer lassen = beibehalten';
    }
  } else {
    dom.perkModalLabel.textContent = 'Preset hinzufügen';
    dom.perkId.value = '';
    dom.perkCriticMode.value = 'inherit';
    dom.perkModeLocal.checked = true;
    dom.btnDeletePerk.classList.add('d-none');
  }

  updateUrlPresetsForMode();
  perkModal.show();
}

async function sendHarnessReply(userText, attachments) {
  const activePerk = getActivePerk();
  const session = getActiveSession();
  const workdir = (state.activeWorkspace && (state.activeWorkspace.local_path || state.activeWorkspace.name))
    || (state.openedFolder && (state.openedFolder.path || state.openedFolder.name))
    || (activePerk && activePerk.workdir)
    || '';
  showPendingIndicator();

  const rawFiles = (attachments || []).map((a) => a.rawFile).filter(Boolean);
  let serializedFiles = [];
  if (rawFiles.length > 0) {
    try {
      serializedFiles = await serializeFilesForApi(rawFiles);
    } catch {
      serializedFiles = [];
    }
  }

  const payload = {
    message: userText || '(nur Anhänge)',
    workspace_id: state.activeWorkspaceId || '',
    session_id: session ? session.id : '',
    preset_id: activePerk ? activePerk.id : '',
    workdir,
    local_path: (state.activeWorkspace && state.activeWorkspace.local_path)
      || (state.openedFolder && state.openedFolder.path)
      || '',
    endpoint: activePerk && activePerk.url ? activePerk.url : '',
    api_key: activePerk && activePerk.apiKey ? activePerk.apiKey : '',
    model: activePerk && activePerk.model ? activePerk.model : '',
    critic_model: activePerk && activePerk.criticModel ? activePerk.criticModel : '',
    critic_url: activePerk && activePerk.criticUrl ? activePerk.criticUrl : '',
    critic_api_key: activePerk && activePerk.criticApiKey ? activePerk.criticApiKey : '',
    critic_mode: activePerk && activePerk.criticMode ? activePerk.criticMode : 'inherit',
    mode: activePerk && activePerk.mode ? activePerk.mode : '',
  };
  if (serializedFiles.length > 0) {
    payload.files = serializedFiles;
  }

  try {
    const resp = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();
    if (!resp.ok || data.error) {
      throw new Error(data.error || `HTTP ${resp.status}`);
    }

    const variantMap = { verified: 'success', uncertain: 'warning', escalated: 'danger' };
    const statusKey = String(data.status || 'uncertain').toLowerCase();
    const confPct = Math.round((Number(data.confidence) || 0) * 100);

    addLLMMessageToActiveSession(data.markdown || data.answer || 'Keine Antwort.', {
      status: {
        variant: variantMap[statusKey] || 'info',
        label: statusKey.toUpperCase(),
        detail: `${confPct}% Konfidenz · ${activePerk ? activePerk.name : 'Harness'} · ${workdir || 'Web-Q&A'}`,
      },
      attachments,
      timestamp: formatNow(),
    });

    if (serializedFiles.length > 0) {
      syncActiveWorkspace();
    }
  } catch (err) {
    addLLMMessageToActiveSession(
      `#### Backend nicht erreichbar / Fehler\n\`${err.message}\`\n\n> Starte den Server mit \`python harness/server.py\` im Repo-Root.`,
      {
        status: {
          variant: 'danger',
          label: 'Fehler',
          detail: 'API-Aufruf fehlgeschlagen',
        },
        attachments,
        timestamp: formatNow(),
      },
    );
  } finally {
    hidePendingIndicator();
  }
}

function handleSendMessage(event) {
  event.preventDefault();
  const text = dom.chatInput.value.trim();
  const attachments = [...state.pendingAttachments];

  if (!text && attachments.length === 0) return;

  const userBlocks = [];
  if (attachments.length > 0) {
    userBlocks.push({ type: 'attachments', files: attachments });
  }
  if (text) {
    userBlocks.push({ type: 'text', content: text });
  }

  addMessageToActiveSession({
    id: crypto.randomUUID(),
    role: 'user',
    timestamp: formatNow(),
    blocks: userBlocks,
  });

  dom.chatInput.value = '';
  autoResizeTextarea();
  clearPendingAttachments();

  sendHarnessReply(text, attachments);
}

function mapBackendPreset(preset) {
  return {
    id: preset.id,
    name: preset.name || 'Preset',
    url: preset.url || '',
    model: preset.model || '',
    criticModel: preset.critic_model || '',
    criticUrl: preset.critic_url || '',
    criticMode: preset.critic_mode || 'inherit',
    apiKey: '',
    criticApiKey: '',
    hasApiKey: Boolean(preset.has_api_key),
    hasCriticApiKey: Boolean(preset.has_critic_api_key),
    apiKeyMasked: preset.api_key_masked || '',
    criticApiKeyMasked: preset.critic_api_key_masked || '',
    mode: preset.mode === 'external' ? 'external' : 'local',
    workdir: preset.workdir || '',
    provider: preset.provider || '',
    webSearch: Boolean(preset.web_search),
    isDefault: Boolean(preset.is_default),
    source: 'backend',
  };
}

function mapLocalPreset(perk) {
  return {
    ...perk,
    apiKey: perk.apiKey || '',
    criticApiKey: perk.criticApiKey || '',
    hasApiKey: Boolean(perk.apiKey),
    hasCriticApiKey: Boolean(perk.criticApiKey),
    source: 'local',
  };
}

async function loadPresets() {
  try {
    const remote = await listPresets();
    const mapped = (Array.isArray(remote) ? remote : []).map(mapBackendPreset);
    if (mapped.length > 0) {
      setPerks(mapped);
      return;
    }

    // Backend store is empty: migrate presets that still live in IndexedDB.
    const local = await getAllPerks().catch(() => []);
    if (local.length === 0) {
      setPerks([]);
      return;
    }

    setPerks(local.map(mapLocalPreset));
    await Promise.allSettled(
      local.map((perk) =>
        savePresetRemote({
          id: perk.id,
          name: perk.name,
          url: perk.url,
          model: perk.model || '',
          critic_model: perk.criticModel || '',
          critic_url: perk.criticUrl || '',
          critic_mode: perk.criticMode || 'inherit',
          api_key: perk.apiKey || undefined,
          critic_api_key: perk.criticApiKey || undefined,
          workdir: perk.workdir || '',
          mode: perk.mode || 'local',
        })
      )
    );

    const migrated = await listPresets().catch(() => []);
    if (Array.isArray(migrated) && migrated.length > 0) {
      setPerks(migrated.map(mapBackendPreset));
    }
  } catch {
    // Older server without /api/presets: keep local-only presets working.
    const local = await getAllPerks().catch(() => []);
    setPerks(local.map(mapLocalPreset));
  }
}

function buildPresetPayload() {
  const mode = dom.perkModeExternal.checked ? 'external' : 'local';
  const payload = {
    name: dom.perkName.value.trim(),
    url: dom.perkUrl.value.trim(),
    model: dom.perkModel.value.trim(),
    critic_model: dom.perkCriticModel.value.trim(),
    critic_url: dom.perkCriticUrl.value.trim(),
    critic_mode: dom.perkCriticMode.value,
    mode,
  };

  const id = dom.perkId.value;
  if (id) payload.id = id;

  const apiKey = dom.perkApiKey.value.trim();
  if (apiKey) payload.api_key = apiKey;
  const criticApiKey = dom.perkCriticApiKey.value.trim();
  if (criticApiKey) payload.critic_api_key = criticApiKey;

  return payload;
}

async function handleSavePerk(event) {
  event.preventDefault();
  const payload = buildPresetPayload();

  try {
    const saved = await savePresetRemote(payload);
    await loadPresets();
    if (saved?.id) selectPerk(saved.id);
    perkModal.hide();
  } catch (err) {
    // Fallback: older server without /api/presets keeps using IndexedDB.
    if (/HTTP 404|Not Found/i.test(err.message)) {
      const saved = await savePerk({
        id: payload.id,
        name: payload.name,
        url: payload.url,
        model: payload.model,
        criticModel: payload.critic_model,
        criticUrl: payload.critic_url,
        criticApiKey: dom.perkCriticApiKey.value,
        criticMode: payload.critic_mode,
        apiKey: dom.perkApiKey.value,
        mode: payload.mode,
      });
      const allPerks = await getAllPerks();
      setPerks(allPerks.map(mapLocalPreset));
      selectPerk(saved.id);
      perkModal.hide();
      return;
    }
    dom.perkModelHint.textContent = `Speichern fehlgeschlagen: ${err.message}`;
  }
}

async function handleDeletePerk() {
  const id = dom.perkId.value;
  if (!id) return;

  try {
    await deletePresetRemote(id);
    await loadPresets();
    perkModal.hide();
  } catch (err) {
    if (/HTTP 404|Not Found/i.test(err.message)) {
      await deletePerk(id);
      const allPerks = await getAllPerks();
      setPerks(allPerks.map(mapLocalPreset));
      perkModal.hide();
      return;
    }
    dom.perkModelHint.textContent = `Löschen fehlgeschlagen: ${err.message}`;
  }
}

function sortNodes(nodes) {
  return nodes.sort((a, b) => {
    if (a.kind !== b.kind) return a.kind === 'directory' ? -1 : 1;
    return a.name.localeCompare(b.name, 'de');
  });
}

async function readDirectoryHandle(dirHandle, depth = 0, maxDepth = 4) {
  const nodes = [];
  for await (const entry of dirHandle.values()) {
    if (entry.kind === 'directory') {
      const children =
        depth < maxDepth ? await readDirectoryHandle(entry, depth + 1, maxDepth) : [];
      nodes.push({ name: entry.name, kind: 'directory', children });
    } else {
      nodes.push({ name: entry.name, kind: 'file' });
    }
  }
  return sortNodes(nodes);
}

function buildTreeFromFileList(fileList) {
  const files = Array.from(fileList || []);
  if (files.length === 0) return { name: 'Ordner', tree: [] };

  const rootName = (files[0].webkitRelativePath || '').split('/')[0] || 'Ordner';
  const rootMap = new Map();

  for (const file of files) {
    const parts = (file.webkitRelativePath || file.name).split('/').slice(1);
    if (parts.length === 0) continue;

    let currentMap = rootMap;
    for (let i = 0; i < parts.length; i += 1) {
      const part = parts[i];
      const isFile = i === parts.length - 1;

      if (isFile) {
        currentMap.set(`file:${part}`, { name: part, kind: 'file' });
      } else {
        const key = `dir:${part}`;
        if (!currentMap.has(key)) {
          currentMap.set(key, { name: part, kind: 'directory', childrenMap: new Map() });
        }
        currentMap = currentMap.get(key).childrenMap;
      }
    }
  }

  function mapToNodes(map) {
    const nodes = [];
    for (const entry of map.values()) {
      if (entry.kind === 'directory') {
        nodes.push({
          name: entry.name,
          kind: 'directory',
          children: mapToNodes(entry.childrenMap),
        });
      } else {
        nodes.push(entry);
      }
    }
    return sortNodes(nodes);
  }

  return { name: rootName, tree: mapToNodes(rootMap) };
}

async function collectFilesFromDirectoryHandle(dirHandle, prefix = '', depth = 0, maxDepth = 4) {
  const collected = [];
  for await (const entry of dirHandle.values()) {
    const relPath = prefix ? `${prefix}/${entry.name}` : entry.name;
    if (entry.kind === 'directory') {
      if (depth < maxDepth) {
        const sub = await collectFilesFromDirectoryHandle(entry, relPath, depth + 1, maxDepth);
        collected.push(...sub);
      }
    } else {
      const file = await entry.getFile();
      collected.push({ file, relPath });
    }
  }
  return collected;
}

async function uploadFilesToActiveWorkspace(fileEntries) {
  if (!fileEntries || fileEntries.length === 0) return;

  const session = getActiveSession();
  const activePerk = getActivePerk();
  try {
    let wsId = state.activeWorkspace && state.activeWorkspace.kind === 'managed'
      ? state.activeWorkspace.id
      : null;
    if (!wsId) {
      const created = await upsertWorkspace({
        name: (session && session.title) || 'Uploads',
        preset_id: activePerk ? activePerk.id : undefined,
      });
      wsId = created.id;
    }
    const rawFiles = fileEntries.map((item) => item.file || item);
    const serialized = await serializeFilesForApi(rawFiles);
    if (serialized.length > 0) {
      await uploadWorkspaceFiles(wsId, serialized);
      await refreshWorkspaces(wsId);
    }
  } catch {
    // Backend workspace API might not be active yet; local tree still renders
  }
}

async function loadAvailableModels() {
  const url = (dom.perkUrl.value || '').trim();
  const presetId = dom.perkId.value || '';

  dom.btnLoadModels.disabled = true;
  dom.perkModelHint.textContent = 'Lade Modelle …';
  try {
    const resp = await fetch('/api/models', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        url,
        preset_id: presetId,
        api_key: dom.perkApiKey.value || '',
      }),
    });
    const data = await resp.json();
    if (!resp.ok || data.error) {
      throw new Error(data.error || `HTTP ${resp.status}`);
    }
    dom.perkModelOptions.innerHTML = '';
    for (const m of (data.models || []).slice(0, 200)) {
      const opt = document.createElement('option');
      opt.value = m.id;
      opt.label = m.name || m.id;
      dom.perkModelOptions.appendChild(opt);
    }
    dom.perkModelHint.textContent = `${data.count} Modelle geladen – tippen oder aus der Liste wählen.`;
  } catch (err) {
    dom.perkModelHint.textContent = `Modelle konnten nicht geladen werden: ${err.message}`;
  } finally {
    dom.btnLoadModels.disabled = false;
  }
}

function buildTreeFromEntries(entries) {
  const root = [];
  const ensureDir = (parts) => {
    let level = root;
    let node = null;
    for (const part of parts) {
      node = level.find((n) => n.kind === 'directory' && n.name === part);
      if (!node) {
        node = { name: part, kind: 'directory', children: [] };
        level.push(node);
      }
      level = node.children;
    }
    return level;
  };

  for (const entry of entries || []) {
    const rel = String(entry.rel_path || entry.name || '').replace(/\\/g, '/');
    const parts = rel.split('/').filter(Boolean);
    if (parts.length === 0) continue;
    if (entry.kind === 'directory') {
      ensureDir(parts);
    } else {
      const parent = ensureDir(parts.slice(0, -1));
      const name = parts[parts.length - 1];
      if (!parent.some((n) => n.kind === 'file' && n.name === name)) {
        parent.push({ name, kind: 'file' });
      }
    }
  }
  return sortNodes(root);
}

async function handleOpenFolder() {
  // Preferred: native OS folder dialog via the local backend (creates a NEW linked workspace).
  try {
    const resp = await fetch('/api/pick-folder', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    });
    const data = await resp.json();
    if (!resp.ok || data.error) {
      throw new Error(data.error || `HTTP ${resp.status}`);
    }
    if (data.cancelled || !data.path) {
      return;
    }
    const ws = data.workspace;
    if (!ws) {
      throw new Error('Backend did not return a workspace.');
    }
    await refreshWorkspaces(ws.id);
    return;
  } catch {
    // Fall back to browser directory picker (e.g. server not reachable).
  }

  if (typeof window.showDirectoryPicker === 'function') {
    try {
      const dirHandle = await window.showDirectoryPicker({ mode: 'read' });
      const tree = await readDirectoryHandle(dirHandle);
      setOpenedFolder({ name: dirHandle.name, tree });
      const files = await collectFilesFromDirectoryHandle(dirHandle);
      await uploadFilesToActiveWorkspace(files);
    } catch (err) {
      if (err && err.name === 'AbortError') {
        return; // Benutzer hat die Auswahl abgebrochen
      }
      setFolderError('Der Ordner konnte nicht geöffnet werden. Bitte Berechtigungen prüfen.');
    }
  } else {
    dom.hiddenFolderInput.click();
  }
}

function exportActiveSessionAsMarkdown() {
  const session = getActiveSession();
  if (!session) return;

  const lines = [
    `# ${session.title || 'Chat-Export'}`,
    '',
    `_Exportiert am ${new Date().toLocaleString('de-DE')}_`,
    '',
    '---',
    '',
  ];

  for (const msg of session.messages || []) {
    const author = msg.role === 'user' ? 'Du' : 'Assistent';
    const time = msg.timestamp ? ` (${msg.timestamp})` : '';
    lines.push(`## ${author}${time}`, '');

    for (const block of msg.blocks || []) {
      if (block.type === 'status') {
        const detail = block.detail ? ` – ${block.detail}` : '';
        lines.push(`> **Status:** ${block.label || ''}${detail}`, '');
      } else if (block.type === 'markdown' || block.type === 'text') {
        lines.push(block.content || '', '');
      } else if (block.type === 'code') {
        lines.push(`\`\`\`${block.language || ''}`, block.content || '', '```', '');
      } else if (block.type === 'attachments' && block.files?.length) {
        lines.push('**Anhänge:**');
        for (const f of block.files) {
          lines.push(`- ${f.name}`);
        }
        lines.push('');
      }
    }
  }

  const slug = (session.title || 'chat')
    .toLowerCase()
    .replace(/[^a-z0-9äöüß]+/gi, '-')
    .replace(/^-+|-+$/g, '') || 'chat';

  const blob = new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${slug}.md`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

async function loadSettings() {
  const resp = await fetch('/api/settings');
  const data = await resp.json();
  if (!resp.ok) throw new Error(data.error || `HTTP ${resp.status}`);
  const s = data.settings || {};
  dom.searchProvider.value = s.SEARCH_PROVIDER && typeof s.SEARCH_PROVIDER.value === 'string'
    ? s.SEARCH_PROVIDER.value
    : '';
  dom.searchSearxngUrl.value = s.SEARXNG_URL && typeof s.SEARXNG_URL.value === 'string'
    ? s.SEARXNG_URL.value
    : '';
  dom.searchBraveKey.value = '';
  dom.searchTavilyKey.value = '';
  dom.searchBraveKey.placeholder = s.BRAVE_API_KEY && s.BRAVE_API_KEY.has_value
    ? 'gespeichert – leer lassen für unverändert'
    : 'sk-…';
  dom.searchTavilyKey.placeholder = s.TAVILY_API_KEY && s.TAVILY_API_KEY.has_value
    ? 'gespeichert – leer lassen für unverändert'
    : 'tvly-…';
  const search = data.search || {};
  dom.searchStatus.textContent = `Aktiv: ${search.provider || 'automatisch'} (${search.quality || 'unbekannt'})`;
  dom.settingsStatus.textContent = '';
}

async function saveSettings(event) {
  event.preventDefault();
  const payload = {
    SEARCH_PROVIDER: dom.searchProvider.value,
    SEARXNG_URL: dom.searchSearxngUrl.value.trim(),
  };
  const brave = dom.searchBraveKey.value.trim();
  const tavily = dom.searchTavilyKey.value.trim();
  if (brave) payload.BRAVE_API_KEY = brave;
  if (tavily) payload.TAVILY_API_KEY = tavily;

  dom.settingsStatus.textContent = 'Speichere …';
  try {
    const resp = await fetch('/api/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();
    if (!resp.ok || data.error) throw new Error(data.error || `HTTP ${resp.status}`);
    dom.searchBraveKey.value = '';
    dom.searchTavilyKey.value = '';
    await loadSettings();
    dom.settingsStatus.textContent = 'Gespeichert.';
  } catch (err) {
    dom.settingsStatus.textContent = `Fehler: ${err.message}`;
  }
}

function showPendingIndicator() {
  if (dom.pendingIndicator) {
    dom.pendingIndicator.classList.remove('d-none');
    dom.pendingIndicator.classList.add('d-flex');
  }
  if (dom.btnSend) dom.btnSend.disabled = true;
  dom.chatScrollContainer.scrollTop = dom.chatScrollContainer.scrollHeight;
}

function hidePendingIndicator() {
  if (dom.pendingIndicator) {
    dom.pendingIndicator.classList.add('d-none');
    dom.pendingIndicator.classList.remove('d-flex');
  }
  if (dom.btnSend) dom.btnSend.disabled = false;
}

function renderAuthState() {
  const signedIn = Boolean(authState.authenticated && authState.user);
  const isRegister = dom.authTabRegister.checked && !signedIn;

  dom.authSignedIn.classList.toggle('d-none', !signedIn);
  dom.authForm.classList.toggle('d-none', signedIn);
  dom.btnLogout.classList.toggle('d-none', !signedIn);
  dom.btnAuthSubmit.classList.toggle('d-none', signedIn);
  dom.authTitleText.textContent = signedIn ? 'Konto' : 'Anmelden';
  dom.authUsernameDisplay.textContent = signedIn ? authState.user.username : '';

  dom.authButtonLabel.textContent = signedIn ? authState.user.username : 'Anmelden';
  dom.btnAuth.title = signedIn ? `Angemeldet als ${authState.user.username}` : 'Anmelden';
  dom.btnAuth.classList.toggle('is-authenticated', signedIn);

  dom.btnAuthSubmit.textContent = isRegister ? 'Konto erstellen' : 'Anmelden';
  dom.authHint.textContent = authState.has_users
    ? 'Melde dich mit deinem bestehenden Konto an oder registriere ein neues.'
    : 'Noch kein Konto vorhanden – registriere das erste Konto.';
}

async function refreshAuthState() {
  try {
    const data = await getAuthState();
    authState = {
      authenticated: Boolean(data.authenticated),
      user: data.user || null,
      has_users: Boolean(data.has_users),
    };
  } catch {
    authState = { authenticated: false, user: null, has_users: false };
  }
  renderAuthState();
}

async function handleAuthSubmit(event) {
  event.preventDefault();
  const username = dom.authUsername.value.trim();
  const password = dom.authPassword.value;
  const isRegister = dom.authTabRegister.checked;

  dom.authStatus.className = 'small text-muted-token';
  dom.authStatus.textContent = isRegister ? 'Konto wird erstellt …' : 'Anmeldung läuft …';
  dom.btnAuthSubmit.disabled = true;

  try {
    const result = isRegister
      ? await registerRequest(username, password)
      : await loginRequest(username, password);

    authState = { authenticated: true, user: result.user || { username }, has_users: true };
    dom.authPassword.value = '';
    dom.authStatus.textContent = '';
    renderAuthState();

    // Data that may have been blocked before login.
    refreshWorkspaces();
    loadPresets();
  } catch (err) {
    dom.authStatus.className = 'small text-danger';
    dom.authStatus.textContent = err.message;
  } finally {
    dom.btnAuthSubmit.disabled = false;
  }
}

async function handleLogout() {
  try {
    await logoutRequest();
  } catch {
    // Ignore network errors on logout; UI state still resets locally.
  }
  authState = { authenticated: false, user: null, has_users: authState.has_users };
  renderAuthState();
  refreshWorkspaces();
}

function bindEvents() {
  dom.btnExportChat.addEventListener('click', exportActiveSessionAsMarkdown);

  dom.btnViewChat.addEventListener('click', () => switchView('chat'));
  dom.btnViewResults.addEventListener('click', () => switchView('results'));

  dom.btnNewSession.addEventListener('click', () => {
    createSession('Neue Sitzung');
    dom.leftSidebarWrapper.classList.remove('is-open');
    dom.chatInput.focus();
  });

  dom.btnToggleLeft.addEventListener('click', () => {
    dom.leftSidebarWrapper.classList.toggle('is-open');
  });

  dom.btnCollapseLeft.addEventListener('click', () => {
    setLeftSidebarOpen(!state.leftSidebarOpen);
  });

  dom.btnOpenFolder.addEventListener('click', handleOpenFolder);

  dom.hiddenFolderInput.addEventListener('change', async (e) => {
    try {
      const files = Array.from(e.target.files || []);
      if (files.length === 0) return;
      const folder = buildTreeFromFileList(files);
      setOpenedFolder(folder);
      await uploadFilesToActiveWorkspace(files);
    } catch {
      setFolderError('Der Ordnerinhalt konnte nicht gelesen werden.');
    } finally {
      e.target.value = '';
    }
  });

  dom.btnCollapseRight.addEventListener('click', () => {
    setRightSidebarOpen(!state.rightSidebarOpen);
  });

  dom.hiddenFileInput.addEventListener('change', (e) => {
    if (e.target.files?.length && selectedFileCategory) {
      addPendingAttachments(e.target.files, selectedFileCategory);
    }
    e.target.value = '';
  });

  dom.chatForm.addEventListener('submit', handleSendMessage);

  dom.chatInput.addEventListener('input', autoResizeTextarea);
  dom.chatInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      dom.chatForm.requestSubmit();
    }
  });

  dom.btnAddPerk.addEventListener('click', () => openPerkModal(null));
  dom.perkForm.addEventListener('submit', handleSavePerk);
  dom.btnDeletePerk.addEventListener('click', handleDeletePerk);
  dom.btnLoadModels.addEventListener('click', loadAvailableModels);
  dom.settingsForm.addEventListener('submit', saveSettings);
  dom.perkModalEl.addEventListener('show.bs.modal', () => {});
  document.getElementById('settingsModal').addEventListener('show.bs.modal', () => {
    loadSettings().catch((err) => {
      dom.settingsStatus.textContent = `Einstellungen konnten nicht geladen werden: ${err.message}`;
    });
  });

  dom.authForm.addEventListener('submit', handleAuthSubmit);
  dom.btnLogout.addEventListener('click', handleLogout);
  dom.authTabLogin.addEventListener('change', renderAuthState);
  dom.authTabRegister.addEventListener('change', renderAuthState);
  dom.authModalEl.addEventListener('show.bs.modal', () => {
    refreshAuthState();
  });
  window.addEventListener('bm:auth-required', () => {
    if (!authState.authenticated) {
      refreshAuthState().then(() => authModal.show());
    }
  });

  dom.perkModeLocal.addEventListener('change', updateUrlPresetsForMode);
  dom.perkModeExternal.addEventListener('change', updateUrlPresetsForMode);

  dom.perkUrlDropdown.addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-url]');
    if (!btn) return;
    dom.perkUrl.value = btn.dataset.url;
    if (btn.dataset.mode === 'external') {
      dom.perkModeExternal.checked = true;
    } else {
      dom.perkModeLocal.checked = true;
    }
  });

  dom.btnToggleApiKey.addEventListener('click', () => {
    const isPassword = dom.perkApiKey.type === 'password';
    dom.perkApiKey.type = isPassword ? 'text' : 'password';
    dom.btnToggleApiKey.innerHTML = `<i class="bi ${isPassword ? 'bi-eye-slash' : 'bi-eye'}"></i>`;
  });
}

async function init() {
  renderFileTypeDropdown(dom.fileTypeMenu, (category) => {
    selectedFileCategory = category;
    dom.hiddenFileInput.accept = category.accept;
    dom.hiddenFileInput.click();
  });

  subscribe(renderAll);
  bindEvents();

  resultsView = initResultsView();

  await loadPresets();
  await refreshAuthState();

  await refreshWorkspaces();
}

init();
