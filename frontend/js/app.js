import { deletePerk, getAllPerks, savePerk } from './db.js';
import {
  renderFileTypeDropdown,
  renderMessages,
  renderPendingAttachments,
  renderPerks,
  renderSessions,
} from './renderers.js';
import {
  addMessageToActiveSession,
  addPendingAttachments,
  clearPendingAttachments,
  createSession,
  deleteSession,
  getActivePerk,
  removePendingAttachment,
  selectPerk,
  selectSession,
  setPerks,
  setRightSidebarOpen,
  state,
  subscribe,
} from './state.js';

// DOM references
const dom = {
  leftSidebar: document.getElementById('left-sidebar'),
  rightSidebar: document.getElementById('right-sidebar'),
  sessionList: document.getElementById('session-list'),
  btnNewSession: document.getElementById('btn-new-session'),
  btnToggleLeft: document.getElementById('btn-toggle-left'),
  btnToggleRight: document.getElementById('btn-toggle-right'),
  btnCloseRight: document.getElementById('btn-close-right'),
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
      dom.leftSidebar.classList.remove('is-open');
    },
    onDelete: (id) => deleteSession(id),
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

  dom.rightSidebar.classList.toggle('is-collapsed', !state.rightSidebarOpen);
  dom.btnToggleRight.setAttribute('aria-expanded', String(state.rightSidebarOpen));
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

function buildSimulatedReply(userText, attachments) {
  const activePerk = getActivePerk();
  const blocks = [];

  blocks.push({
    type: 'status',
    variant: 'info',
    label: activePerk ? activePerk.name : 'Demo-Modus',
    detail: activePerk
      ? `${activePerk.mode === 'local' ? 'Lokal' : 'Extern'} · ${activePerk.url}`
      : 'Kein Preset ausgewählt',
  });

  blocks.push({
    type: 'text',
    content: `Eingabe empfangen: „${userText || '(nur Anhänge)'}“`,
  });

  if (attachments.length > 0) {
    blocks.push({
      type: 'attachments',
      files: attachments,
    });
  }

  return {
    id: crypto.randomUUID(),
    role: 'assistant',
    timestamp: formatNow(),
    blocks,
  };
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

  // Lightweight demo reply to show dynamic <li> blocks
  setTimeout(() => {
    addMessageToActiveSession(buildSimulatedReply(text, attachments));
  }, 220);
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

function bindEvents() {
  dom.btnNewSession.addEventListener('click', () => {
    createSession('Neue Sitzung');
    dom.leftSidebar.classList.remove('is-open');
    dom.chatInput.focus();
  });

  dom.btnToggleLeft.addEventListener('click', () => {
    dom.leftSidebar.classList.toggle('is-open');
  });

  dom.btnToggleRight.addEventListener('click', () => {
    setRightSidebarOpen(!state.rightSidebarOpen);
  });

  dom.btnCloseRight.addEventListener('click', () => {
    setRightSidebarOpen(false);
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
