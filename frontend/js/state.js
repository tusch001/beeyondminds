/**
 * Extensible file type definitions for the attachment dropdown.
 * Add new entries here to support additional file categories.
 */
export const FILE_TYPES = [
  {
    id: 'image',
    label: 'Bild',
    icon: 'bi-image',
    accept: 'image/*',
  },
  {
    id: 'document',
    label: 'Dokument',
    icon: 'bi-file-earmark-text',
    accept: '.pdf,.doc,.docx,.txt,.md,.csv,.xlsx',
  },
  {
    id: 'code',
    label: 'Code / Text',
    icon: 'bi-code-slash',
    accept: '.js,.ts,.py,.html,.css,.json,.yaml,.yml,.xml,.sql',
  },
];

const listeners = new Set();

export const state = {
  sessions: [
    {
      id: 'session-welcome',
      title: 'Willkommen & Demo',
      createdAt: Date.now(),
      messages: [
        {
          id: 'msg-welcome-1',
          role: 'assistant',
          timestamp: new Date().toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }),
          blocks: [
            {
              type: 'status',
              variant: 'success',
              label: 'Bereit',
              detail: 'Harness-UI geladen',
            },
            {
              type: 'markdown',
              content: [
                '### Willkommen im Agent Workspace',
                'Jede LLM-Antwort wird automatisch aus einem **Markdown-String** sauber formatiert:',
                '- **Fett**, *Kursiv*, ~~Durchgestrichen~~ und `Inline-Code`',
                '- Strukturierte **Listen**, Zitate & Tabellen',
                '- **Code-Blöcke** mit Sprach-Label und Kopier-Button',
                '',
                '> Tipp: Öffne links einen Arbeitsordner oder wähle rechts ein Perk/Preset aus.',
                '',
                '```json',
                '{',
                '  "status": "verified",',
                '  "formatter": "markdown-dom",',
                '  "storage": "IndexedDB"',
                '}',
                '```',
              ].join('\n'),
            },
          ],
        },
      ],
    },
  ],
  activeSessionId: 'session-welcome',
  perks: [],
  activePerkId: null,
  pendingAttachments: [],
  leftSidebarOpen: true,
  rightSidebarOpen: true,
  openedFolder: null,
  folderError: null,
  workspaceFiles: [],
  workspaces: [],
  activeWorkspaceId: null,
  activeWorkspace: null,
};

const SESSION_STORAGE_KEY = 'beeyondminds_sessions_v1';

// Restore chat history (local only; no secrets are stored here).
try {
  const raw = localStorage.getItem(SESSION_STORAGE_KEY);
  if (raw) {
    const saved = JSON.parse(raw);
    if (Array.isArray(saved?.sessions) && saved.sessions.length > 0) {
      state.sessions = saved.sessions;
      state.activeSessionId = saved.sessions.some((s) => s.id === saved.activeSessionId)
        ? saved.activeSessionId
        : saved.sessions[0].id;
    }
  }
} catch {
  // Ignore corrupt local storage and keep the default welcome session.
}

function persistSessions() {
  try {
    localStorage.setItem(
      SESSION_STORAGE_KEY,
      JSON.stringify({ sessions: state.sessions, activeSessionId: state.activeSessionId })
    );
  } catch {
    // Storage may be full or disabled; chats still work in memory.
  }
}

