// Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

/*
 * markdown.js defines the `markdown-editor` custom element: a plain textarea with Markdown syntax coloring.
 * It requires markdown.css and has no other dependencies. Usage:
 *
 *   <markdown-editor><textarea name="body">Some *Markdown*.</textarea></markdown-editor>
 *
 * For read-only text, call `highlightMarkdown(element, text)` with a regular block element such as a div.
 * Pass `{alignTables: true}` to align the displayed table source.
 * Call `editor.reformat()` to apply formatting to the editor's value.
 * Both calls accept a `maxWidth` option, the column limit for alignment padding; it defaults to 128.
 *
 * The textarea is ordinary page content: it holds the text, takes all input, and submits with its form.
 * The element adds a coloring layer, drawn over the textarea, that repeats the text as styled spans.
 * The text is never transformed and no syntax is hidden; the editor shows exactly the characters that are submitted.
 * Add the `auto-resize` attribute to grow with the text instead of scrolling at a fixed height.
 *
 * Headings, table header rows and bold runs use the browser's bold weight where that preserves the line geometry,
 * and a text stroke elsewhere.
 * Emphasis uses the italic style on the same condition, and is otherwise only colored.
 * Each of them is measured, and the result is kept until the text of its line, the width or the loaded fonts change.
 * The script cannot detect other style changes that move glyphs, such as a class that sets a different font.
 * After the page makes such a change, call `verifyMarkdownFaces()` to measure every editor and read-only view again.
 * Otherwise the coloring of an editor line can drift from its text until that line is edited.
 *
 * Add the `attachments` attribute to accept pasted images; its value is the form field name for the image files.
 * A pasted image is inserted as a reference, e.g. `![Image 1](attachment:image-1.png)`, and shown in a strip below the text.
 * The text is the source of truth: an image is attached for as long as the text refers to it.
 * Deleting the reference detaches the image, and undoing the deletion attaches it again.
 * On submission the referenced images are added to the form data as files named as in their references.
 * The form must therefore use `method="post"` and `enctype="multipart/form-data"`.
 * The thumbnails use `blob:` URLs; a Content Security Policy must allow them with `img-src blob:`.
 *
 * This file is compatible with a strict Content Security Policy, including Trusted Types.
 * It creates no style elements, sets no style attributes, parses no HTML strings, and evaluates no code.
 *
 * Coloring is computed per line, with context for fenced code blocks and top-level pipe tables.
 * A table starts with a header and matching divider. Its body continues through rows with unescaped pipes.
 * Emphasis and links that span a line break are not colored.
 *
 * Scripts that assign `textarea.value` directly must call `refresh()`, because that assignment fires no event.
 * Assigning the element's own `value` property refreshes automatically.
 */

'use strict';

// Style bits for a character. A character can carry several, e.g. a marker inside strong text.
const mdMarker = 1, mdEm = 2, mdStrong = 4, mdStrike = 8, mdCode = 16, mdLink = 32, mdUrl = 64, mdTag = 128, mdList = 256,
  mdComment = 512, mdTableMarker = 1024;

// CSS class names, indexed by style bit position.
const mdClasses = ['md-marker', 'md-em', 'md-strong', 'md-strike', 'md-code', 'md-link', 'md-url', 'md-tag', 'md-list',
  'md-comment', 'md-table-marker'];

// Block patterns. The sticky patterns are applied at an offset by `mdMatchAt`.
const mdFenceOpenRe = /^[ \t]*(`{3,}|~{3,})(.*)$/;
const mdFenceCloseRe = /^[ \t]*(`{3,}|~{3,})[ \t]*$/;
const mdQuoteRe = / {0,3}>[ \t]?/y;
const mdHeadingRe = / {0,3}#{1,6}(?=[ \t]|$)/y;
const mdHeadingCloseRe = /[ \t]+#+[ \t]*$/;
const mdRuleRe = / {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$/y;
const mdListRe = /[ \t]*(?:[-*+]|\d{1,9}[.)])(?=[ \t]|$)/y;
const mdTaskRe = /[ \t]+\[[ xX]\](?=[ \t]|$)/y;
const mdTableDividerCellRe = /^:?-+:?$/;

// Inline patterns.
const mdCommentRe = /<!--.*?-->/y;
const mdAutolinkRe = /<(?:https?:\/\/|mailto:)[^\s<>]*>/y;
const mdTagRe = /<\/?[A-Za-z][\w.:-]*(?:\s[^<>]*)?\/?>/y;
const mdUrlRe = /https?:\/\/[^\s<>`]+/y;
const mdUrlTrailRe = /[.,;:!?'"*_~]+$/;
const mdEscapableRe = /[!-\/:-@\[-`{-~]/; // ASCII punctuation.
const mdPunctRe = /[\p{P}\p{S}]/u;
const mdSpaceRe = /\s/;
const mdWordRe = /\w/;

// A reference to an attachment, as inserted by a paste.
const mdAttachmentRe = /\]\(attachment:([\w.-]+)\)/g;
const mdAttachmentNumRe = /^image-(\d+)\./;

// File name extensions for the common image types; other types use their subtype.
/** @type {Record<string,string>} */
const mdImageExts = {'image/gif': 'gif', 'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp'};


