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
              type: 'text',
              content:
                'Willkommen! Jede Nachricht im Verlauf ist ein flexibles <li>-Element und kann Text, Code-Blöcke, Anhänge oder Status-Hinweise kombinieren.',
            },
            {
              type: 'code',
              language: 'json',
              content: '{\n  "status": "verified",\n  "mode": "modular-ui",\n  "storage": "IndexedDB"\n}',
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
};

export function subscribe(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function notify() {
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

export function createSession(title = 'Neue Sitzung') {
  const session = {
    id: crypto.randomUUID(),
    title,
    createdAt: Date.now(),
    messages: [],
  };
  state.sessions.unshift(session);
  state.activeSessionId = session.id;
  notify();
  return session;
}

export function selectSession(sessionId) {
  if (state.sessions.some((s) => s.id === sessionId)) {
    state.activeSessionId = sessionId;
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
    state.activeSessionId = state.sessions[0].id;
  }
  notify();
}

export function addMessageToActiveSession(message) {
  const session = getActiveSession();
  if (!session) return;

  session.messages.push(message);

  // Auto-title session from first user message
  if (message.role === 'user' && session.title === 'Neue Sitzung') {
    const textBlock = message.blocks.find((b) => b.type === 'text');
    if (textBlock && textBlock.content.trim()) {
      const clean = textBlock.content.trim();
      session.title = clean.length > 34 ? `${clean.slice(0, 34)}…` : clean;
    }
  }

  notify();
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
