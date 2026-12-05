import { renderLLMString } from './markdown.js';
import { FILE_TYPES, getActivePerk, getActiveSession } from './state.js';

function escapeHtml(str = '') {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function formatFileSize(bytes) {
  if (!bytes && bytes !== 0) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/**
 * Modular registry for dynamic message blocks inside each <li>.
 * Easily extensible: register a new block type by adding a key here.
 */
export const MESSAGE_BLOCK_RENDERERS = {
  markdown(block) {
    return renderLLMString(block.content || '');
  },

  text(block) {
    const p = document.createElement('p');
    p.className = 'mb-0';
    p.style.whiteSpace = 'pre-wrap';
    p.textContent = block.content || '';
    return p;
  },

  code(block) {
    const wrapper = document.createElement('div');
    wrapper.className = 'msg-block-code';

    const header = document.createElement('div');
    header.className = 'msg-block-code-header d-flex align-items-center justify-content-between';

    const lang = document.createElement('span');
    lang.textContent = block.language || 'code';

    const copyBtn = document.createElement('button');
    copyBtn.type = 'button';
    copyBtn.className = 'btn btn-link btn-sm text-secondary text-decoration-none p-0';
    copyBtn.innerHTML = '<i class="bi bi-clipboard me-1"></i>Kopieren';
    copyBtn.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(block.content || '');
        copyBtn.innerHTML = '<i class="bi bi-check2 me-1"></i>Kopiert';
        setTimeout(() => {
          copyBtn.innerHTML = '<i class="bi bi-clipboard me-1"></i>Kopieren';
        }, 1400);
      } catch {
        // Clipboard API may be unavailable on non-HTTPS origins
      }
    });

    header.append(lang, copyBtn);

    const pre = document.createElement('pre');
    const code = document.createElement('code');
    code.textContent = block.content || '';
    pre.appendChild(code);

    wrapper.append(header, pre);
    return wrapper;
  },

  attachments(block) {
    const container = document.createElement('div');
    container.className = 'd-flex flex-wrap gap-1';

    for (const file of block.files || []) {
      const chip = document.createElement('span');
      chip.className = 'msg-attachment-chip';
      chip.innerHTML = `
        <i class="bi ${escapeHtml(file.icon || 'bi-paperclip')}"></i>
        <span>${escapeHtml(file.name)}</span>
        ${file.size ? `<span class="text-secondary">${escapeHtml(formatFileSize(file.size))}</span>` : ''}
      `;
      container.appendChild(chip);
    }
    return container;
  },

  status(block) {
    const variantMap = {
      success: 'text-bg-success',
      warning: 'text-bg-warning',
      danger: 'text-bg-danger',
      info: 'text-bg-info',
    };
    const badgeClass = variantMap[block.variant] || 'text-bg-secondary';

    const row = document.createElement('div');
    row.className = 'd-flex align-items-center gap-2 small';
    row.innerHTML = `
      <span class="badge ${badgeClass}">${escapeHtml(block.label || 'Status')}</span>
      ${block.detail ? `<span class="text-secondary">${escapeHtml(block.detail)}</span>` : ''}
    `;
    return row;
  },
};

export function renderFileTypeDropdown(menuEl, onSelectType) {
  menuEl.innerHTML = '';
  for (const type of FILE_TYPES) {
    const li = document.createElement('li');
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'dropdown-item d-flex align-items-center gap-2';
    btn.innerHTML = `<i class="bi ${escapeHtml(type.icon)}"></i><span>${escapeHtml(type.label)}</span>`;
    btn.addEventListener('click', () => onSelectType(type));
    li.appendChild(btn);
    menuEl.appendChild(li);
  }
}

