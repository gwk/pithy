// Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

// Checks for markdown-editor.html.

'use strict';

/** @type {string[]} */
const cspViolations = [];
document.addEventListener('securitypolicyviolation', event => {
  cspViolations.push(`${event.violatedDirective}: ${event.blockedURI}`);
});


/**
 * Coloring cases: Markdown text and the expected layer, as written by `describeLayer`.
 * @type {[string, string][]}
 */
const coloringCases = [
  ['plain text', '|plain text'],
  ['', '|<br>'],
  ['# Title', 'heading|{marker:#} Title'],
  ['## Two ##', 'heading|{marker:##} Two{marker: ##}'],
  ['#hashtag', '|#hashtag'],
  ['> quoted *text*', 'quote|{marker:> }quoted {marker:*}{em:text}{marker:*}'],
  ['> # Quoted heading', 'quote heading|{marker:> #} Quoted heading'],
  ['- item', '|{list:-} item'],
  ['  12. item', '|{list:  12.} item'],
  ['- [x] done', '|{list:- [x]} done'],
  ['-not a list', '|-not a list'],
  ['* * *', '|{marker:* * *}'],
  ['---', '|{marker:---}'],
  ['a **b** c', '|a {marker:**}{strong:b}{marker:**} c'],
  ['a __b__ c', '|a {marker:__}{strong:b}{marker:__} c'],
  ['***both***', '|{marker:*}{marker em:**}{em strong:both}{marker em:**}{marker:*}'],
  ['**a *b* c**', '|{marker:**}{strong:a }{marker strong:*}{em strong:b}{marker strong:*}{strong: c}{marker:**}'],
  ['snake_case_name and 2 * 3 * 4', '|snake_case_name and 2 * 3 * 4'],
  ['unclosed *text', '|unclosed *text'],
  ['~~gone~~ and ~one~', '|{marker:~~}{strike:gone}{marker:~~} and {marker:~}{strike:one}{marker:~}'],
  ['escaped \\*not em\\*', '|escaped {marker:\\}*not em{marker:\\}*'],
  ['use `a*b*` here', '|use {marker code:`}{code:a*b*}{marker code:`} here'],
  ['``a ` b``', '|{marker code:``}{code:a ` b}{marker code:``}'],
  ['unclosed ` tick *em*', '|unclosed ` tick {marker:*}{em:em}{marker:*}'],
  ['[text](https://example.com/a_b_c)', '|{marker:[}{link:text}{marker:](}{url:https://example.com/a_b_c}{marker:)}'],
  ['![alt](img.png)', '|{marker:![}{link:alt}{marker:](}{url:img.png}{marker:)}'],
  ['[a](b(c)d) e', '|{marker:[}{link:a}{marker:](}{url:b(c)d}{marker:)} e'],
  ['[not a link] (x)', '|[not a link] (x)'],
  ['see https://example.com/x_y. Next', '|see {url:https://example.com/x_y}. Next'],
  ['(https://example.com/a)', '|({url:https://example.com/a})'],
  ['<https://example.com>', '|{marker:<}{url:https://example.com}{marker:>}'],
  ['<example name="x">text</example>', '|{tag:<example name="x">}text{tag:</example>}'],
  ['a < b and c > d', '|a < b and c > d'],
  ['<!-- note --> text', '|{comment:<!-- note -->} text'],
];

/** Multi-line cases; lines are joined by newlines in both columns.
 * @type {[string[], string[]][]} */
const blockCases = [
  [['```python', 'x = *1*', '', '```', '*after*'],
   ['code|{marker:```}python', 'code|x = *1*', 'code|<br>', 'code|{marker:```}', '|{marker:*}{em:after}{marker:*}']],
  [['~~~', '```', '~~~', 'out'], ['code|{marker:~~~}', 'code|```', 'code|{marker:~~~}', '|out']],
  [['````', '```', '````'], ['code|{marker:````}', 'code|```', 'code|{marker:````}']],
  [['  ```', '  # not a heading'], ['code|  {marker:```}', 'code|  # not a heading']],
  [['a', ''], ['|a', '|<br>']],
];