/**
 * Replace the contents of a block element with selectable, syntax-colored Markdown source.
 * Line endings are normalized to LF.
 * @param {HTMLElement} element
 * @param {string} text
 * @param {{alignTables?:boolean, maxWidth?:number}} [options] - `maxWidth` is passed to `reformatMarkdown`.
 */
function highlightMarkdown(element, text, {alignTables = false, maxWidth = mdDefaultMaxWidth} = {}) {
  element.classList.add('md-highlight');
  if (alignTables) text = reformatMarkdown(text, element, {maxWidth}).text;
  const content = document.createDocumentFragment();
  // Keep line breaks in the text itself so blank lines survive selection and copying.
  for (const line of mdLines(text)) {
    if (content.hasChildNodes()) content.append('\n');
    content.append(mdLineElement(line, 'span'));
  }
  element.replaceChildren(content);
  // Observing again delivers a fresh notification, which verifies the new content.
  mdFaceObserver.unobserve(element);
  mdFaceObserver.observe(element);
}


/** Verifies font faces in read-only views when they are first laid out and whenever their size changes.
 * The callback runs after layout and before paint, so the stroke fallback is never shown first. */
const mdFaceObserver = new ResizeObserver(entries => {
  for (const {target} of entries) mdTryFaces(target);
});


/**
 * Verify font faces again in every editor and read-only view of the document.
 *
 * Edits, width changes and font loads are handled automatically.
 * Call this after any other change that can move glyphs, such as a class or stylesheet change that sets a different font;
 * the script has no means of detecting those.
 * The new styles are measured immediately, so the call can directly follow the change.
 */
function verifyMarkdownFaces() {
  for (const el of document.querySelectorAll('.md-highlight')) mdTryFaces(el);
}

// A newly loaded font can change glyph widths without resizing any element.
document.fonts.addEventListener('loadingdone', verifyMarkdownFaces);
document.fonts.addEventListener('loadingerror', verifyMarkdownFaces);


/** The default line width limit for formatting, in space columns. */
const mdDefaultMaxWidth = 128;


/**
 * Reformat Markdown source and map offsets from the original text into the result.
 * Currently aligns pipe tables. If provided, `element` supplies the font for measuring text in space columns.
 *
 * Alignment padding never extends a line past `maxWidth` columns, because a wrapped line looks worse than a misaligned one.
 * A line that exceeds the limit without padding gets none; other lines are padded from the left until the limit is reached.
 * @param {string} text
 * @param {HTMLElement} [element]
 * @param {{maxWidth?:number}} [options]
 */
function reformatMarkdown(text, element, {maxWidth = mdDefaultMaxWidth} = {}) {
  const edits = [...mdTableFormatEdits(text, mdColumnMeasure(element), maxWidth)];
  const parts = [];
  let end = 0;
  for (const edit of edits) {
    parts.push(text.slice(end, edit.start), edit.text);
    end = edit.end;
  }
  parts.push(text.slice(end));

  return {
    text: parts.join(''),
    /** @param {number} offset @param {boolean} [afterInsertion] */
    mapOffset(offset, afterInsertion = false) {
      let delta = 0;
      for (const edit of edits) {
        if (offset < edit.start || (offset === edit.start && (edit.end > edit.start || !afterInsertion))) break;
        if (offset < edit.end) return edit.start + delta + Math.min(offset - edit.start, edit.text.length);
        delta += edit.text.length - (edit.end - edit.start);
      }
      return offset + delta;
    },
  };
}


class MarkdownEditor extends HTMLElement {

  /** The coloring layer. It is kept when detached so that it can be restored without rendering again.
   * @type {HTMLDivElement|null} */
  #layer = null;

  /** One key per rendered line; equal keys imply equal rendering.
   * @type {string[]} */
  #keys = [];

  /** Pasted images by attachment name, each with a `blob:` URL for its thumbnail.
   * Entries outlive their references so that undo can restore them. The URLs are never revoked, for the same reason.
   * @type {Map<string, {file:File, url:string}>} */
  #attachments = new Map();

  /** The attachment strip. It is in the document only while the text refers to an attachment.
   * @type {HTMLDivElement|null} */
  #strip = null;

  /** The names shown by the strip, joined by newlines. */
  #stripKey = '';

  #observer = new MutationObserver(records => this.#onMutations(records));

  #faceFrame = 0;

  /** Whether the next verification covers every line; otherwise it covers only the lines rendered since the last one. */
  #faceAll = true;

  /** @type {number|undefined} */
  #faceWidth;