export function renderSessions(listEl, state, { onSelect, onDelete }) {
  listEl.innerHTML = '';

  for (const session of state.sessions) {
    const li = document.createElement('li');
    li.className = 'w-100 min-w-0';
    const isActive = session.id === state.activeSessionId;

    const item = document.createElement('div');
    item.className = `session-item d-flex align-items-center justify-content-between gap-2 w-100 min-w-0 ${isActive ? 'active' : ''}`;
    item.setAttribute('role', 'button');
    item.title = session.title;

    const label = document.createElement('span');
    label.className = 'text-truncate small d-flex align-items-center gap-2 flex-grow-1 min-w-0';
    label.innerHTML = `<i class="bi bi-chat-left-text text-secondary flex-shrink-0"></i><span class="text-truncate">${escapeHtml(session.title)}</span>`;

    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'btn btn-link btn-sm p-0 text-secondary session-delete-btn flex-shrink-0';
    delBtn.title = 'Sitzung löschen';
    delBtn.innerHTML = '<i class="bi bi-trash"></i>';
    delBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      onDelete(session.id);
    });

    item.addEventListener('click', () => onSelect(session.id));
    item.append(label, delBtn);
    li.appendChild(item);
    listEl.appendChild(li);
  }
}

export function renderMessages(listEl, emptyEl, titleEl, scrollContainer) {
  const session = getActiveSession();
  const title = session ? session.title : 'Neue Sitzung';
  titleEl.textContent = title;
  titleEl.title = title;

  listEl.innerHTML = '';

  if (!session || session.messages.length === 0) {
    emptyEl.classList.remove('d-none');
    return;
  }

  emptyEl.classList.add('d-none');

  for (const msg of session.messages) {
    const li = document.createElement('li');
    li.className = `chat-message role-${msg.role}`;
    li.dataset.messageId = msg.id;

    const bubble = document.createElement('div');
    bubble.className = 'message-bubble d-flex flex-column gap-2';

    for (const block of msg.blocks || []) {
      const renderer = MESSAGE_BLOCK_RENDERERS[block.type];
      if (renderer) {
        bubble.appendChild(renderer(block));
      }
    }

    const meta = document.createElement('div');
    meta.className = 'message-meta';
    meta.textContent = `${msg.role === 'user' ? 'Du' : 'Assistent'} · ${msg.timestamp || ''}`;

    li.append(bubble, meta);
    listEl.appendChild(li);
  }

  scrollContainer.scrollTop = scrollContainer.scrollHeight;
}

export function renderPendingAttachments(containerEl, attachments, onRemove) {
  containerEl.innerHTML = '';

  for (const item of attachments) {
    const chip = document.createElement('span');
    chip.className = 'msg-attachment-chip';
    chip.innerHTML = `
      <i class="bi ${escapeHtml(item.icon)}"></i>
      <span class="text-truncate" style="max-width: 160px;">${escapeHtml(item.name)}</span>
    `;

    const removeBtn = document.createElement('button');
    removeBtn.type = 'button';
    removeBtn.className = 'btn-close btn-close-white ms-1';
    removeBtn.style.fontSize = '0.55rem';
    removeBtn.ariaLabel = 'Anhang entfernen';
    removeBtn.addEventListener('click', () => onRemove(item.id));

    chip.appendChild(removeBtn);
    containerEl.appendChild(chip);
  }
}

export function renderActivePresetInfo(containerEl, perk) {
  containerEl.innerHTML = '';

  const icon = document.createElement('i');
  icon.className = 'bi bi-stars';

  if (!perk) {
    containerEl.classList.add('is-empty');
    icon.classList.add('text-muted-token');
    const text = document.createElement('span');
    text.className = 'text-muted-token';
    text.textContent = 'Kein Preset aktiv – rechts unter „Presets“ auswählen.';
    containerEl.append(icon, text);
    return;
  }

  containerEl.classList.remove('is-empty');
  icon.classList.add('text-accent');

  const label = document.createElement('span');
  label.className = 'preset-info-label';
  label.textContent = 'Aktives Preset:';

  const name = document.createElement('strong');
  name.className = 'preset-info-name';
  name.textContent = perk.name;

  const isLocal = perk.mode === 'local';
  const modeBadge = document.createElement('span');
  modeBadge.className = `badge ${isLocal ? 'badge-accent' : 'badge-surface'} preset-info-mode`;
  modeBadge.innerHTML = `<i class="bi ${isLocal ? 'bi-pc-display' : 'bi-cloud'} me-1"></i>${
    isLocal ? 'Lokal' : 'Extern'
  }`;

  const url = document.createElement('span');
  url.className = 'preset-info-url text-muted-token text-truncate';
  url.textContent = perk.url || '';
  url.title = perk.url || '';

  containerEl.append(icon, label, name, modeBadge, url);
}

