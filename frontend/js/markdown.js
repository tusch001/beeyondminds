function escapeHtml(str = '') {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/**
 * Formats inline Markdown (code, bold, italic, strikethrough, safe links)
 * on an already HTML-escaped string.
 */
function formatInline(text) {
  const codeTokens = [];
  let out = escapeHtml(text);

  // Extract inline code first so formatting inside `...` is not touched
  out = out.replace(/`([^`]+)`/g, (_, code) => {
    // Sources like `web#https://...` become clickable anchor tags instead of code
    const sourceUrl = code.trim().match(/^(?:web#)?(https?:\/\/[^\s]+)$/i);
    if (sourceUrl && !/["'<>]/.test(sourceUrl[1])) {
      return `<a class="md-link md-source-link" href="${sourceUrl[1]}" target="_blank" rel="noopener noreferrer" title="${sourceUrl[1]}">${code}<i class="bi bi-box-arrow-up-right md-source-icon"></i></a>`;
    }

    const idx = codeTokens.length;
    codeTokens.push(`<code class="md-inline-code">${code}</code>`);
    return `\u0000CODE${idx}\u0000`;
  });

  // Safe links [label](https://...), including balanced parentheses inside URLs
  out = out.replace(
    /\[([^\]]+)\]\((https?:\/\/[^\s()]*(?:\([^\s()]*\)[^\s()]*)*)\)/g,
    '<a class="md-link" href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
  );

  // Bold, italic, strikethrough
  out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  out = out.replace(/__([^_]+)__/g, '<strong>$1</strong>');
  out = out.replace(/~~([^~]+)~~/g, '<del>$1</del>');
  out = out.replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>');

  // Restore inline code tokens
  out = out.replace(/\u0000CODE(\d+)\u0000/g, (_, idx) => codeTokens[Number(idx)]);

  return out;
}

function createCodeBlockElement(language, codeText) {
  const wrapper = document.createElement('div');
  wrapper.className = 'msg-block-code my-2';

  const header = document.createElement('div');
  header.className = 'msg-block-code-header d-flex align-items-center justify-content-between';

  const lang = document.createElement('span');
  lang.textContent = language || 'code';

  const copyBtn = document.createElement('button');
  copyBtn.type = 'button';
  copyBtn.className = 'btn btn-link btn-sm text-secondary text-decoration-none p-0';
  copyBtn.innerHTML = '<i class="bi bi-clipboard me-1"></i>Kopieren';
  copyBtn.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(codeText);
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
  code.textContent = codeText;
  pre.appendChild(code);

  wrapper.append(header, pre);
  return wrapper;
}

function isTableSeparator(line) {
  return /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
}

function splitTableRow(line) {
  return line
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map((cell) => cell.trim());
}

/**
 * Renders a plain/Markdown text segment (without fenced code blocks) into DOM nodes.
 */
function renderTextSegment(segment, container) {
  const lines = segment.replace(/\r\n/g, '\n').split('\n');
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    // Skip empty lines
    if (!line.trim()) {
      i += 1;
      continue;
    }

    // Horizontal rule
    if (/^\s*(?:---|\*\*\*|___)\s*$/.test(line)) {
      const hr = document.createElement('hr');
      hr.className = 'md-hr';
      container.appendChild(hr);
      i += 1;
      continue;
    }

    // Headings (# .. ####)
    const headingMatch = line.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const tag = `h${Math.min(level + 2, 6)}`;
      const heading = document.createElement(tag);
      heading.className = `md-heading md-h${level}`;
      heading.innerHTML = formatInline(headingMatch[2].trim());
      container.appendChild(heading);
      i += 1;
      continue;
    }

    // Markdown Table
    if (line.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      const headers = splitTableRow(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim() && lines[i].includes('|')) {
        rows.push(splitTableRow(lines[i]));
        i += 1;
      }

      const tableWrap = document.createElement('div');
      tableWrap.className = 'md-table-wrap my-2';
      const table = document.createElement('table');
      table.className = 'md-table';

      const thead = document.createElement('thead');
      const headTr = document.createElement('tr');
      for (const h of headers) {
        const th = document.createElement('th');
        th.innerHTML = formatInline(h);
        headTr.appendChild(th);
      }
      thead.appendChild(headTr);

      const tbody = document.createElement('tbody');
      for (const r of rows) {
        const tr = document.createElement('tr');
        for (let c = 0; c < headers.length; c += 1) {
          const td = document.createElement('td');
          td.innerHTML = formatInline(r[c] || '');
          tr.appendChild(td);
        }
        tbody.appendChild(tr);
      }

      table.append(thead, tbody);
      tableWrap.appendChild(table);
      container.appendChild(tableWrap);
      continue;
    }

    // Blockquote (> ...)
    if (/^\s*>\s?/.test(line)) {
      const quoteLines = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
        quoteLines.push(lines[i].replace(/^\s*>\s?/, ''));
        i += 1;
      }
      const bq = document.createElement('blockquote');
      bq.className = 'md-blockquote';
      bq.innerHTML = quoteLines.map((l) => formatInline(l)).join('<br />');
      container.appendChild(bq);
      continue;
    }

    // Unordered list (- or *)
    if (/^\s*[-*]\s+/.test(line)) {
      const ul = document.createElement('ul');
      ul.className = 'md-list';
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        const li = document.createElement('li');
        li.innerHTML = formatInline(lines[i].replace(/^\s*[-*]\s+/, ''));
        ul.appendChild(li);
        i += 1;
      }
      container.appendChild(ul);
      continue;
    }

    // Ordered list (1. 2. ...)
    if (/^\s*\d+\.\s+/.test(line)) {
      const ol = document.createElement('ol');
      ol.className = 'md-list';
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        const li = document.createElement('li');
        li.innerHTML = formatInline(lines[i].replace(/^\s*\d+\.\s+/, ''));
        ol.appendChild(li);
        i += 1;
      }
      container.appendChild(ol);
      continue;
    }

    // Paragraph (collect consecutive plain lines)
    const paraLines = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(#{1,4})\s+/.test(lines[i]) &&
      !/^\s*[-*]\s+/.test(lines[i]) &&
      !/^\s*\d+\.\s+/.test(lines[i]) &&
      !/^\s*>\s?/.test(lines[i]) &&
      !/^\s*(?:---|\*\*\*|___)\s*$/.test(lines[i])
    ) {
      paraLines.push(lines[i]);
      i += 1;
    }

    const p = document.createElement('p');
    p.className = 'md-paragraph';
    p.innerHTML = paraLines.map((l) => formatInline(l)).join('<br />');
    container.appendChild(p);
  }
}

/**
 * Takes a raw LLM string (Markdown/plain text) and returns a formatted DOM element
 * ready to be rendered inside a chat <li> message.
 * @param {string} rawText
 * @returns {HTMLElement}
 */
export function renderLLMString(rawText = '') {
  const root = document.createElement('div');
  root.className = 'md-content d-flex flex-column gap-2';

  const source = String(rawText || '').replace(/\r\n/g, '\n');
  const fenceRegex = /```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g;

  let lastIndex = 0;
  let match;

  while ((match = fenceRegex.exec(source)) !== null) {
    if (match.index > lastIndex) {
      renderTextSegment(source.slice(lastIndex, match.index), root);
    }
    const language = match[1].trim() || 'code';
    const codeContent = match[2].replace(/\n$/, '');
    root.appendChild(createCodeBlockElement(language, codeContent));
    lastIndex = fenceRegex.lastIndex;
  }

  if (lastIndex < source.length) {
    renderTextSegment(source.slice(lastIndex), root);
  }

  return root;
}