  #faceObserver = new ResizeObserver(([entry]) => {
    const width = entry?.contentRect.width;
    if (width === this.#faceWidth) return;
    this.#faceWidth = width;
    this.#faceAll = true; // A new width can wrap every line differently.
    this.#scheduleFaces();
  });

  #scheduleFaces = () => {
    if (this.#faceFrame || !this.isConnected) return;
    this.#faceFrame = requestAnimationFrame(() => {
      this.#faceFrame = 0;
      const all = this.#faceAll;
      this.#faceAll = false;
      if (this.#layer) mdTryFaces(this.#layer, all);
    });
  };

  #onInput = () => this.refresh();

  /** @param {Event} event */
  #onScroll = (event) => {
    if (event.target === this.textarea) this.#transferTextareaScroll();
  };

  /** @param {Event} event */
  #onReset = (event) => {
    // A form reset changes the text after this event is dispatched and without an input event.
    if (event.target === this.textarea?.form) setTimeout(() => this.refresh());
  };


  /** @param {ClipboardEvent} event */
  #onPaste = (event) => {
    const data = event.clipboardData;
    if (!this.getAttribute('attachments') || !data || event.target !== this.textarea) return;
    // A copy from a document can offer both text and a rendering of it; the text is the better paste.
    if (data.types.includes('text/plain')) return;
    const images = [...data.files].filter(file => file.type.startsWith('image/'));
    if (!images.length) return;
    event.preventDefault();
    this.attach(images);
  };

  /** @param {FormDataEvent} event */
  #onFormData = (event) => {
    const name = this.getAttribute('attachments');
    if (!name || event.target !== this.textarea?.form) return;
    for (const file of this.attachments) event.formData.append(name, file);
  };


  connectedCallback() {
    this.addEventListener('input', this.#onInput);
    this.addEventListener('paste', this.#onPaste);
    this.addEventListener('scroll', this.#onScroll, true); // Scroll events do not bubble; capture those of the textarea.
    document.addEventListener('reset', this.#onReset);
    document.addEventListener('formdata', this.#onFormData); // The event bubbles, and the textarea's form can change.
    // Observe children so that the editor survives DOM replacement, such as an htmx morph or late parsing of the textarea.
    this.#observer.observe(this, {childList: true, subtree: true, characterData: true});
    this.#faceObserver.observe(this);
    this.#faceAll = true; // Fonts can load while the editor is detached.
    this.refresh();
  }


  disconnectedCallback() {
    this.removeEventListener('input', this.#onInput);
    this.removeEventListener('paste', this.#onPaste);
    this.removeEventListener('scroll', this.#onScroll, true);
    document.removeEventListener('reset', this.#onReset);
    document.removeEventListener('formdata', this.#onFormData);
    this.#observer.disconnect();
    this.#faceObserver.disconnect();
    cancelAnimationFrame(this.#faceFrame);
    this.#faceFrame = 0;
  }


  /** The child textarea that holds the text, or null if it is missing.
   * @returns {HTMLTextAreaElement|null} */
  get textarea() {
    const el = this.querySelector(':scope > textarea');
    return el instanceof HTMLTextAreaElement ? el : null;
  }


  /** The Markdown text, exactly as it will be submitted. */
  get value() { return this.textarea?.value ?? ''; }

  set value(text) {
    const textarea = this.textarea;
    if (!textarea) return;
    textarea.value = text;
    this.refresh();
  }


  /** Apply automatic Markdown formatting as an edit, preserving the selection.
   * @param {{maxWidth?:number}} [options] - See `reformatMarkdown`.
   */
  reformat({maxWidth = mdDefaultMaxWidth} = {}) {
    const textarea = this.textarea;
    if (!textarea) return;
    const {text, mapOffset} = reformatMarkdown(textarea.value, textarea, {maxWidth});
    if (text === textarea.value) return;
    const {selectionStart, selectionEnd, selectionDirection} = textarea;
    textarea.select();
    mdInsertText(textarea, text);
    const start = mapOffset(selectionStart, selectionStart < selectionEnd);
    textarea.setSelectionRange(start, mapOffset(selectionEnd), selectionDirection);
  }


  /** The attached files that the text refers to, in order of first reference. Each is named as in its reference.
   * @returns {File[]} */
  get attachments() {
    return this.#attachmentNames().map(name => mdNonNull(this.#attachments.get(name)).file);
  }


  /**
   * Attach `files` and insert a reference to each at the selection, as a paste does.
   * @param {File[]} files
   */
  attach(files) {
    const textarea = this.textarea;
    if (!textarea) return;
    // Number from the highest number in use, including references that have no attachment, so that names never collide.
    const names = [...this.#attachments.keys(), ...Array.from(textarea.value.matchAll(mdAttachmentRe), m => mdNonNull(m[1]))];
    let num = Math.max(0, ...names.map(name => Number(mdAttachmentNumRe.exec(name)?.[1] ?? 0)));
    const refs = files.map(file => {
      num++;
      const ext = mdImageExts[file.type] ?? (file.type.split('/')[1] ?? '').replace(/\W.*/, '');
      const name = `image-${num}.${ext || 'bin'}`;
      const named = new File([file], name, {type: file.type});
      this.#attachments.set(name, {file: named, url: URL.createObjectURL(named)});
      return `![Image ${num}](attachment:${name})`;
    });
    mdInsertText(textarea, refs.join(' '));
  }


  /** Bring the coloring layer up to date with the textarea. Lines that have not changed keep their elements. */
  refresh() {
    const textarea = this.textarea;
    if (!textarea) return;
    let layer = this.#layer;
    if (!layer) {
      layer = this.#layer = document.createElement('div');
      layer.className = 'md-highlight';
      layer.setAttribute('aria-hidden', 'true');
    }
    if (layer.parentNode !== this) this.append(layer);
    this.#refreshStrip();
    if (layer.childNodes.length !== this.#keys.length) { // The layer was altered externally; render it from scratch.
      layer.replaceChildren();
      this.#keys = [];
    }

    const lines = [...mdLines(textarea.value)];
    const keys = lines.map(({text, fence, table}) => `${fence}\n${table}\n${text}`);

    // Replace only the lines between the common prefix and the common suffix of the old and new keys.
    const oldKeys = this.#keys;
    let start = 0;
    while (start < oldKeys.length && start < keys.length && oldKeys[start] === keys[start]) start++;
    let oldEnd = oldKeys.length;
    let end = keys.length;
    while (oldEnd > start && end > start && oldKeys[oldEnd - 1] === keys[end - 1]) { oldEnd--; end--; }
    const following = layer.childNodes[oldEnd] ?? null;
    for (let i = start; i < oldEnd; i++) mdNonNull(layer.childNodes[start]).remove();
    for (let i = start; i < end; i++) layer.insertBefore(mdLineElement(mdNonNull(lines[i])), following);
    this.#keys = keys;
    this.#scheduleFaces();
    this.#transferTextareaScroll(); // The textarea now has its new height.
  }


  /** Move any scroll offset of the textarea to the host, so that the textarea stays aligned with the coloring layer.
   *
   * The textarea is as tall as the text and should never scroll, but its hidden overflow can still be scrolled.
   * Safari does so when it reveals the caret after a paste, before the input event lets `refresh` grow the textarea.
   * This happened intermittently in Safari, and not in Chromium.
   * The textarea was at the top of the host when it scrolled, so the same offset on the host shows what Safari meant to reveal.
   */
  #transferTextareaScroll() {
    const textarea = this.textarea;
    if (!textarea || (!textarea.scrollTop && !textarea.scrollLeft)) return;
    this.scrollTop += textarea.scrollTop;
    this.scrollLeft += textarea.scrollLeft;
    textarea.scrollTop = 0;
    textarea.scrollLeft = 0;
  }


  /** The names of the attachments that the text refers to, in order of first reference.
   * @returns {string[]} */
  #attachmentNames() {
    const names = Array.from(this.value.matchAll(mdAttachmentRe), m => mdNonNull(m[1]));
    return [...new Set(names)].filter(name => this.#attachments.has(name));
  }


  /** Bring the attachment strip up to date with the references in the text. */
  #refreshStrip() {
    const names = this.#attachmentNames();
    let strip = this.#strip;
    if (!names.length) {
      strip?.remove();
      return;
    }
    if (!strip) {
      strip = this.#strip = document.createElement('div');
      strip.className = 'md-attachments';
      this.#stripKey = '';
    }
    const key = names.join('\n');
    if (key !== this.#stripKey || strip.childNodes.length !== names.length) {
      strip.replaceChildren(...names.map(name => {
        const {file, url} = mdNonNull(this.#attachments.get(name));
        const el = document.createElement('span');
        el.className = 'md-attachment';
        const img = document.createElement('img');
        img.src = url;
        img.alt = '';
        el.append(img, `${name} (${mdFormatSize(file.size)})`);
        return el;
      }));
      this.#stripKey = key;
    }
    if (strip.parentNode !== this) this.append(strip);
  }


  /** @param {MutationRecord[]} records */
  #onMutations(records) {
    const layer = this.#layer;
    // Changes within the layer are our own rendering, unless they left it with the wrong number of lines.
    if (!layer || layer.childNodes.length !== this.#keys.length || records.some(record => !layer.contains(record.target))) {
      this.refresh();
    }
  }
}


/** Lines whose font faces have been verified. An edit leaves them alone, because it replaces only the lines that changed. */
const mdFacesVerified = new WeakSet();

/** Selects the lines that are bold as a whole. Other lines change face only in their `.md-strong` and `.md-em` runs. */
const mdBoldLineSelector = '.md-heading, .md-table-head';


/** Try the bold and italic faces in batches.
 * Keep them only where character boxes and line dimensions match the regular layout.
 *
 * A heading or table header row is tried as one unit, including any bold and emphasis runs within it.
 * On other lines each bold or emphasis run is tried; a run that is both is tried with the bold italic face.
 * The `data-md-face` attribute marks the elements that keep their face.
 * Each line is laid out independently, so a verified line stays valid until the width or the fonts change.
 * Pass `all` as false after an edit to verify only the lines that have not been verified yet;
 * this avoids measuring the whole document on every keystroke.
 * @param {Element} layer - An editor layer or a read-only view; its element children are the lines.
 * @param {boolean} [all]
 */
function mdTryFaces(layer, all = true) {
  const lines = [];
  for (const line of layer.children) {
    if (!all && mdFacesVerified.has(line)) continue;
    const spans = line.matches(mdBoldLineSelector) ? [line] : line.querySelectorAll('.md-strong, .md-em');
    if (spans.length) lines.push({line, spans});
    else mdFacesVerified.add(line);
    for (const span of spans) span.removeAttribute('data-md-face');
  }
  if (!lines.length || !layer.getClientRects().length) return;
  for (const {line} of lines) mdFacesVerified.add(line);

  const range = document.createRange();
  const regular = lines.map(({line}) => mdLineGeometry(line, range));
  for (const {spans} of lines) for (const span of spans) span.setAttribute('data-md-face', '');
  const changed = lines.flatMap(({line, spans}, idx) => {
    const geometry = regular[idx];
    return mdLineGeometry(line, range) === geometry ? [] : [{line, spans, geometry}];
  });
  for (const {spans} of changed) for (const span of spans) span.removeAttribute('data-md-face');

  // A fallback glyph can reject the entire line on the first pass. Try its separate spans independently.
  for (const {line, spans, geometry} of changed) {
    if (spans.length < 2) continue;
    for (const span of spans) {
      span.setAttribute('data-md-face', '');
      if (mdLineGeometry(line, range) !== geometry) span.removeAttribute('data-md-face');
    }
  }
}


/** Record character boxes relative to their line so changes elsewhere cannot displace the comparison.
 * @param {Element} line
 * @param {Range} range
 */
function mdLineGeometry(line, range) {
  const {x, y, width, height} = line.getBoundingClientRect();
  const geometry = [width, height];
  for (const child of line.childNodes) {
    const node = child instanceof Text ? child : child.firstChild;
    if (!(node instanceof Text)) continue;
    let offset = 0;
    for (const char of node.data) {
      range.setStart(node, offset);
      offset += char.length;
      range.setEnd(node, offset);
      const rects = range.getClientRects();
      geometry.push(rects.length);
      for (const rect of rects) geometry.push(rect.x - x, rect.y - y, rect.width, rect.height);
    }
  }
  return geometry.join(',');
}


/** @typedef {{text:string, offset:number, fence:string, table:''|'head'|'divider'|'row', pipes:number[]}} MdLine */


/** Yield each line with its fence and table context.
 * @param {string} text
 * @returns {Generator<MdLine>}
 */
function* mdLines(text) {
  const lines = text.split(/(\r\n?|\n)/);
  let offset = 0;
  let fence = '';
  /** @type {MdLine['table']} */
  let table = '';
  for (let i = 0; i < lines.length; i += 2) {
    const line = mdNonNull(lines[i]);
    const nextFence = mdFenceAfter(line, fence);
    const pipes = fence || nextFence ? [] : mdTablePipes(line);
    if (!pipes.length) table = '';
    else if (table === 'head') table = 'divider';
    else if (table) table = 'row';
    else {
      const next = lines[i + 2] ?? '';
      const nextPipes = mdTablePipes(next);
      if (nextPipes.length) {
        const divider = mdTableCells(next, nextPipes);
        if (divider.length && divider.every(cell => mdTableDividerCellRe.test(cell.text))
          && divider.length === mdTableCells(line, pipes).length) table = 'head';
      }
    }
    yield {text: line, offset, fence, table, pipes};
    offset += line.length + (lines[i + 1]?.length ?? 0);
    fence = nextFence;
  }
}


/** Return the offsets of unescaped pipes in a potential top-level table row.
 * @param {string} line
 */
function mdTablePipes(line) {
  if (!line.includes('|') || /^(?: {4}| {0,3}\t)/.test(line) || mdMatchAt(mdQuoteRe, line, 0) >= 0
    || mdMatchAt(mdHeadingRe, line, 0) >= 0 || mdMatchAt(mdListRe, line, 0) >= 0) return [];
  const pipes = [];
  for (const match of line.matchAll(/\\[\\|]|\|/g)) {
    if (match[0] === '|') pipes.push(match.index);
  }
  return pipes;
}


/** Return the text and offsets of each trimmed cell inside optional outer pipes.
 * @param {string} line
 * @param {number[]} pipes - At least one unescaped pipe.
 */
function mdTableCells(line, pipes) {
  const boundaries = [0, ...pipes.map(pipe => pipe + 1), line.length + 1];
  const cells = [];
  for (let i = 1; i < boundaries.length; i++) {
    const from = mdNonNull(boundaries[i - 1]);
    const segment = line.slice(from, mdNonNull(boundaries[i]) - 1);
    const trimmed = segment.replace(/^[ \t]+/, '');
    const text = trimmed.replace(/[ \t]+$/, '');
    if (!text && (i === 1 || i === boundaries.length - 1)) continue;
    const start = from + segment.length - trimmed.length;
    cells.push({text, start, end: start + text.length});
  }
  return cells;
}


/** @typedef {{start:number, end:number, text:string}} MdFormatEdit */


/**
 * Locate table formatting edits in source order, leaving other blocks and line endings intact.
 * @param {string} text
 * @param {(text:string) => number} measure
 * @param {number} maxWidth
 * @returns {Generator<MdFormatEdit>}
 */
function* mdTableFormatEdits(text, measure, maxWidth) {
  /** @type {MdLine[]} */
  let table = [];
  for (const line of mdLines(text)) {
    if (line.table) table.push(line);
    else if (table.length) {
      yield* mdFormatTable(table, measure, maxWidth);
      table = [];
    }
  }
  if (table.length) yield* mdFormatTable(table, measure, maxWidth);
}


/**
 * Align one table. Preserve the contents of every cell except the divider's hyphen runs.
 * Each row is padded only within the slack between its unpadded width and `maxWidth`, column by column from the left.
 * Rows that exceed `maxWidth` unpadded do not contribute to the column widths, since the other rows cannot align with them.
 * @param {MdLine[]} table
 * @param {(text:string) => number} measure
 * @param {number} maxWidth
 * @returns {Generator<MdFormatEdit>}
 */
function* mdFormatTable(table, measure, maxWidth) {
  const rows = table.map(line => mdTableCells(line.text, line.pipes).map(cell => ({...cell, width: measure(cell.text)})));
  const divider = mdNonNull(rows[1]);
  const alignments = divider.map(({text}) => ({left: text.startsWith(':'), right: text.endsWith(':')}));
  const widths = alignments.map(({left, right}) => 3 + Number(left) + Number(right));
  for (let row = 0; row < rows.length; row++) {
    const cells = mdNonNull(rows[row]);
    if (row === 1 || mdUnpaddedRowWidth(cells.map(({width}) => width)) > maxWidth) continue;
    cells.forEach(({width}, col) => { widths[col] = Math.max(widths[col] ?? 0, width); });
  }

  for (let row = 0; row < rows.length; row++) {
    const cells = mdNonNull(rows[row]);
    if (!cells.length) continue;
    const line = mdNonNull(table[row]);
    // The divider's hyphen runs are its padding beyond the minimum of three.
    const minWidths = cells.map((cell, col) => {
      const {left, right} = alignments[col] ?? {left: false, right: false};
      return row === 1 ? 3 + Number(left) + Number(right) : cell.width;
    });
    let slack = maxWidth - mdUnpaddedRowWidth(minWidths);
    const edit = (/** @type {number} */ start, /** @type {number} */ end, /** @type {string} */ text) =>
      ({start: line.offset + start, end: line.offset + end, text});
    let end = 0;
    let rightPad = '';
    for (let col = 0; col < cells.length; col++) {
      const cell = mdNonNull(cells[col]);
      const minWidth = mdNonNull(minWidths[col]);
      const {left, right} = alignments[col] ?? {left: false, right: false};
      const fill = Math.max(0, Math.min(mdNonNull(widths[col]) - minWidth, slack));
      slack -= fill;
      const width = minWidth + fill;
      const padding = row === 1 ? 0 : fill;
      const leftPad = right ? (left ? Math.floor(padding / 2) : padding) : 0;
      const gap = (col ? `${rightPad} | ` : '| ') + ' '.repeat(leftPad);
      if (line.text.slice(end, cell.start) !== gap) yield edit(end, cell.start, gap);
      if (row === 1) {
        const dividerText = (left ? ':' : '') + '-'.repeat(width - Number(left) - Number(right)) + (right ? ':' : '');
        if (cell.text !== dividerText) yield edit(cell.start, cell.end, dividerText);
      }
      end = cell.end;
      rightPad = ' '.repeat(padding - leftPad);
    }
    const tail = `${rightPad} |`;
    if (line.text.slice(end) !== tail) yield edit(end, line.text.length, tail);
  }
}


/** Return the width of a table row written as `| a | b |`, given the widths of its cells.
 * @param {number[]} cellWidths
 */
function mdUnpaddedRowWidth(cellWidths) {
  return 3 * cellWidths.length + 1 + cellWidths.reduce((sum, width) => sum + width, 0);
}


/** Get a width function in whole spaces using the element's monospace font when available.
 * @param {HTMLElement} [element]
 * @returns {(text:string) => number}
 */
function mdColumnMeasure(element) {
  const context = element?.ownerDocument.createElement('canvas').getContext('2d');
  if (element && context) {
    const {fontFamily, fontSize, fontStyle, fontWeight} = getComputedStyle(element);
    context.font = `${fontStyle} ${fontWeight} ${fontSize} ${fontFamily}`;
    const space = context.measureText(' ').width;
    if (space) return text => Math.round(context.measureText(text).width / space);
  }
  return text => [...text].length;
}


/**
 * Return the open fence following `line`, given the open fence preceding it.
 * A fence is represented by its opening run of backticks or tildes; the empty string means no fence is open.
 * @param {string} line
 * @param {string} fence
 * @returns {string}
 */
function mdFenceAfter(line, fence) {
  if (fence) return mdIsFenceClose(line, fence) ? '' : fence;
  const m = mdFenceOpenRe.exec(line);
  if (!m) return '';
  const run = mdNonNull(m[1]);
  return (run[0] === '`' && mdNonNull(m[2]).includes('`')) ? '' : run; // The info string of a backtick fence cannot contain one.
}


/**
 * @param {string} line
 * @param {string} fence
 * @returns {boolean}
 */
function mdIsFenceClose(line, fence) {
  const m = mdFenceCloseRe.exec(line);
  if (!m) return false;
  const run = mdNonNull(m[1]);
  return run[0] === fence[0] && run.length >= fence.length;
}


/**
 * Build the element for one line of text.
 * @param {MdLine} source
 * @param {'div'|'span'} [tag]
 */
function mdLineElement({text: line, fence, table, pipes}, tag = 'div') {
  const el = document.createElement(tag);
  const styles = new Uint16Array(line.length);
  let className = '';
  if (fence) { // Within a code block.
    className = 'md-code';
    if (mdIsFenceClose(line, fence)) styles.fill(mdMarker);
  } else if (mdFenceAfter(line, fence)) { // The opening fence.
    className = 'md-code';
    const indent = line.length - line.trimStart().length;
    let runEnd = indent;
    while (line[runEnd] === line[indent]) runEnd++;
    styles.fill(mdMarker, indent, runEnd);
  } else if (table === 'divider') {
    className = 'md-table-divider';
    styles.fill(mdTableMarker);
  } else if (table) {
    className = table === 'head' ? 'md-table-head' : 'md-table-row';
    let start = 0;
    for (const pipe of pipes) {
      mdStyleInline(line.slice(start, pipe), 0, styles.subarray(start, pipe));
      styles[pipe] = mdTableMarker;
      start = pipe + 1;
    }
    mdStyleInline(line.slice(start), 0, styles.subarray(start));
  } else {
    className = mdStyleBlock(line, styles);
  }
  if (className) el.className = className;

  if (!line && tag === 'div') el.append(document.createElement('br')); // An empty block has no height.
  for (let i = 0; i < line.length;) {
    const style = mdNonNull(styles[i]);
    let j = i + 1;
    while (j < line.length && styles[j] === style) j++;
    const text = line.slice(i, j);
    if (style) {
      const span = document.createElement('span');
      span.className = mdClasses.filter((_, bit) => style & (1 << bit)).join(' ');
      span.textContent = text;
      el.append(span);
    } else {
      el.append(text);
    }
    i = j;
  }
  return el;
}


/**
 * Set the styles for a line outside of a code block. Return the class name for the line.
 * @param {string} line
 * @param {Uint16Array} styles
 * @returns {string}
 */
function mdStyleBlock(line, styles) {
  let className = '';
  let pos = 0;
  for (let end; (end = mdMatchAt(mdQuoteRe, line, pos)) >= 0; pos = end) { // Block quote markers nest.
    styles.fill(mdMarker, pos, end);
    className = 'md-quote';
  }
  let end = mdMatchAt(mdRuleRe, line, pos); // Test for a rule before a list item: `* * *` is a rule.
  if (end >= 0) {
    styles.fill(mdMarker, pos, end);
    return className;
  }
  end = mdMatchAt(mdHeadingRe, line, pos);
  if (end >= 0) {
    styles.fill(mdMarker, pos, end);
    mdStyleInline(line, end, styles);
    const close = mdHeadingCloseRe.exec(line);
    if (close && close.index >= end) styles.fill(mdMarker, close.index);
    return (className + ' md-heading').trimStart();
  }
  end = mdMatchAt(mdListRe, line, pos);
  if (end >= 0) {
    styles.fill(mdList, pos, end);
    pos = end;
    end = mdMatchAt(mdTaskRe, line, pos);
    if (end >= 0) {
      styles.fill(mdList, pos, end);
      pos = end;
    }
  }
  mdStyleInline(line, pos, styles);
  return className;
}


/**
 * Set the styles for inline constructs in `text` from `start` to the end.
 * @param {string} text
 * @param {number} start
 * @param {Uint16Array} styles
 */
function mdStyleInline(text, start, styles) {
  /** @param {number} bits @param {number} from @param {number} to */
  function add(bits, from, to) {
    for (let k = from; k < to; k++) styles[k] = mdNonNull(styles[k]) | bits;
  }
  const length = text.length;
  /** @type {MdDelimiter[]} */
  const delimiters = [];
  /** @type {number[]} */
  const brackets = []; // Positions of unmatched opening brackets.

  for (let i = start; i < length;) {
    const char = mdNonNull(text[i]);

    if (char === '\\' && i + 1 < length && mdEscapableRe.test(mdNonNull(text[i + 1]))) {
      add(mdMarker, i, i + 1);
      i += 2;
      continue;
    }

    if (char === '`') { // A code span closes at the next run of backticks of equal length.
      let open = i + 1;
      while (text[open] === '`') open++;
      const count = open - i;
      let close = -1;
      for (let j = open; j < length;) {
        if (text[j] !== '`') { j++; continue; }
        let runEnd = j + 1;
        while (text[runEnd] === '`') runEnd++;
        if (runEnd - j === count) { close = j; break; }
        j = runEnd;
      }
      if (close >= 0) {
        add(mdCode | mdMarker, i, open);
        add(mdCode, open, close);
        add(mdCode | mdMarker, close, close + count);
        i = close + count;
      } else {
        i = open;
      }
      continue;
    }

    if (char === '<') {
      let end = mdMatchAt(mdCommentRe, text, i);
      if (end >= 0) {
        add(mdComment, i, end);
        i = end;
        continue;
      }
      end = mdMatchAt(mdAutolinkRe, text, i);
      if (end >= 0) {
        add(mdMarker, i, i + 1);
        add(mdUrl, i + 1, end - 1);
        add(mdMarker, end - 1, end);
        i = end;
        continue;
      }
      end = mdMatchAt(mdTagRe, text, i);
      if (end >= 0) {
        add(mdTag, i, end);
        i = end;
        continue;
      }
    }

    if (char === '[') {
      brackets.push(i);
      i++;
      continue;
    }

    if (char === ']' && brackets.length) { // An inline link or image: `[text](destination)`.
      const open = mdNonNull(brackets.pop());
      const close = (text[i + 1] === '(') ? mdParenClose(text, i + 2) : -1;
      if (close >= 0) {
        const isImage = open > start && text[open - 1] === '!';
        add(mdMarker, isImage ? open - 1 : open, open + 1);
        add(mdLink, open + 1, i);
        add(mdMarker, i, i + 2);
        add(mdUrl, i + 2, close);
        add(mdMarker, close, close + 1);
        i = close + 1;
        continue;
      }
    }

    if (char === '*' || char === '_' || char === '~') { // Record the delimiter run; they are paired below.
      let end = i + 1;
      while (text[end] === char) end++;
      const prev = i > start ? mdNonNull(text[i - 1]) : ' ';
      const next = text[end] ?? ' ';
      const prevSpace = mdSpaceRe.test(prev), nextSpace = mdSpaceRe.test(next);
      const prevPunct = mdPunctRe.test(prev), nextPunct = mdPunctRe.test(next);
      const left = !nextSpace && (!nextPunct || prevSpace || prevPunct); // Left-flanking, as defined by CommonMark.
      const right = !prevSpace && (!prevPunct || nextSpace || nextPunct);
      const intraword = char === '_'; // Underscores within a word are not emphasis.
      delimiters.push({char, pos: i, count: end - i, length: end - i,
        canOpen: left && (!intraword || !right || prevPunct),
        canClose: right && (!intraword || !left || nextPunct)});
      i = end;
      continue;
    }

    if (char === 'h' && (i === start || !mdWordRe.test(mdNonNull(text[i - 1])))) { // A bare URL.
      let end = mdMatchAt(mdUrlRe, text, i);
      if (end >= 0) {
        end -= mdUrlTrailRe.exec(text.slice(i, end))?.[0].length ?? 0; // Sentence punctuation is not part of the URL.
        for (let depth = 0, k = i; k < end; k++) { // Nor is a closing parenthesis that the URL did not open.
          if (text[k] === '(') depth++;
          else if (text[k] === ')' && --depth < 0) { end = k; break; }
        }
        add(mdUrl, i, end);
        i = end;
        continue;
      }
    }

    i++;
  }

  // Pair the delimiter runs, following the CommonMark emphasis algorithm.
  for (let closerIdx = 0; closerIdx < delimiters.length; closerIdx++) {
    const closer = mdNonNull(delimiters[closerIdx]);
    if (!closer.canClose) continue;
    while (closer.count > 0) {
      let openerIdx = closerIdx - 1;
      for (; openerIdx >= 0; openerIdx--) {
        const opener = mdNonNull(delimiters[openerIdx]);
        if (opener.char !== closer.char || !opener.canOpen || opener.count === 0) continue;
        if (closer.char === '~') { // Strikethrough uses one or two tildes, matched in number.
          if (opener.count === closer.count && closer.count <= 2) break;
          continue;
        }
        // The "rule of three" disambiguates runs that can both open and close.
        const isAmbiguous = (opener.canClose || closer.canOpen) && (opener.length + closer.length) % 3 === 0
          && (opener.length % 3 !== 0 || closer.length % 3 !== 0);
        if (!isAmbiguous) break;
      }
      if (openerIdx < 0) break;
      const opener = mdNonNull(delimiters[openerIdx]);
      const used = (closer.char === '~') ? closer.count : ((opener.count >= 2 && closer.count >= 2) ? 2 : 1);
      const style = (closer.char === '~') ? mdStrike : ((used === 2) ? mdStrong : mdEm);
      const openEnd = opener.pos + opener.count; // The opener is consumed from its end; the closer from its start.
      add(mdMarker, openEnd - used, openEnd);
      add(style, openEnd, closer.pos);
      add(mdMarker, closer.pos, closer.pos + used);
      opener.count -= used;
      closer.pos += used;
      closer.count -= used;
      for (let k = openerIdx + 1; k < closerIdx; k++) mdNonNull(delimiters[k]).count = 0; // Enclosed runs cannot pair outward.
    }
  }
}


/**
 * A run of emphasis or strikethrough delimiter characters.
 * `count` is the number of characters not yet paired; `length` is the original count.
 * @typedef {{char:string, pos:number, count:number, length:number, canOpen:boolean, canClose:boolean}} MdDelimiter
 */


/**
 * Return the index of the parenthesis closing a link destination that begins at `from`, or -1.
 * @param {string} text
 * @param {number} from
 * @returns {number}
 */
function mdParenClose(text, from) {
  let depth = 1;
  for (let i = from; i < text.length; i++) {
    const char = text[i];
    if (char === '\\') i++;
    else if (char === '(') depth++;
    else if (char === ')' && --depth === 0) return i;
  }
  return -1;
}


/**
 * Replace the selection of `textarea` with `text`, as if typed.
 * @param {HTMLTextAreaElement} textarea
 * @param {string} text
 */
function mdInsertText(textarea, text) {
  textarea.focus();
  // `execCommand` is deprecated, but it is the only insertion that joins the undo history of the textarea.
  if (document.execCommand('insertText', false, text)) return;
  textarea.setRangeText(text, textarea.selectionStart, textarea.selectionEnd, 'end');
  textarea.dispatchEvent(new InputEvent('input', {bubbles: true}));
}


/**
 * @param {number} size - A byte count.
 * @returns {string}
 */
function mdFormatSize(size) {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} kB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}


/**
 * Match the sticky pattern `re` at `pos`. Return the end index of the match, or -1.
 * @param {RegExp} re
 * @param {string} text
 * @param {number} pos
 * @returns {number}
 */
function mdMatchAt(re, text, pos) {
  re.lastIndex = pos;
  return re.test(text) ? re.lastIndex : -1;
}


/**
 * @template T
 * @param {T} val
 * @returns {NonNullable<T>}
 */
function mdNonNull(val) {
  if (val == null) throw new Error('Unexpected null value.');
  return val;
}


customElements.define('markdown-editor', MarkdownEditor); // Last, because defining upgrades existing elements immediately.