export function renderPerks(listEl, indicatorEl, state, { onSelect, onEdit }) {
  listEl.innerHTML = '';

  const activePerk = getActivePerk();
  indicatorEl.textContent = activePerk ? activePerk.name : 'Kein Preset';

  if (state.perks.length === 0) {
    listEl.innerHTML = `
      <div class="text-center text-secondary small py-4 px-2 border border-secondary-subtle rounded-3">
        <i class="bi bi-sliders fs-4 d-block mb-2"></i>
        Noch keine Perks/Presets gespeichert.<br />
        Klicke oben auf <strong>Neu</strong>, um eines anzulegen.
      </div>
    `;
    return;
  }

  for (const perk of state.perks) {
    const isActive = perk.id === state.activePerkId;
    const isLocal = perk.mode === 'local';

    const card = document.createElement('div');
    card.className = `perk-card ${isActive ? 'active' : ''}`;
    card.addEventListener('click', () => onSelect(perk.id));

    card.innerHTML = `
      <div class="d-flex align-items-start justify-content-between gap-2 mb-1">
        <div class="fw-semibold small text-truncate">${escapeHtml(perk.name)}</div>
        <button
          type="button"
          class="btn btn-sm btn-icon p-1 lh-1 flex-shrink-0 btn-edit-perk"
          title="Bearbeiten"
          aria-label="Perk bearbeiten"
        >
          <i class="bi bi-pencil"></i>
        </button>
      </div>
      <div class="d-flex align-items-center gap-2 mb-2">
        <span class="badge ${isLocal ? 'badge-accent' : 'badge-surface'}">
          <i class="bi ${isLocal ? 'bi-pc-display' : 'bi-cloud'} me-1"></i>${isLocal ? 'Lokal' : 'Extern'}
        </span>
        ${perk.apiKey || perk.hasApiKey ? '<span class="badge badge-surface">API Key</span>' : ''}
        ${perk.criticModel ? '<span class="badge badge-surface">4-Augen</span>' : ''}
      </div>
      <div class="small text-secondary text-truncate" title="${escapeHtml(perk.url)}">
        <i class="bi bi-link-45deg me-1"></i>${escapeHtml(perk.url)}
      </div>
      ${
        perk.model
          ? `<div class="small text-secondary text-truncate mt-1" title="${escapeHtml(perk.model)}">
               <i class="bi bi-cpu me-1"></i>${escapeHtml(perk.model)}
             </div>`
          : ''
      }
      ${
        perk.criticModel
          ? `<div class="small text-secondary text-truncate mt-1" title="Critic: ${escapeHtml(perk.criticModel)}${perk.criticUrl ? ' @ ' + escapeHtml(perk.criticUrl) : ''}">
               <i class="bi bi-shield-check me-1"></i>Critic: ${escapeHtml(perk.criticModel)}${
                 perk.criticUrl
                   ? ` <span class="text-muted-token">(${escapeHtml(perk.criticUrl)})</span>`
                   : ''
               }
             </div>`
          : ''
      }
      ${
        perk.workdir
          ? `<div class="small text-secondary text-truncate mt-1" title="${escapeHtml(perk.workdir)}">
               <i class="bi bi-folder2 me-1"></i>${escapeHtml(perk.workdir)}
             </div>`
          : ''
      }
    `;

    card.querySelector('.btn-edit-perk').addEventListener('click', (e) => {
      e.stopPropagation();
      onEdit(perk);
    });

    listEl.appendChild(card);
  }
}