export function subscribe(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function notify() {
  persistSessions();
  for (const listener of listeners) {
    listener(state);
  }
}

export function getActiveSession() {
  return state.sessions.find((s) => s.id === state.activeSessionId) || null;
}

export function getActivePerk() {
  return state.perks.find((p) => p.id === state.activePerkId) || null;
}

export function getActiveWorkspace() {
  return state.workspaces.find((w) => w.id === state.activeWorkspaceId) || null;
}

export function setWorkspaces(workspaces) {
  const list = Array.isArray(workspaces) ? workspaces : [];
  state.workspaces = list;
  if (state.activeWorkspaceId && !list.some((w) => w.id === state.activeWorkspaceId)) {
    state.activeWorkspaceId = null;
    state.activeWorkspace = null;
  }
  notify();
}

export function selectWorkspace(workspaceId) {
  state.activeWorkspaceId = workspaceId || null;
  const session = getActiveSession();
  if (session) {
    session.workspaceId = state.activeWorkspaceId;
  }
  state.openedFolder = null;
  state.workspaceFiles = [];
  state.activeWorkspace = state.workspaces.find((w) => w.id === state.activeWorkspaceId) || null;
  notify();
}

export function setActiveWorkspace(workspace) {
  state.activeWorkspace = workspace || null;
  if (workspace) state.activeWorkspaceId = workspace.id;
  notify();
}

export function setSessionWorkspace(sessionId, workspaceId) {
  const session = state.sessions.find((s) => s.id === sessionId);
  if (!session) return;
  session.workspaceId = workspaceId || null;
  notify();
}

export function createSession(title = 'Neue Sitzung', workspaceId = state.activeWorkspaceId) {
  // Re-use an existing empty "Neue Sitzung" instead of stacking duplicates.
  if (title === 'Neue Sitzung') {
    const empty = state.sessions.find(
      (s) => s.title === 'Neue Sitzung' && Array.isArray(s.messages) && s.messages.length === 0
    );
    if (empty) {
      empty.workspaceId = workspaceId || empty.workspaceId || null;
      state.activeSessionId = empty.id;
      state.activeWorkspaceId = empty.workspaceId || null;
      notify();
      return empty;
    }
  }

  const session = {
    id: crypto.randomUUID(),
    title,
    workspaceId: workspaceId || null,
    createdAt: Date.now(),
    messages: [],
  };
  state.sessions.unshift(session);
  state.activeSessionId = session.id;
  state.activeWorkspaceId = session.workspaceId;
  notify();
  return session;
}

export function selectSession(sessionId) {
  const session = state.sessions.find((s) => s.id === sessionId);
  if (session) {
    state.activeSessionId = sessionId;
    state.activeWorkspaceId = session.workspaceId || null;
    state.openedFolder = null;
    state.activeWorkspace = null;
    state.workspaceFiles = [];
    notify();
  }
}

export function deleteSession(sessionId) {
  state.sessions = state.sessions.filter((s) => s.id !== sessionId);
  if (state.activeSessionId === sessionId) {
    if (state.sessions.length === 0) {
      createSession('Neue Sitzung');
      return;
    }
    const next = state.sessions[0];
    state.activeSessionId = next.id;
    state.activeWorkspaceId = next.workspaceId || null;
    state.activeWorkspace = null;
    state.workspaceFiles = [];
  }
  notify();
}

export function addMessageToActiveSession(message) {
  const session = getActiveSession();
  if (!session) return;

  session.messages.push(message);

  // Auto-title session from first user message
  if (message.role === 'user' && session.title === 'Neue Sitzung') {
    const textBlock = message.blocks.find((b) => b.type === 'text' || b.type === 'markdown');
    if (textBlock && textBlock.content.trim()) {
      session.title = textBlock.content.trim().replace(/\s+/g, ' ');
    }
  }

  notify();
}

/**
 * Convenience helper: takes a raw string from an LLM and appends it
 * as a formatted assistant message to the active chat session.
 * @param {string} llmString
 * @param {{ status?: object, attachments?: Array<object>, timestamp?: string }} [options]
 */
export function addLLMMessageToActiveSession(llmString, options = {}) {
  const blocks = [];
  if (options.status) {
    blocks.push({ type: 'status', ...options.status });
  }
  blocks.push({ type: 'markdown', content: String(llmString || '') });
  if (options.attachments && options.attachments.length > 0) {
    blocks.push({ type: 'attachments', files: options.attachments });
  }

  addMessageToActiveSession({
    id: crypto.randomUUID(),
    role: 'assistant',
    timestamp:
      options.timestamp ||
      new Date().toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }),
    blocks,
  });
}

export function setPerks(perks) {
  state.perks = perks;
  if (state.activePerkId && !perks.some((p) => p.id === state.activePerkId)) {
    state.activePerkId = perks[0]?.id || null;
  } else if (!state.activePerkId && perks.length > 0) {
    state.activePerkId = perks[0].id;
  }
  notify();
}

export function selectPerk(perkId) {
  state.activePerkId = perkId;
  notify();
}

export function addPendingAttachments(files, category) {
  const mapped = Array.from(files).map((file) => ({
    id: crypto.randomUUID(),
    name: file.name,
    size: file.size,
    categoryId: category.id,
    icon: category.icon,
    rawFile: file,
  }));
  state.pendingAttachments.push(...mapped);
  notify();
}

export function removePendingAttachment(attachmentId) {
  state.pendingAttachments = state.pendingAttachments.filter((a) => a.id !== attachmentId);
  notify();
}

export function clearPendingAttachments() {
  state.pendingAttachments = [];
  notify();
}

export function setLeftSidebarOpen(isOpen) {
  state.leftSidebarOpen = isOpen;
  notify();
}

export function setRightSidebarOpen(isOpen) {
  state.rightSidebarOpen = isOpen;
  notify();
}

export function setOpenedFolder(folder) {
  state.openedFolder = folder;
  state.folderError = null;
  notify();
}

export function setFolderError(message) {
  state.folderError = message;
  notify();
}

export function clearOpenedFolder() {
  state.openedFolder = null;
  state.folderError = null;
  notify();
}

export function setWorkspaceFiles(files) {
  state.workspaceFiles = Array.isArray(files) ? files : [];
  notify();
}
