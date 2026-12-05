import { deletePerk, getAllPerks, savePerk } from './db.js';
import {
  renderFileTypeDropdown,
  renderFolderView,
  renderMessages,
  renderPendingAttachments,
  renderPerks,
  renderSessions,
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
  setFolderError,
  setLeftSidebarOpen,
  setOpenedFolder,
  setPerks,
  setRightSidebarOpen,
  state,
  subscribe,
} from './state.js';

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
  btnOpenFolder: document.getElementById('btn-open-folder'),
  hiddenFolderInput: document.getElementById('hidden-folder-input'),
  folderContent: document.getElementById('folder-content'),
  currentSessionTitle: document.getElementById('current-session-title'),
  chatScrollContainer: document.getElementById('chat-scroll-container'),
  chatEmptyState: document.getElementById('chat-empty-state'),
  chatList: document.getElementById('chat-list'),
  fileTypeMenu: document.getElementById('file-type-menu'),
  hiddenFileInput: document.getElementById('hidden-file-input'),
  pendingAttachments: document.getElementById('pending-attachments'),
  chatForm: document.getElementById('chat-form'),
  chatInput: document.getElementById('chat-input'),
  perkList: document.getElementById('perk-list'),
  activePerkIndicator: document.getElementById('active-perk-indicator'),
  btnAddPerk: document.getElementById('btn-add-perk'),
  perkModalEl: document.getElementById('perkModal'),
  perkModalLabel: document.getElementById('perkModalLabel'),
  perkForm: document.getElementById('perk-form'),
  perkId: document.getElementById('perk-id'),
  perkName: document.getElementById('perk-name'),
  perkWorkdir: document.getElementById('perk-workdir'),
  btnPickPerkWorkdir: document.getElementById('btn-pick-perk-workdir'),
  hiddenPerkWorkdirInput: document.getElementById('hidden-perk-workdir-input'),
  perkUrl: document.getElementById('perk-url'),
  perkApiKey: document.getElementById('perk-apikey'),
  btnToggleApiKey: document.getElementById('btn-toggle-apikey'),
  perkModeLocal: document.getElementById('perk-mode-local'),
  perkModeExternal: document.getElementById('perk-mode-external'),
  btnDeletePerk: document.getElementById('btn-delete-perk'),
};

const perkModal = new bootstrap.Modal(dom.perkModalEl);
let selectedFileCategory = null;

function formatNow() {
  return new Date().toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
}

function autoResizeTextarea() {
  dom.chatInput.style.height = 'auto';
  dom.chatInput.style.height = `${Math.min(dom.chatInput.scrollHeight, 180)}px`;
}

function renderAll() {
  renderSessions(dom.sessionList, state, {
    onSelect: (id) => {
      selectSession(id);
      dom.leftSidebarWrapper.classList.remove('is-open');
    },
    onDelete: (id) => deleteSession(id),
  });

  renderFolderView(dom.folderContent, state, {
    onClear: () => clearOpenedFolder(),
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

function openPerkModal(perk = null) {
  dom.perkForm.reset();
  dom.perkApiKey.type = 'password';
  dom.btnToggleApiKey.innerHTML = '<i class="bi bi-eye"></i>';

  if (perk) {
    dom.perkModalLabel.textContent = 'Perk / Preset bearbeiten';
    dom.perkId.value = perk.id;
    dom.perkName.value = perk.name || '';
    dom.perkWorkdir.value = perk.workdir || '';
    dom.perkUrl.value = perk.url || '';
    dom.perkApiKey.value = perk.apiKey || '';
    dom.perkModeLocal.checked = perk.mode !== 'external';
    dom.perkModeExternal.checked = perk.mode === 'external';
    dom.btnDeletePerk.classList.remove('d-none');
  } else {
    dom.perkModalLabel.textContent = 'Neues Perk / Preset erstellen';
    dom.perkId.value = '';
    dom.perkModeLocal.checked = true;
    dom.btnDeletePerk.classList.add('d-none');
  }

  perkModal.show();
}

async function sendHarnessReply(userText, attachments) {
  const activePerk = getActivePerk();
  const workdir = (activePerk && activePerk.workdir)
    || (state.openedFolder && state.openedFolder.name)
    || '';

  const payload = {
    message: userText || '(nur Anhänge)',
    workdir,
    endpoint: activePerk && activePerk.url ? activePerk.url : '',
    api_key: activePerk && activePerk.apiKey ? activePerk.apiKey : '',
  };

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

async function handleSavePerk(event) {
  event.preventDefault();
  const mode = dom.perkModeExternal.checked ? 'external' : 'local';

  const saved = await savePerk({
    id: dom.perkId.value || undefined,
    name: dom.perkName.value,
    workdir: dom.perkWorkdir.value,
    url: dom.perkUrl.value,
    apiKey: dom.perkApiKey.value,
    mode,
  });

  const allPerks = await getAllPerks();
  setPerks(allPerks);
  selectPerk(saved.id);
  perkModal.hide();
}

async function handleDeletePerk() {
  const id = dom.perkId.value;
  if (!id) return;

  await deletePerk(id);
  const allPerks = await getAllPerks();
  setPerks(allPerks);
  perkModal.hide();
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

async function handleOpenFolder() {
  if (typeof window.showDirectoryPicker === 'function') {
    try {
      const dirHandle = await window.showDirectoryPicker({ mode: 'read' });
      const tree = await readDirectoryHandle(dirHandle);
      setOpenedFolder({ name: dirHandle.name, tree });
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

function bindEvents() {
  dom.btnExportChat.addEventListener('click', exportActiveSessionAsMarkdown);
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

  dom.hiddenFolderInput.addEventListener('change', (e) => {
    try {
      const files = e.target.files;
      if (!files || files.length === 0) return;
      const folder = buildTreeFromFileList(files);
      setOpenedFolder(folder);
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

  dom.btnPickPerkWorkdir.addEventListener('click', async () => {
    if (typeof window.showDirectoryPicker === 'function') {
      try {
        const dirHandle = await window.showDirectoryPicker({ mode: 'read' });
        dom.perkWorkdir.value = dirHandle.name;
      } catch (err) {
        if (err && err.name === 'AbortError') return;
      }
    } else {
      dom.hiddenPerkWorkdirInput.click();
    }
  });

  dom.hiddenPerkWorkdirInput.addEventListener('change', (e) => {
    const files = e.target.files;
    if (files && files.length > 0) {
      const rootName = (files[0].webkitRelativePath || '').split('/')[0];
      if (rootName) dom.perkWorkdir.value = rootName;
    }
    e.target.value = '';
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

  try {
    const perks = await getAllPerks();
    setPerks(perks);
  } catch (err) {
    console.error('IndexedDB konnte nicht geladen werden:', err);
    renderAll();
  }
}

init();