function buildFolderTreeList(nodes) {
  const ul = document.createElement('ul');
  ul.className = 'folder-tree';

  for (const node of nodes) {
    const li = document.createElement('li');

    if (node.kind === 'directory') {
      const details = document.createElement('details');
      details.open = false;

      const summary = document.createElement('summary');
      summary.className = 'folder-node folder-dir-summary';
      summary.innerHTML = `
        <i class="bi bi-folder-fill text-accent flex-shrink-0"></i>
        <span class="text-truncate" title="${escapeHtml(node.name)}">${escapeHtml(node.name)}</span>
      `;
      details.appendChild(summary);

      if (node.children && node.children.length > 0) {
        details.appendChild(buildFolderTreeList(node.children));
      } else {
        const empty = document.createElement('div');
        empty.className = 'small text-muted-token ps-4 py-1';
        empty.textContent = '(leer)';
        details.appendChild(empty);
      }

      li.appendChild(details);
    } else {
      const row = document.createElement('div');
      row.className = 'folder-node';
      row.innerHTML = `
        <i class="bi bi-file-earmark text-muted-token flex-shrink-0"></i>
        <span class="text-truncate" title="${escapeHtml(node.name)}">${escapeHtml(node.name)}</span>
      `;
      li.appendChild(row);
    }

    ul.appendChild(li);
  }

  return ul;
}

export function renderWorkspaceList(containerEl, state, { onSelect, onDelete }) {
  containerEl.innerHTML = '';
  if (!state.workspaces || state.workspaces.length === 0) {
    containerEl.innerHTML = `
      <div class="text-muted-token small px-1 py-2">
        Noch keine Workspaces. Mit <strong>Öffnen</strong> einen Projektordner hinzufügen.
      </div>
    `;
    return;
  }

  for (const ws of state.workspaces) {
    const isActive = ws.id === state.activeWorkspaceId;
    const isLinked = ws.kind === 'linked';
    const card = document.createElement('div');
    card.className = `workspace-card ${isActive ? 'active' : ''}`;
    card.title = ws.local_path || ws.name;
    card.innerHTML = `
      <div class="d-flex align-items-start justify-content-between gap-2">
        <div class="d-flex align-items-center gap-2 min-w-0">
          <i class="bi ${isLinked ? 'bi-folder2-open' : 'bi-hdd-stack'} text-accent flex-shrink-0"></i>
          <span class="fw-semibold small text-truncate">${escapeHtml(ws.name || ws.id)}</span>
        </div>
        <button type="button" class="btn btn-link btn-sm p-0 text-muted-token flex-shrink-0 btn-delete-workspace" title="Workspace entfernen">
          <i class="bi bi-x-lg"></i>
        </button>
      </div>
      <div class="d-flex align-items-center gap-2 mt-1 small text-secondary">
        <span class="badge ${isLinked ? 'badge-accent' : 'badge-surface'}">${isLinked ? 'Verknüpft' : 'Upload'}</span>
        <span>${Number(ws.file_count) || 0} Dateien</span>
      </div>
    `;
    card.addEventListener('click', () => onSelect(ws.id));
    card.querySelector('.btn-delete-workspace').addEventListener('click', (e) => {
      e.stopPropagation();
      onDelete(ws);
    });
    containerEl.appendChild(card);
  }
}