/**
 * Describe the coloring layer as text: one line per element, written `classes|content`,
 * with each span written `{classes:text}` and the `md-` prefixes removed.
 * @param {Element} layer
 * @returns {string}
 */
function describeLayer(layer) {
  return [...layer.children].map(line => {
    const content = [...line.childNodes].map(node => {
      if (node instanceof HTMLBRElement) return '<br>';
      if (node instanceof HTMLSpanElement) return `{${node.className.replace(/md-/g, '')}:${node.textContent}}`;
      return node.textContent;
    }).join('');
    return `${line.className.replace(/md-/g, '')}|${content}`;
  }).join('\n');
}


/** Wait for mutation observers and layout. */
function settle() {
  return new Promise(resolve => requestAnimationFrame(() => resolve(null)));
}


runTestSuite(async check => {
  /** @param {unknown} expected @param {unknown} actual @param {string} message */
  function checkEqual(expected, actual, message) {
    if (expected !== actual) throw new Error(`${message}\n  expected: ${JSON.stringify(expected)}\n  actual:   ${JSON.stringify(actual)}`);
    check(true, message);
  }

  const editor = /** @type {MarkdownEditor} */ (document.querySelector('#editor'));
  const textarea = /** @type {HTMLTextAreaElement} */ (document.querySelector('#text'));
  const form = /** @type {HTMLFormElement} */ (document.querySelector('#form'));
  const layer = /** @type {HTMLElement} */ (editor.querySelector('.md-highlight'));
  check(editor instanceof MarkdownEditor && layer, 'The element is defined and has a coloring layer');
  const layerText = () => [...layer.children].map(line => line.textContent).join('\n');

  const initial = '# Initial\n\nLiteral \\n and \\t stay as typed.';
  checkEqual(initial, editor.value, 'Literal backslash sequences in the page source are not converted');
  checkEqual(initial, layerText(), 'The layer shows the initial text');

  for (const [text, expected] of coloringCases) {
    editor.value = text;
    checkEqual(expected, describeLayer(layer), `Coloring: ${JSON.stringify(text)}`);
    checkEqual(text, layerText(), `Text is unaltered: ${JSON.stringify(text)}`);
  }
  for (const [lines, expected] of blockCases) {
    editor.value = lines.join('\n');
    checkEqual(expected.join('\n'), describeLayer(layer), `Blocks: ${JSON.stringify(lines)}`);
  }

  // Force one trial to change geometry independently of the fonts installed on the test machine.
  const stylesheet = mdNonNull([...document.styleSheets].find(sheet => sheet.href?.endsWith('/markdown.css')));
  const rule = stylesheet.insertRule(
    '#form :is([data-md-face], [data-md-face] *) { font-weight: inherit; font-style: inherit; }', stylesheet.cssRules.length);
  const mismatchRule = stylesheet.insertRule(
    '#form [data-md-face][data-test-shift] { letter-spacing: 1px; }', stylesheet.cssRules.length);
  const faceView = document.createElement('div');
  editor.after(faceView);
  /** @param {Element} span */
  const strokeWidth = span => getComputedStyle(span).getPropertyValue('-webkit-text-stroke-width');
  try {
    editor.value = '**matching** and **different** followed by text';
    const spans = layer.querySelectorAll('.md-strong');
    const matching = mdNonNull(spans[0]);
    const different = mdNonNull(spans[1]);
    different.setAttribute('data-test-shift', '');
    textarea.setSelectionRange(4, 23, 'backward');
    highlightMarkdown(faceView, '**read-only** and **different**');
    const viewSpans = faceView.querySelectorAll('.md-strong');
    mdNonNull(viewSpans[1]).setAttribute('data-test-shift', '');
    await settle();
    await settle(); // Resize observers run after the animation frame callbacks.
    check(matching.hasAttribute('data-md-face'), 'A matching run keeps the bold weight');
    check(!different.hasAttribute('data-md-face'), 'A mismatched run on the same line keeps the stroke');
    checkEqual('4,23,backward', [textarea.selectionStart, textarea.selectionEnd, textarea.selectionDirection].join(','),
      'Face verification preserves selection');
    check(mdNonNull(viewSpans[0]).hasAttribute('data-md-face'), 'A matching run in a read-only view keeps the bold weight');
    check(!mdNonNull(viewSpans[1]).hasAttribute('data-md-face'), 'A mismatched run in a read-only view keeps the stroke');
    checkEqual('0px', strokeWidth(matching), 'A run with the bold weight has no stroke');
    check(strokeWidth(different) !== '0px', 'A mismatched run is drawn with the stroke');
    // A font load verifies again; here the runs that mismatched now match.
    different.removeAttribute('data-test-shift');
    mdNonNull(viewSpans[1]).removeAttribute('data-test-shift');
    document.fonts.dispatchEvent(new Event('loadingdone'));
    check(different.hasAttribute('data-md-face'), 'A font load verifies faces again in the editor');
    check(mdNonNull(viewSpans[1]).hasAttribute('data-md-face'), 'A font load verifies faces again in a read-only view');

    // Headings and table header rows are verified as whole lines.
    editor.value = '# Heading with **nested** bold\n## Different\n\nItem | Count\n:--- | ---:\n**Draft** | 1';
    const [heading, differentHeading, , tableHead, , tableRow] = layer.children;
    mdNonNull(differentHeading).setAttribute('data-test-shift', '');
    await settle();
    const nested = mdNonNull(mdNonNull(heading).querySelector('.md-strong'));
    check(mdNonNull(heading).hasAttribute('data-md-face'), 'A matching heading keeps the bold weight');
    check(!nested.hasAttribute('data-md-face'), 'A bold run within a heading is not verified separately');
    checkEqual('0px', strokeWidth(nested), 'A bold run within a bold heading has no stroke');
    check(!mdNonNull(differentHeading).hasAttribute('data-md-face'), 'A mismatched heading keeps the stroke');
    check(strokeWidth(mdNonNull(differentHeading)) !== '0px', 'A mismatched heading is drawn with the stroke');
    check(mdNonNull(tableHead).hasAttribute('data-md-face'), 'A matching table header row keeps the bold weight');
    check(!mdNonNull(tableRow).hasAttribute('data-md-face'), 'A table body row is not bold as a whole');
    check(mdNonNull(mdNonNull(tableRow).querySelector('.md-strong')).hasAttribute('data-md-face'),
      'A bold run in a table body row keeps the bold weight');

    // Emphasis is verified like bold runs, and a run that is both is verified once.
    editor.value = '*em* and *different* and ***both***\n# Heading with *nested* emphasis';
    const [emLine, emHeading] = layer.children;
    const [em, differentEm] = mdNonNull(emLine).querySelectorAll('.md-em:not(.md-marker)');
    mdNonNull(differentEm).setAttribute('data-test-shift', '');
    await settle();
    check(mdNonNull(em).hasAttribute('data-md-face'), 'A matching emphasis run keeps the italic style');
    check(!mdNonNull(differentEm).hasAttribute('data-md-face'), 'A mismatched emphasis run stays upright');
    check(mdNonNull(mdNonNull(emLine).querySelector('.md-em.md-strong:not(.md-marker)')).hasAttribute('data-md-face'),
      'A run that is both bold and emphasis keeps its face');
    check(mdNonNull(emHeading).hasAttribute('data-md-face'), 'A heading with emphasis is verified as a whole line');
    check(!mdNonNull(mdNonNull(emHeading).querySelector('.md-em')).hasAttribute('data-md-face'),
      'An emphasis run within a heading is not verified separately');

    // An edit verifies only the lines that it replaced. Removing a mark by hand shows which lines were verified again.
    editor.value = '**kept**\n**edited**';
    await settle();
    const kept = mdNonNull(layer.querySelector('.md-strong'));
    check(kept.hasAttribute('data-md-face'), 'A new line is verified');
    kept.removeAttribute('data-md-face');
    editor.value = '**kept**\n**edited** again';
    await settle();
    check(kept.isConnected && !kept.hasAttribute('data-md-face'), 'An edit does not verify an unchanged line again');
    check(mdNonNull(layer.querySelectorAll('.md-strong')[1]).hasAttribute('data-md-face'), 'An edit verifies the changed line');
    verifyMarkdownFaces();
    check(kept.hasAttribute('data-md-face'), 'verifyMarkdownFaces verifies every line again');
    kept.removeAttribute('data-md-face');
    const widthRule = stylesheet.insertRule('#editor { width: 20em; }', stylesheet.cssRules.length);
    try {
      for (let i = 0; i < 3; i++) await settle(); // The resize observer runs after one frame and schedules the next.
      check(kept.hasAttribute('data-md-face'), 'A width change verifies every line again');
    } finally {
      stylesheet.deleteRule(widthRule);
    }
  } finally {
    faceView.remove();
    stylesheet.deleteRule(mismatchRule);
    stylesheet.deleteRule(rule);
  }

  const preview = document.createElement('div');
  editor.after(preview);

  // Without the test rules above, the face of each run follows its mark, whatever the installed fonts allow.
  highlightMarkdown(preview, '**strong** *em* ***both***\n# Heading with *nested* emphasis');
  await settle();
  await settle();
  for (const span of preview.querySelectorAll(':scope > :first-child > :not(.md-marker)')) {
    const marked = span.hasAttribute('data-md-face');
    const {fontWeight, fontStyle} = getComputedStyle(span);
    checkEqual(marked && span.matches('.md-strong') ? '700' : '400', fontWeight, `Weight follows the mark: ${span.className}`);
    checkEqual(marked && span.matches('.md-em') ? 'italic' : 'normal', fontStyle, `Style follows the mark: ${span.className}`);
  }
  const previewHeadingLine = mdNonNull(preview.children[1]);
  checkEqual(previewHeadingLine.hasAttribute('data-md-face') ? 'italic' : 'normal',
    getComputedStyle(mdNonNull(previewHeadingLine.querySelector('.md-em'))).fontStyle,
    'Emphasis within a heading follows the line');
  const tableHeader = 'Item | Count';
  const tableDivider = ':--- | ---:';
  const tableRow = '| **Draft** \\| review | `12` |';
  const table = [tableHeader, tableDivider, tableRow].join('\n');
  editor.value = [tableHeader, ':--- | ---: | ---', tableRow].join('\n');
  checkEqual(0, layer.querySelectorAll('.md-table-head').length, 'A divider must match the number of header cells');
  editor.value = table;
  checkEqual([
    'table-head|Item {table-marker:|} Count',
    'table-divider|{table-marker::--- | ---:}',
    'table-row|{table-marker:|} {marker:**}{strong:Draft}{marker:**} {marker:\\}| review '
      + '{table-marker:|} {marker code:`}{code:12}{marker code:`} {table-marker:|}',
  ].join('\n'), describeLayer(layer), 'Table pipes, header, alignment markers and inline spans are colored');
  checkEqual(table, new FormData(form).get('markdown'), 'Table coloring preserves submitted source');
  highlightMarkdown(preview, table);
  checkEqual(describeLayer(layer), describeLayer(preview), 'Read-only tables use the editor coloring');
  checkEqual(table, preview.textContent, 'Read-only table coloring preserves the source and spacing');
  const tableMarker = /** @type {HTMLElement} */ (preview.querySelector('.md-table-marker'));
  const inlineMarker = /** @type {HTMLElement} */ (preview.querySelector('.md-marker'));
  for (const theme of ['light', 'dark']) {
    preview.dataset.theme = theme;
    check(getComputedStyle(tableMarker).color !== getComputedStyle(inlineMarker).color,
      `Table punctuation has a distinct color in the ${theme} theme`);
  }
  delete preview.dataset.theme;
  editor.value = [table, '', 'ordinary | pipe', '', '~~~', table, '~~~'].join('\n');
  checkEqual(1, layer.querySelectorAll('.md-table-head').length, 'Table syntax inside a code fence stays literal');
  checkEqual(1, layer.querySelectorAll('.md-table-row').length, 'A blank line ends table coloring');
  editor.value = [tableHeader, '', tableRow].join('\n');
  checkEqual(0, layer.querySelectorAll('.md-table-head, .md-table-row').length, 'Deleting the divider clears table coloring');

  const response = '\n# Answer\n\n```html\n<img src="example.png">\n```\n\n*Done*';
  editor.value = response;
  highlightMarkdown(preview, (response + '\n').replace(/\n/g, '\r\n'));
  checkEqual(response + '\n', preview.textContent, 'Read-only highlighting preserves text with normalized line breaks');
  checkEqual(3, preview.querySelectorAll(':scope > .md-code').length, 'Read-only highlighting tracks fenced code');
  checkEqual(0, preview.querySelectorAll('img, textarea').length, 'Read-only highlighting inserts literal text');
  const previewHeading = /** @type {HTMLElement} */ (preview.querySelector('.md-heading'));
  const editorHeading = /** @type {HTMLElement} */ (layer.querySelector('.md-heading'));
  checkEqual(getComputedStyle(editorHeading).color, getComputedStyle(previewHeading).color, 'Read-only heading shares the palette');
  highlightMarkdown(preview, response);
  const range = document.createRange();
  range.selectNodeContents(preview);
  const selection = getSelection();
  if (!selection) throw new Error('Expected a document selection');
  selection.removeAllRanges();
  selection.addRange(range);
  checkEqual(response, selection.toString(), 'Read-only highlighting can be selected with its line breaks');
  selection.removeAllRanges();
  highlightMarkdown(preview, 'Updated response');
  checkEqual('Updated response', preview.textContent, 'A new response replaces the previous highlighting');

  const unaligned = 'name|n|mode\n:-|-:|:-:\nab|30|yes\nlonger|2|x';
  const aligned = [
    '| name   |    n | mode  |',
    '| :----- | ---: | :---: |',
    '| ab     |   30 |  yes  |',
    '| longer |    2 |   x   |',
  ].join('\n');
  checkEqual(aligned, reformatMarkdown(unaligned).text, 'Formatting normalizes all three column alignments');
  checkEqual(aligned, reformatMarkdown(aligned).text, 'Formatting is idempotent');
  const fenced = `\r\n\r\n~~~\r\n${unaligned}\r\n~~~\r\n`;
  const unalignedCrlf = unaligned.replace(/\n/g, '\r\n');
  const alignedCrlf = aligned.replace(/\n/g, '\r\n');
  checkEqual(alignedCrlf + fenced, reformatMarkdown(unalignedCrlf + fenced).text, 'Formatting keeps line endings and fences');
  const irregular = 'name|n\n---|---\na\\|b|1|extra\n| only |';
  checkEqual('| name | n   |\n| ---- | --- |\n| a\\|b | 1   | extra |\n| only |', reformatMarkdown(irregular).text,
    'Formatting preserves escaped pipes and the contents of ragged rows');
  // Padding stops at the width limit. Rows that exceed it unpadded get no padding and do not widen the columns.
  const wide = 'a|b|c\n-|-|-\nlon|longer|c\n' + 'w'.repeat(30) + '|v|u';
  checkEqual([
    '| a   | b      | c |',
    '| --- | ---- | --- |',
    '| lon | longer | c |',
    `| ${'w'.repeat(30)} | v | u |`,
  ].join('\n'), reformatMarkdown(wide, undefined, {maxWidth: 20}).text, 'Formatting pads lines only up to the max width');
  checkEqual(reformatMarkdown(wide).text, reformatMarkdown(wide, undefined, {maxWidth: 128}).text,
    'The default max width is 128');
  highlightMarkdown(preview, unaligned, {alignTables: true});
  checkEqual(aligned, preview.textContent, 'Read-only highlighting can opt in to table alignment');
  highlightMarkdown(preview, unaligned);
  checkEqual(unaligned, preview.textContent, 'Read-only highlighting preserves source by default');
  preview.remove();

  editor.value = unaligned;
  textarea.setSelectionRange(0, 4);
  editor.reformat();
  checkEqual(aligned, textarea.value, 'Reformat updates the textarea value');
  const selectedText = textarea.value.slice(textarea.selectionStart, textarea.selectionEnd);
  checkEqual('name', selectedText, 'Reformat retains selected cell text');
  checkEqual(aligned, layerText(), 'Reformat refreshes the coloring layer');
  checkEqual(aligned, new FormData(form).get('markdown'), 'Reformat is reflected in form data');
  document.execCommand('undo');
  checkEqual(unaligned, textarea.value, 'Reformat is undoable');
  editor.value = wide;
  editor.reformat({maxWidth: 20});
  checkEqual(reformatMarkdown(wide, undefined, {maxWidth: 20}).text, textarea.value, 'Reformat accepts a max width');

  // The textarea must never transform its text.
  for (const text of ['a\\nb\\tc\\r', 'tab\there', '<script>alert(1)</script> & &amp;', '\n\nleading and trailing\n\n', ' ']) {
    editor.value = text;
    checkEqual(text, textarea.value, `Value round trip: ${JSON.stringify(text)}`);
    checkEqual(text, layerText(), `Layer round trip: ${JSON.stringify(text)}`);
    checkEqual(text, new FormData(form).get('markdown'), `Form submission: ${JSON.stringify(text)}`);
  }

  // Geometry: the layer and the textarea must lay out the same text identically at any width.
  const paragraph = 'Wrapping **prose** with `code`, [links](https://example.com/a/long/path?query=value) and <tags> '.repeat(6);
  const sample = `# Heading\n\n${paragraph}\n\n- item ${paragraph}\n\n${table}\n\n\`\`\`\n${'x'.repeat(300)}\n\tindented\n\`\`\`\n\n日本語 emoji 🙂 **bold 🙂 text**\n`;
  editor.value = sample;
  for (const autoResize of [false, true]) {
    editor.toggleAttribute('auto-resize', autoResize);
    for (const width of ['900px', '613px', '347px', '181px']) {
      editor.style.width = width;
      await settle();
      const mode = `${autoResize ? 'auto-resize' : 'fixed'} at ${width}`;
      checkEqual(layer.offsetHeight, textarea.offsetHeight, `Layer and textarea have equal heights: ${mode}`);
      checkEqual(layer.offsetWidth, textarea.offsetWidth, `Layer and textarea have equal widths: ${mode}`);
      checkEqual(textarea.clientHeight, textarea.scrollHeight, `The textarea text fits its box exactly: ${mode}`);
      checkEqual(0, textarea.scrollTop, `The textarea is not scrolled: ${mode}`);
      if (autoResize) check(editor.scrollHeight <= editor.clientHeight, `The editor grows to fit: ${mode}`);
      else check(editor.scrollHeight > editor.clientHeight, `The editor scrolls: ${mode}`);
    }
  }
  editor.style.removeProperty('width');
  editor.removeAttribute('auto-resize');

  // Incremental rendering keeps the elements of unchanged lines.
  editor.value = 'one\ntwo\nthree\nfour';
  const [first, second, third, fourth] = layer.children;
  editor.value = 'one\ntwo\nnew\n*lines*\nthree\nfour';
  check(layer.children[0] === first && layer.children[1] === second, 'Unchanged leading lines are kept');
  check(layer.children[4] === third && layer.children[5] === fourth, 'Unchanged trailing lines are kept');
  checkEqual('|one\n|two\n|new\n|{marker:*}{em:lines}{marker:*}\n|three\n|four', describeLayer(layer), 'Inserted lines render');
  editor.value = 'one\n```\ntwo\nnew';
  checkEqual('|one\ncode|{marker:```}\ncode|two\ncode|new', describeLayer(layer), 'An opened fence recolors the following lines');
  editor.value = '';
  checkEqual('|<br>', describeLayer(layer), 'Empty text renders one empty line');

  // User input.
  textarea.value = 'typed *text*';
  checkEqual('|<br>', describeLayer(layer), 'Assigning the textarea value directly does not refresh');
  textarea.dispatchEvent(new InputEvent('input', {bubbles: true}));
  checkEqual('|typed {marker:*}{em:text}{marker:*}', describeLayer(layer), 'An input event refreshes');
  textarea.value = 'direct';
  editor.refresh();
  checkEqual('|direct', describeLayer(layer), 'refresh() refreshes');

  // Changing attributes must leave the textarea, its text and its selection alone; see the settings demo in the dev app.
  editor.value = 'keep this selection';
  textarea.focus();
  textarea.setSelectionRange(5, 9);
  editor.setAttribute('auto-resize', '');
  await settle();
  check(editor.querySelector('textarea') === textarea && editor.querySelector('.md-highlight') === layer,
    'An attribute change keeps the textarea and the layer');
  checkEqual('5-9', `${textarea.selectionStart}-${textarea.selectionEnd}`, 'An attribute change keeps the selection');
  check(document.activeElement === textarea, 'An attribute change keeps focus');
  editor.removeAttribute('auto-resize');

  // DOM replacement, as performed by a morph that does not skip the element's children.
  layer.remove();
  await settle();
  check(layer.parentNode === editor, 'A removed layer is restored');
  checkEqual('|keep this selection', describeLayer(layer), 'A restored layer is intact');
  layer.replaceChildren();
  await settle();
  checkEqual('|keep this selection', describeLayer(layer), 'An emptied layer is rendered again');
  const replacement = document.createElement('textarea');
  replacement.name = 'markdown';
  replacement.textContent = '## Replaced';
  textarea.replaceWith(replacement);
  await settle();
  checkEqual('heading|{marker:##} Replaced', describeLayer(layer), 'A replaced textarea is adopted');
  replacement.textContent = '## Default changed';
  await settle();
  checkEqual('heading|{marker:##} Default changed', describeLayer(layer), 'A changed default value refreshes');

  // Form reset.
  editor.value = 'edited';
  form.reset();
  await new Promise(resolve => setTimeout(resolve, 20));
  checkEqual('heading|{marker:##} Default changed', describeLayer(layer), 'A form reset refreshes');

  // Reconnection.
  editor.remove();
  form.append(editor);
  editor.value = '*reconnected*';
  checkEqual('|{marker:*}{em:reconnected}{marker:*}', describeLayer(layer), 'A reconnected editor works');
  checkEqual(1, editor.querySelectorAll('.md-highlight').length, 'A reconnected editor has one layer');

  // Attachments: a pasted image becomes a reference in the text and a file in the form data.
  /** Dispatch a paste of `items` at the selection. Return whether the editor handled it.
   * @param {(File|string)[]} items */
  function paste(...items) {
    const data = new DataTransfer();
    for (const item of items) {
      if (typeof item === 'string') data.items.add(item, 'text/plain');
      else data.items.add(item);
    }
    return !replacement.dispatchEvent(new ClipboardEvent('paste', {clipboardData: data, bubbles: true, cancelable: true}));
  }
  const attachmentCount = () => editor.querySelectorAll('.md-attachments > .md-attachment > img').length;
  const imageBytes = Uint8Array.from({length: 512}, (_, i) => i % 256); // Every byte value.
  const png = new File([imageBytes], 'Screenshot.png', {type: 'image/png'});
  const jpeg = new File(['jpeg'], 'photo.jpeg', {type: 'image/jpeg'});
  editor.value = 'before  after';
  replacement.focus();
  replacement.setSelectionRange(7, 7);
  check(!paste(png), 'Without the attachments attribute an image paste is not handled');
  editor.setAttribute('attachments', 'images');
  check(!paste(png, 'text'), 'A paste that offers text is not handled');
  check(!paste(new File(['text'], 'notes.txt', {type: 'text/plain'})), 'A paste of a file that is not an image is not handled');
  checkEqual('before  after', editor.value, 'Unhandled pastes do not change the text');
  check(paste(png), 'An image paste is handled');
  checkEqual('before ![Image 1](attachment:image-1.png) after', editor.value, 'An image paste inserts a reference at the selection');
  checkEqual(replacement.value, layerText(), 'The layer shows the reference');
  checkEqual(41, replacement.selectionStart, 'The caret follows the reference');
  await settle();
  checkEqual(1, attachmentCount(), 'The strip shows the attachment');
  checkEqual(layer.offsetHeight, replacement.offsetHeight, 'The strip does not disturb the layout of the layer and textarea');
  const submitted = /** @type {File[]} */ (new FormData(form).getAll('images'));
  checkEqual(1, submitted.length, 'The form data carries the attachment');
  const file = mdNonNull(submitted[0]);
  checkEqual('image-1.png image/png', `${file.name} ${file.type}`, 'The file is named as in its reference');
  checkEqual(imageBytes.join(), new Uint8Array(await file.arrayBuffer()).join(), 'The file data is unaltered');
  check(paste(jpeg, png), 'A paste of several images is handled');
  const three = 'before ![Image 1](attachment:image-1.png)![Image 2](attachment:image-2.jpg) ![Image 3](attachment:image-3.png) after';
  checkEqual(three, editor.value, 'Each image gets a distinct reference');
  checkEqual('image-1.png,image-2.jpg,image-3.png', editor.attachments.map(f => f.name).join(), 'Attachments are in reference order');
  editor.value = three.replace('![Image 1](attachment:image-1.png)', '');
  checkEqual('image-2.jpg,image-3.png', new FormData(form).getAll('images').map(f => /** @type {File} */ (f).name).join(),
    'Deleting a reference detaches its image');
  checkEqual(2, attachmentCount(), 'The strip follows the references');
  editor.value = three + ' ![Image 1](attachment:image-1.png) ![Other](attachment:image-7.png)';
  checkEqual('image-1.png,image-2.jpg,image-3.png', editor.attachments.map(f => f.name).join(),
    'Restoring a reference attaches its image again; repeated and unknown references add nothing');
  replacement.setSelectionRange(0, 0);
  paste(png);
  check(editor.value.startsWith('![Image 8](attachment:image-8.png)'), 'New names do not collide with existing references');
  editor.value = 'no references';
  await settle();
  checkEqual(0, new FormData(form).getAll('images').length, 'Text without references submits no files');
  check(!editor.querySelector('.md-attachments'), 'The strip is removed when there are no attachments');
  checkEqual(1, editor.querySelectorAll('.md-highlight').length, 'The strip does not disturb the layer');

  // Safari reveals the caret after a paste by scrolling the textarea before the input event lets it grow.
  // Simulate that with a rule that holds the textarea short, then let it grow as the input event is handled.
  editor.value = Array.from({length: 100}, (_, i) => `line ${i}`).join('\n');
  await settle();
  const shortRule = () => stylesheet.insertRule('#editor > textarea { height: 4em; }', stylesheet.cssRules.length);
  editor.scrollTop = 0;
  let short = shortRule();
  replacement.scrollTop = 200;
  checkEqual(200, replacement.scrollTop, 'The short textarea scrolls');
  editor.refresh();
  stylesheet.deleteRule(short);
  checkEqual(0, replacement.scrollTop, 'The textarea scroll is reset when the textarea grows');
  checkEqual(200, editor.scrollTop, 'The host takes the scroll of the textarea');
  editor.scrollTop = 0;
  short = shortRule();
  replacement.scrollTop = 100;
  await settle();
  stylesheet.deleteRule(short);
  checkEqual(0, replacement.scrollTop, 'A scroll of the textarea outside of input is reset');
  checkEqual(100, editor.scrollTop, 'The host takes that scroll too');
  editor.value = 'no references';

  const style = getComputedStyle(replacement);
  check(style.color === 'rgba(0, 0, 0, 0)', 'The textarea text is transparent');
  checkEqual(0, document.querySelectorAll('markdown-editor [style], style').length, 'No style attributes or elements are created');
  checkEqual('', cspViolations.join('; '), 'No Content Security Policy violations');
});