export function renderFolderView(containerEl, state, { onClear, onDeleteFile }) {
  containerEl.innerHTML = '';

  if (state.folderError) {
    const alert = document.createElement('div');
    alert.className = 'alert alert-danger py-2 px-2 mb-0 small d-flex align-items-start gap-2';
    alert.innerHTML = `
      <i class="bi bi-exclamation-triangle-fill flex-shrink-0 mt-1"></i>
      <span>${escapeHtml(state.folderError)}</span>
    `;
    containerEl.appendChild(alert);
    return;
  }

  // Show synced workspace files from backend if available
  if (state.workspaceFiles && state.workspaceFiles.length > 0) {
    const active = state.activeWorkspace;
    const wsHeader = document.createElement('div');
    wsHeader.className = 'folder-header-pill d-flex align-items-center justify-content-between gap-2 mb-1';
    wsHeader.innerHTML = `
      <div class="d-flex align-items-center gap-2 min-w-0">
        <i class="bi ${active && active.kind === 'linked' ? 'bi-folder2-open' : 'bi-hdd-stack'} text-accent flex-shrink-0"></i>
        <span class="fw-medium text-truncate">${escapeHtml(active ? active.name : 'Workspace')} (${state.workspaceFiles.length})</span>
      </div>
    `;
    containerEl.appendChild(wsHeader);

    const ul = document.createElement('ul');
    ul.className = 'folder-tree mb-2';
    for (const fileEntry of state.workspaceFiles) {
      const fileName = typeof fileEntry === 'string' ? fileEntry : (fileEntry.rel_path || fileEntry.name);
      const isDir = typeof fileEntry === 'object' && fileEntry.kind === 'directory';
      const li = document.createElement('li');
      const row = document.createElement('div');
      row.className = 'folder-node justify-content-between';
      row.innerHTML = `
        <span class="d-flex align-items-center gap-2 min-w-0">
          <i class="bi ${isDir ? 'bi-folder-fill text-accent' : 'bi-file-earmark text-muted-token'} flex-shrink-0"></i>
          <span class="text-truncate" title="${escapeHtml(fileName)}">${escapeHtml(fileName)}</span>
        </span>
      `;
      if (!isDir && onDeleteFile && (typeof fileEntry !== 'object' || fileEntry.deletable !== false)) {
        const delBtn = document.createElement('button');
        delBtn.type = 'button';
        delBtn.className = 'btn btn-link btn-sm p-0 text-muted-token flex-shrink-0';
        delBtn.title = 'Datei aus Workspace entfernen';
        delBtn.innerHTML = '<i class="bi bi-x"></i>';
        delBtn.addEventListener('click', () => onDeleteFile(fileName));
        row.appendChild(delBtn);
      }
      li.appendChild(row);
      ul.appendChild(li);
    }
    containerEl.appendChild(ul);
    // The workspace list above already reflects the linked/uploaded entries.
    return;
  }

  const folder = state.openedFolder;
  if (!folder) {
    if (!state.activeWorkspace) {
      containerEl.innerHTML = `
        <div class="text-muted-token small px-1">
          Kein Arbeitsordner ausgewählt.
        </div>
      `;
    } else {
      const empty = document.createElement('div');
      empty.className = 'text-muted-token small px-2 pt-2';
      empty.textContent = 'Keine unterstützten Dateien oder Projekte in diesem Workspace.';
      containerEl.appendChild(empty);
    }
    return;
  }

  const header = document.createElement('div');
  header.className = 'folder-header-pill d-flex align-items-center justify-content-between gap-2';
  header.innerHTML = `
    <div class="d-flex align-items-center gap-2 min-w-0">
      <i class="bi bi-folder2-open text-accent flex-shrink-0"></i>
      <span class="fw-medium text-truncate" title="${escapeHtml(folder.name)}">${escapeHtml(folder.name)}</span>
    </div>
    <button type="button" class="btn btn-link btn-sm p-0 text-muted-token" title="Ordner schließen" aria-label="Ordner schließen">
      <i class="bi bi-x-lg"></i>
    </button>
  `;
  header.querySelector('button').addEventListener('click', onClear);
  containerEl.appendChild(header);

  if (!folder.tree || folder.tree.length === 0) {
    const empty = document.createElement('div');
    empty.className = 'text-muted-token small px-2 pt-2';
    empty.textContent = 'Dieser Ordner ist leer.';
    containerEl.appendChild(empty);
    return;
  }

  containerEl.appendChild(buildFolderTreeList(folder.tree));
}
