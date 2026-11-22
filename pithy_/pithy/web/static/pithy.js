// Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

/*
 * pithy.js is a general-purpose JavaScript library for use by pithy web applications.
 * It is intended to be included in the HTML head element as follows:
 * <script src="/static/pithy.js"></script>
 * It expects htmx 4 to also be loaded.
 * pithy.js cannot be loaded using async/defer because the `once()` function must be available to inline script elements.
 * Other libraries can be loaded using async/defer.
 */

"use strict";

const assert = console.assert;
const log = console.log;

/**
 * Apply the saved theme. Loading pithy.js calls this, unless the root html element sets a fixed data-theme.
 * Load pithy.js in the head without `defer`, so that the theme is applied before the body is rendered.
 * The optional select contains auto/light/dark values. It is found by id on each use, so the page can replace it.
 * See `theme_selector` in pithy.html.parts.
 * Preferences use localStorage key `pithy.web.theme`, shared only within the same origin.
 * For a fixed theme, set <html data-theme="light"> (or "dark").
 * @param {string} selectId
 */
function initTheme(selectId = 'theme-mode') {
  let mode = 'auto';
  try {
    const saved = localStorage.getItem('pithy.web.theme');
    if (saved === 'light' || saved === 'dark') mode = saved;
  } catch {
    // Storage can be unavailable; theme selection still works for this page.
  }
  document.documentElement.dataset.theme = mode;

  // The listener is delegated because a swap can replace the select, such as an out-of-band navigation bar.
  if (!_themeSelectId) {
    document.addEventListener('change', event => {
      const select = event.target;
      if (select instanceof HTMLSelectElement && select.id === _themeSelectId) setTheme(select.value);
    });
  }
  _themeSelectId = selectId;
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', _syncThemeSelect, {once: true});
  } else {
    _syncThemeSelect();
  }
}

/** The id of the theme select, or empty if `initTheme` has not run. */
let _themeSelectId = '';

/** Show the current theme in the theme select. The server renders it without knowing the saved choice. */
function _syncThemeSelect() {
  const select = _themeSelectId && document.getElementById(_themeSelectId);
  if (select instanceof HTMLSelectElement) select.value = document.documentElement.dataset.theme || 'auto';
}

if (!document.documentElement.dataset.theme) initTheme();


/**
 * Apply and save a theme choice. Custom theme controls can call this directly.
 * @param {string} mode
 */
function setTheme(mode) {
  if (mode !== 'auto' && mode !== 'light' && mode !== 'dark') throw new Error(`Invalid theme: ${mode}`);
  document.documentElement.dataset.theme = mode;
  try {
    localStorage.setItem('pithy.web.theme', mode);
  } catch {
    // Keep the selected theme even when it cannot be saved.
  }
}


/**
 * Set up the browser environment.
 */
function _configurePithy() {
  _configureWindow();
  _configureSafariDateInputs();
  _configureCheckboxes();
  _configureHtmx();
  _configureLoadedContent(document.body);
  //^ htmx processes the initial document before `_configureHtmx` registers this as an `htmx.onLoad` callback.
}


/** Make Safari date inputs open their picker when clicked, matching Chrome's calendar affordance. */
function _configureSafariDateInputs() {
  if (!document.documentElement.classList.contains('safari')) return;
  document.addEventListener('click', event => {
    const target = event.target;
    if (target instanceof HTMLInputElement && target.type === 'date' && !target.readOnly) target.showPicker();
  });
}


/*
 * Checkboxes.
 *
 * HTML sends a checkbox only when it is checked, so normally an unchecked box is indistinguishable from an absent field.
 * pithy.html provides a stricter protocol via `data-pithy-checkbox`; checkboxes without that attribute retain native behavior.
 * * Input.bool_checkbox sets `data-pithy-checkbox="bool"`; its state is always sent as the string 'true' or 'false',
 *   and `pithy.web.endpoint` bool fields accept these.
 * * labeled_checkboxes sets `data-pithy-checkbox="set"`; each member has a value and shares the set's name.
 *   HTML sends the values of the checked members; when none is checked, a single NUL character is sent for the name,
 *   and `pithy.web.endpoint` list fields accept it as the empty list.
 *   NUL is reserved and cannot be a choice value; an empty string is an ordinary choice value.
 *   A lone set checkbox as the htmx source element is left to htmx, because a single member cannot represent the set.
 *
 * Request bodies are built at two points, and both are hooked:
 * the `formdata` event covers native form submission and `new FormData(form)`,
 * which htmx uses when the source element has a form ancestor;
 * `htmx:config:request` covers a lone source element and `hx-include` elements, which htmx serializes itself.
 */

/**
 * Whether `el` is an enabled named checkbox explicitly marked as a pithy bool checkbox.
 * @param {Element|RadioNodeList} el
 * @returns {el is HTMLInputElement}
 */
function isBoolCheckbox(el) {
  return el instanceof HTMLInputElement && el.type === 'checkbox' && el.name !== '' && el.dataset.pithyCheckbox === 'bool'
    && !el.matches(':disabled');
}


/**
 * Whether `el` is an enabled named checkbox explicitly marked as a pithy set checkbox.
 * @param {Element|RadioNodeList} el
 * @returns {el is HTMLInputElement}
 */
function isSetCheckbox(el) {
  return el instanceof HTMLInputElement && el.type === 'checkbox' && el.name !== '' && el.dataset.pithyCheckbox === 'set'
    && !el.matches(':disabled');
}


/**
 * Set the checkbox states of `els` into `formData`: 'true'/'false' for each bool checkbox,
 * and a NUL character for each set checkbox name that has no checked member in `formData`.
 * @param {Iterable<Element|RadioNodeList>} els
 * @param {FormData} formData
 * @param {Set<string>} skip - Names to leave alone, because `hx-vals` or `htmx.ajax()` values set them explicitly.
 */
function _setCheckboxValues(els, formData, skip) {
  const setNames = new Set();
  for (const el of els) {
    if (isBoolCheckbox(el)) { if (!skip.has(el.name)) formData.set(el.name, String(el.checked)); }
    else if (isSetCheckbox(el)) { if (!skip.has(el.name)) setNames.add(el.name); }
  }
  for (const name of setNames) {
    // FormData(form) may already have an empty-set marker, followed by checked values appended by hx-include.
    // NUL is reserved for this protocol and cannot be a checkbox choice value.
    const values = formData.getAll(name);
    if (values.includes('\x00') && values.some(value => value !== '\x00')) {
      formData.delete(name);
      for (const value of values) { if (value !== '\x00') formData.append(name, value); }
    }
    if (!formData.has(name)) {
      formData.set(name, '\x00');
    }
  }
}


/**
 * Set the checkbox states of `el` into `formData`, mirroring how htmx collects a lone element.
 * If the element is a bool checkbox, set its own state; otherwise, set the state of its named descendants.
 * In order to remain consistent with htmx `#addInputValues`, we do not set state on descendants of a button or custom element.
 * Explicit hx-include targets also include valued checkboxes; include the complete group to submit its checked subset.
 * @param {Element} el
 * @param {FormData} formData
 * @param {Set<string>} skip - Names to leave alone, because `hx-vals` or `htmx.ajax()` values set them explicitly.
 * @param {boolean} includeSelf - Include a valued checkbox when explicitly targeted by hx-include.
 */
function _setElementCheckboxValues(el, formData, skip, includeSelf) {
  const isCheckbox = isBoolCheckbox(el) || (includeSelf && isSetCheckbox(el));
  if (isCheckbox) { _setCheckboxValues([el], formData, skip); }
  else if (el.tagName !== 'BUTTON' && !el.tagName.includes('-')) {
    _setCheckboxValues(el.querySelectorAll('input[type=checkbox]'), formData, skip);
  }
}


/** Install the `formdata` listener; the htmx listener is installed by `_configureHtmx`. */
function _configureCheckboxes() {
  document.addEventListener('formdata', (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    _setCheckboxValues(form.elements, event.formData, new Set());
  });
}


/**
 * Look up an htmx attribute on `el`, following htmx 4 explicit inheritance:
 * `name` or `name:inherited` on the element itself, else `name:inherited` on the nearest ancestor,
 * with `name:append` (or `name:inherited:append`) joined onto the inherited value.
 * Accept both `hx-` and `htmx.config.prefix` (normally `data-hx-`), preferring `hx-` when both are present.
 * `htmx.config.implicitInheritance` and `htmx.config.metaCharacter` are not supported.
 * This mirrors the private `#attributeValue` in htmx4.js, which has no public equivalent; keep them in sync.
 * @param {Element} el
 * @param {string} name
 * @returns {string|null}
 */
function _hxAttributeValue(el, name) {
  const prefix = _htmx.config.prefix;
  /** @param {string} attr */
  const names = attr => prefix ? [attr, attr.replace('hx-', prefix)] : [attr];
  /** @param {string} attr */
  const value = attr => {
    for (const spelling of names(attr)) {
      const val = el.getAttribute(spelling);
      if (val !== null) return val;
    }
    return null;
  };
  const direct = value(name) ?? value(name + ':inherited');
  if (direct !== null) return direct;
  const selector = [...names(name + ':inherited'), ...names(name + ':inherited:append')]
    .map(attr => `[${CSS.escape(attr)}]`).join(',');
  const parent = el.parentElement?.closest(selector);
  const inherited = parent ? _hxAttributeValue(parent, name) : null;
  const append = value(name + ':append') ?? value(name + ':inherited:append');
  if (append === null) return inherited;
  return inherited ? inherited + ',' + append : append;
}


// Track listener installation outside the DOM attributes, which morphing may remove while retaining the listeners.
/** @type {WeakSet<Element>} */
const _collapsibleCaptions = new WeakSet();

/**
 * Configure the caption of each `table.collapsible` to toggle the `collapsed` class, which pithy.css styles.
 * This is idempotent, so that it can be applied to swapped-in content (including morphed content that retains existing nodes).
 * @param {ParentNode} rootEl - The root element to search for collapsible tables.
 */
function _configureCollapsibleTables(rootEl) {
  for (const caption of rootEl.querySelectorAll('table.collapsible > caption')) {
    if (_collapsibleCaptions.has(caption)) { continue; }
    _collapsibleCaptions.add(caption);
    caption.addEventListener('click', () => {
      nonopt(caption.closest('table')).classList.toggle('collapsed');
    });
  }
}


addEventListener('DOMContentLoaded', _configurePithy);


/**
 * Configure the window environment.
 */
function _configureWindow() {
  // Set `safari` class on the root element if browser is Safari; `chrome` for Chrome.
  // @ts-ignore: ts(2339): 'safari' does not exist.
  if (window.safari !== undefined) {
    document.documentElement.classList.add('safari');
  }
  // @ts-ignore: ts(2339): 'chrome' does not exist.
  if (!!window.chrome) {
    document.documentElement.classList.add('chrome');
  }
}


/** @typedef {import('./htmx/htmx4').Htmx} Htmx */
/** @typedef {import('./htmx/htmx4').HtmxEventMap} HtmxEventMap */

/** @type {Htmx} */
let _htmx;

/**
 * Configure htmx if it is available: logging, error handling, and post-swap setup.
 * If htmx is not available, this function prints a message and returns.
 */
function _configureHtmx() {
  if (!('htmx' in window)) {
    log('htmx is undefined.');
    return;
  }
  _htmx = /** @type {Htmx} */ (window.htmx);

  // Preserve browser-controlled details/dialog open state during morphs, while allowing their contents to update.
  if (!_htmx.config.morphIgnore.includes('open')) _htmx.config.morphIgnore.push('open');

  if (window.location.hostname == 'localhost') {
    // htmx.config.logAll is too noisy for general use; log a few key events instead.
    for (const eventName of _htmxEventsToLog) {
      document.body.addEventListener(eventName, (event) => {
        console.log(eventName, event.target, event.detail);
      });
    }
  }

  // Error handling configuration.
  // htmx swaps error responses (4xx/5xx) by default; calling `preventDefault()` on `htmx:before:swap` cancels the swap.
  document.body.addEventListener('htmx:before:swap', function (event) {
    const ctx = event.detail.ctx;
    if (!ctx.response) return;
    const code = ctx.response.status;
    const statusText = ctx.response.raw.statusText;
    if (code === 404) {
      alert(`Error 404: resource not found: ${ctx.request.action}\n\n${ctx.text}`);
      event.preventDefault();
    } else if (code === 422) {
      // As suggested by htmx documentation, use 422 responses to signal that a form was submitted with bad data.
      // The response contains the result to be rendered, so let the swap proceed.
    } else if (code >= 500) {
      alert(`Server error ${code}: ${statusText}\n\n${ctx.text}`);
      log(ctx);
      event.preventDefault();
    } else if (code >= 400) {
      alert(`Client error ${code}: ${statusText}\n\n${ctx.text}`);
      log(ctx);
      event.preventDefault();
    }
  });

  // Send checkbox state for the elements that htmx serializes itself; see `isBoolCheckbox` and `isSetCheckbox`.
  // The `formdata` listener handles forms; reconcile their set markers after htmx has also collected hx-include values.
  document.body.addEventListener('htmx:config:request', (event) => {
    const ctx = event.detail.ctx;
    const body = ctx.request.body;
    if (!(body instanceof FormData)) return;
    // Explicit values take precedence: `hx-vals` (which htmx stores as the undeclared `ctx.vals`)
    // and the `values` option of `htmx.ajax()` (copied onto the context) are both applied before this event.
    const explicit = /** @type {{vals?:Record<string,unknown>, values?:Record<string,unknown>}} */ (/** @type {any} */ (ctx));
    const skip = new Set([...Object.keys(explicit.vals ?? {}), ...Object.keys(explicit.values ?? {})]);
    // Reconcile the form's empty-set markers after htmx has collected all hx-include values.
    if (ctx.request.form) _setCheckboxValues(Array.from(ctx.request.form.elements).filter(isSetCheckbox), body, skip);
    const source = ctx.sourceElement;
    const usesQueryParams = /GET|DELETE/.test(ctx.request.method);
    // htmx sends nothing for a GET from a non-control container; otherwise it collects the element and its descendants.
    if (!ctx.request.form && (!usesQueryParams || source.matches('input,select,textarea,fieldset,button'))) {
      _setElementCheckboxValues(source, body, skip, false);
    }
    const include = _hxAttributeValue(source, 'hx-include');
    if (include) {
      for (const el of _htmx.findAll(source, include)) _setElementCheckboxValues(el, body, skip, true);
    }
  });

  // Configure universal 'once' callback for all DOM elements that define that attribute.
  _onLoadRunOnceAttrs(document.body); // Call immediately.
  _htmx.onLoad(_onLoadRunOnceAttrs);

  // Configure each root of swapped-in content, including out-of-band and partial swaps.
  // `htmx:after:swap` is not suitable: its `ctx.target` is the detached old element after an outerHTML swap,
  // and it does not cover out-of-band content.
  // The initial document is not affected, because htmx processes it before `_configurePithy` registers this callback;
  // `_configurePithy` configures it directly instead.
  _htmx.onLoad(_configureLoadedContent);
}


/**
 * Configure the initial document or content that htmx has just processed: set up modal dialogs, tables and the theme select.
 * Every modal dialog closes on a backdrop click or a click within a `data-close-modal` element.
 * Modal dialogs that opt in via the `data-transient-modal` attribute are also shown immediately and removed when closed.
 * Elements with a `data-open-modal` attribute open the dialog with that id when clicked.
 * This is idempotent, because a morph can process retained elements again.
 * @param {Element} root - A root element of the processed content.
 */
function _configureLoadedContent(root) {
  _syncThemeSelect();
  for (const modal of _queryRootAndDescendants(root, 'dialog.modal')) {
    if (!(modal instanceof HTMLDialogElement)) continue;
    if (modal.hasAttribute('data-transient-modal')) {
      _addModalListeners(modal);
      if (!modal.open) {
        modal.showModal();
      }
    } else {
      _addModalClickListener(modal); // Reusable modals stay in the document after closing.
    }
  }
  for (const opener of _queryRootAndDescendants(root, '[data-open-modal]')) {
    opener.addEventListener('click', _openModalOnClick);
    //^ A listener on each opener rather than a delegated one, because modals stop the propagation of clicks within them.
  }

  // Add double-click handlers to table theads in swapped-in content.
  for (const thead of _queryRootAndDescendants(root, 'table thead')) {
    makeElementSelectTableContentsOnDoubleClick(thead);
  }

  _configureCollapsibleTables(root);
}


/**
 * Return `root` if it matches `selector`, followed by its matching descendants.
 * @param {Element} root
 * @param {string} selector
 * @returns {Element[]}
 */
function _queryRootAndDescendants(root, selector) {
  const matches = Array.from(root.querySelectorAll(selector));
  if (root.matches(selector)) matches.unshift(root);
  return matches;
}


/** @type {(keyof HtmxEventMap)[]} */
const _htmxEventsToLog = [
  'htmx:before:request',
  'htmx:before:swap',
];


/**
 * This function performs exactly-once initialization of nodes using the 'once' attribute.
 *
 * @param {Element} rootEl
 * @returns {void}
 */
function _onLoadRunOnceAttrs(rootEl) {
  _runOnceAttr(rootEl);
  for (let el of rootEl.querySelectorAll('[once]')) {
    _runOnceAttr(el);
  }
}


/**
 * Helper function for _onLoadRunOnceAttrs. Performs exactly-once initialization of a node using the 'once' attribute.
 *
 * @param {Element} el
 * @returns {void}
 */
function _runOnceAttr(el) {
  if (el.hasAttribute('once-ran')) { return; }
  let once_src = el.getAttribute('once');
  if (!once_src) { return; }
  let once_fn;
  try { once_fn = Function(once_src).bind(el); }
  catch (exc) {
    let err = `error: 'once' compilation failed for element: ${el}\n  exc: ${exc}`;
    log(err);
    el.setAttribute('once-ran', err);
    return;
  }
  try { once_fn(); }
  catch (exc) {
    let err = `error: 'once' function failed for element: ${el}\n  exc: ${exc}`;
    log(err);
    el.setAttribute('once-ran', err);
    return;
  }
  el.setAttribute('once-ran', '');
}

/**
 * Run a function once from inside a script element, passing the parent of the script element as the sole argument.
 * Usage: `<script>once(() => { ... });</script>`.
 * @param {(el:HTMLElement) => void} fn - The function to run once.
 * This is intended to facilitate running initialization code exactly once from inside a script element,
 * either on document load or when the script is swapped in by htmx.
 * It can be used as a replacement for the 'once' attribute on elements,
 * so that multiple initialization steps can be factored out into library implementations.
 */
function once(fn) {
  let parent_el = reqInstance(document.currentScript?.parentElement, HTMLElement);
  let has_run = false;
  let once_wrapper = () => {
    if (has_run) { return; }
    has_run = true;
    fn(parent_el);
  }
  if (document.readyState === 'complete') {
    once_wrapper();
  } else {
    window.addEventListener('load', once_wrapper);
  }
}


/**
 * Create and insert a style element into the document head.
 * @param {string} title - The title of the style element.
 * @param {string} selectorText - The CSS text to insert into the style element.
 */
function createStyle(title, selectorText) {
  const style = document.createElement('style');
  style.title = title;
  style.innerHTML = selectorText;
  document.head.appendChild(style);
}


/**
 * @template T
 * @param {T} val - A possibly null/undefined value.
 * @returns {NonNullable<T>} - The value, asserting that it is not null or undefined.
 */
function nonopt(val) {
  if (val === null) throw new Error(`Unexpected null value`);
  if (val === undefined) throw new Error(`Unexpected undefined value`);
  return val;
}


/**
 * Require that a value is an instance of a given type.
 * Throws an exception if the value is not an instance of the expected type.
 *
 * @template T The expected type of the value.
 * @param {any} val - The value to check.
 * @param {{ new (): T; prototype: T; }} type - The expected type of the value.
 * @returns {T} - The value, asserting that it is an instance of the expected type.
 */
function reqInstance(val, type) {
  if (val instanceof type) return val;
  throw new Error(`Type mismatch: expected ${type}; received type: ${typeof val}; val: \`${val}\`.`);
}


/**
 * Remove an element from its parent.
 * @param {Element} el - The element to remove.
 */
function removeFromParent(el) {
  const parent = el.parentNode;
  if (parent) { parent.removeChild(el); }
}


/**
 * Find the element with the given id in the document; throws an error if the element is not found.
 * @param {string} id - The id of the element to retrieve.
 * @returns {HTMLElement} - The element with the given id.
 */
function findId(id) {
  const el = document.getElementById(id);
  if (!el) { throw new Error(`Element not found for id: ${id}`); }
  return el;
}


/**
 * Find the element with the given id in the document or return null if not found.
 * @param {string} id - The id of the element to retrieve.
 * @returns {HTMLElement|null} - The element with the given id or null if not found.
 */
function findIdOpt(id) {
  return document.getElementById(id);
}


/**
 * Find the element with the given selector; throws an error if the element is not found.
 * @param {string} selector - The selector of the element to retrieve.
 * @param {Document|Element} root - The element to query.
 * @returns {Element} - The first element with the given selector.
*/
function findSel(selector, root = document) {
  const el = root.querySelector(selector);
  if (!el) { throw new Error(`Element not found for selector: ${selector}; root: ${root}`); }
  return el;
}


/**
 * Find the element with the given selector or return null if not found.
 * @param {string} selector - The selector of the element to retrieve.
 * @param {Document|Element} root - The element to query.
 * @returns {Element|null} - The first element with the given selector or null if not found.
*/
function findSelOpt(selector, root = document) {
  return root.querySelector(selector);
}


/**
 * Find all elements with the given selector.
 * @param {string} selector - The selector of the elements to retrieve.
 * @param {Document|Element} root - The element to query.
 * @returns {NodeListOf<Element>} - The elements with the given selector.
*/
function findSelAll(selector, root = document) {
  return root.querySelectorAll(selector);
}


/**
 * Determine if an element is visible according to its computed style.
 * @param {HTMLElement} element - The element to check.
 * @param {boolean} recursive - Whether to check ancestor elements as well.
 * @param {boolean} computeStyle - Whether to use computed style to determine visibility.
 * @returns {boolean} - True if the element is visible.
 */
function isVisible(element, recursive = false, computeStyle = false) {
  if (element.hidden) { return false; }
  if (computeStyle) {
    const style = getComputedStyle(element);
    if (style.display === 'none' || style.visibility === 'hidden') { return false; }
  }
  if (!recursive || element.parentElement === null) { return true; }
  return isVisible(element.parentElement, true, computeStyle);
}


/**
 * Observe changes to an element that may affect visibility.
 * Note that this function does not directly calculate visibility; it only sets up observation.
 * @param {HTMLElement} element - The element to observe.
 * @param {boolean} recursive - Whether to observe ancestor elements as well.
 * @param {() => void} callback - The callback to invoke when any visibility changes.
 * @returns {MutationObserver} - The created MutationObserver.
*/
function observeVisibility(element, recursive, callback) {
  /* For the recursive mode, we observe each ancestor individually. */
  const observer = new MutationObserver(callback);
  const options = { attributes: true, attributeFilter: ['style', 'class', 'hidden'] };

  if (recursive) {
    /** @type {HTMLElement | null} */
    let el = element;
    while (el && el !== document.documentElement) {
      observer.observe(el, options);
      el = el.parentElement;
    }
  } else {
    observer.observe(element, options);
  }
  return observer;
}


/**
 * Collapse all open <details> elements matching the given selector.
 * @param {string} selector - The selector to match <details> elements.
 */
function collapseAllDetails(selector) {
  for (const element of document.querySelectorAll(selector + ' details[open]')) {
    element.removeAttribute('open');
  }
}


/**
 * Expand all closed <details> elements matching the given selector.
 * @param {string} selector - The selector to match <details> elements.
 */
function expandAllDetails(selector) {
  for (const element of document.querySelectorAll(selector + ' details:not([open])')) {
    element.setAttribute('open', '');
  }
}


/**
 * Configure an element with a date input to submit its form when the user is done editing the date.
 * Usage: `<input type='date' onfocus='makeDateInputReloading(this)'>`.
 * @param {HTMLInputElement} input - A date input element.
 */
function makeDateInputReloading(input) {

  input.onfocus = null; // This handler is a lazy initializer; remove it.

  // There are two ways to change the value of a date input:
  // * By typing into the input.
  // * By clicking on a calendar date.
  // We want to submit the form when the user is done with either of these.
  // The 'change' event takes care of the click case, but fires prematurely for the typing case.

  let valueOnFocus = input.value;
  let isUserTyping = false;

  function submitIfChanged() {
    if (valueOnFocus !== input.value) {
      if (input.form === null) { throw new Error('Input has no form.'); }
      input.form.submit();
    }
  }

  input.addEventListener('focus', (event) => {
    valueOnFocus = input.value;
  });
  input.addEventListener('blur', (event) => {
    submitIfChanged();
  });
  input.addEventListener('change', (event) => {
    if (!isUserTyping) {
      submitIfChanged();
    }
  });
  input.addEventListener('click', (event) => {
    isUserTyping = false;
  });
  input.addEventListener('keydown', (event) => {
    isUserTyping = true;
    if (event.key == 'Enter') {
      input.blur();
    }
  });
}


/**
 * Require at least one checkbox in the container to be selected.
 * @param {HTMLElement} container - A container of checkboxes.
 */
function validateAtLeastOneCheckbox(container) {

  /** @type {NodeListOf<HTMLInputElement>} */
  const checkboxes = container.querySelectorAll('input[type=checkbox]')
  if (checkboxes.length === 0) { throw new Error(`validateAtLeastOneCheckbox: no checkboxes found in container: ${container}`) }

  const desc_singular = container.getAttribute('desc-singular') || 'option'

  /**
   * @param {boolean} ok - Whether to set the validity of all checkboxes to valid.
   */
  function setValidity(ok) {
    log('validateAtLeastOneCheckbox: setValidity:', ok)
    for (const box of checkboxes) {
      box.setCustomValidity(ok ? '' : `Select at least one ${desc_singular}`);
    }
  }

  let any_visible = false
  let any_checked = false
  for (const box of checkboxes) {
    if (!isVisible(box, true)) { /* Ignore invisible checkboxes. */
      continue
    }
    any_visible = true
    any_checked = any_checked || box.checked
  }

  /* If no checkboxes are visible, consider the input valid.
  This is necessary because as of 2026-01, on Safari if a checkbox is hidden via display:none and has a validity message set,
  then the validity message will not display but the form will not submit, so the UI appears broken. */
  if (!any_visible) {
    setValidity(true)
  } else {
    setValidity(any_checked)
  }
}


/**
 * Configures an element with the `validateAtLeastOneCheckbox` handler.
 * Usage: `<div once='makeContainerValidateAtLeastOneCheckbox(this)'>...</div>`.
 * @param {HTMLElement} container - A container of checkboxes.
 */
function makeContainerValidateAtLeastOneCheckbox(container) {
  validateAtLeastOneCheckbox(container); // Call immediately to set initial validity.
  container.addEventListener("change", (event) => {
    // @ts-ignore: ts(2345): Argument of type null is not assignable to parameter of type 'HTMLElement'.
    validateAtLeastOneCheckbox(event.currentTarget)
  });
  observeVisibility(container, true, () => {
    validateAtLeastOneCheckbox(container);
  });
}


const _time12_re = /^(1[012]|[1-9]):([0-5][0-9]) ?([AaPp][Mm])$/;
const _time24_re = /^([01]?[0-9]|2[0-3]):([0-5][0-9])$/;

/**
 * Parse a time string in 12-hour ("4:30AM") or 24-hour ("16:30") format to minutes since midnight.
 * @param {string} s - A time string.
 * @returns {number} - Minutes since midnight.
 */
function parseTimeStr(s) {
  let m12 = _time12_re.exec(s);
  if (m12) {
    const [, hour, minute, suffix] = m12;
    if (hour === undefined || minute === undefined || suffix === undefined) {
      throw new Error(`parseTimeStr: invalid 12-hour time string: ${JSON.stringify(s)}`);
    }
    let h = parseInt(hour);
    const m = parseInt(minute);
    const ampm = suffix.toLowerCase();
    if (ampm === 'am') { if (h === 12) h = 0; }
    else { if (h !== 12) h += 12; }
    return h * 60 + m;
  }
  let m24 = _time24_re.exec(s);
  if (m24) {
    const [, hour, minute] = m24;
    if (hour === undefined || minute === undefined) {
      throw new Error(`parseTimeStr: invalid 24-hour time string: ${JSON.stringify(s)}`);
    }
    return parseInt(hour) * 60 + parseInt(minute);
  }
  throw new Error(`parseTimeStr: invalid time string: ${JSON.stringify(s)}`);
}


/**
 * Validate that the end time select's value is strictly after the start time select's value.
 * Sets a custom validity message on endSel if the constraint is violated.
 * @param {HTMLSelectElement} startSel - The start time select element.
 * @param {HTMLSelectElement} endSel - The end time select element.
 */
function validateTimeRange(startSel, endSel) {
  if (!startSel.value || !endSel.value) {
    endSel.setCustomValidity('');
    return;
  }
  const ok = parseTimeStr(endSel.value) > parseTimeStr(startSel.value);
  endSel.setCustomValidity(ok ? '' : 'End time must be after start time');
}


/**
 * Validate that a date input's value is on or after the start date input's value.
 * Clears the error when endInput is not visible.
 * @param {HTMLInputElement} startInput - The start date input element.
 * @param {HTMLInputElement} endInput - The end date input element.
 */
function validateDateRange(startInput, endInput) {
  if (!isVisible(endInput, true)) {
    endInput.setCustomValidity('');
    return;
  }
  if (!startInput.value || !endInput.value) {
    endInput.setCustomValidity('');
    return;
  }
  const ok = endInput.value >= startInput.value;
  endInput.setCustomValidity(ok ? '' : 'Last date must be on or after the start date');
}


/**
 * Configure start and end date inputs to validate that end is on or after start.
 * Clears the error when endInput is not visible.
 * @param {HTMLInputElement} startInput - The start date input element.
 * @param {HTMLInputElement} endInput - The end date input element.
 */
function makeInputPairValidateDateRange(startInput, endInput) {
  validateDateRange(startInput, endInput);
  startInput.addEventListener('change', () => validateDateRange(startInput, endInput));
  endInput.addEventListener('change', () => validateDateRange(startInput, endInput));
  observeVisibility(endInput, true, () => validateDateRange(startInput, endInput));
}


/**
 * Configure start and end time selects to validate that end is strictly after start.
 * Usage: call with the two select elements; registers change listeners on both.
 * @param {HTMLSelectElement} startSel - The start time select element.
 * @param {HTMLSelectElement} endSel - The end time select element.
 */
function makeSelectPairValidateTimeRange(startSel, endSel) {
  validateTimeRange(startSel, endSel);
  startSel.addEventListener('change', () => validateTimeRange(startSel, endSel));
  endSel.addEventListener('change', () => validateTimeRange(startSel, endSel));
}


/**
 * Register a callback that skips confirmation if the element is not checked.
 * Usage: `<input type='checkbox' hx-confirm='Are you sure?' once='makeElementHtmxConfirmIfChecked(this)'>`.
 * @param {HTMLInputElement} element - A checkbox input element.
 */
function makeElementHtmxConfirmIfChecked(element) {
  _htmx.on(element, 'htmx:confirm', (event) => {
    event.preventDefault(); // Suppress the built-in confirmation dialog; we must call issueRequest or dropRequest ourselves.
    const detail = event.detail;
    // `ctx.confirm` holds the `hx-confirm` message at runtime but is missing from htmx.d.ts.
    const message = /** @type {{confirm:string}} */ (/** @type {unknown} */ (detail.ctx)).confirm;
    if (element.checked && !window.confirm(message)) { /* Cancel and reset the checkbox. */
      element.checked = false;
      detail.dropRequest();
      return;
    }
    detail.issueRequest();
  });
}


/**
 * Configure a table to be collapsible.
 * @param {HTMLElement} table - The table to configure.
 */
function makeTableCollapsible(table, collapsed = false) {
  const caption = table.querySelector('caption');
  if (!caption) {
    throw new Error('makeTableCollapsible: table has no caption.');
  }
  table.classList.add('collapsible');
  if (collapsed) {
    table.classList.add('collapsed');
  }
  caption.addEventListener('click', (event) => {
    event.preventDefault();
    table.classList.toggle('collapsed');
  });
}


/**
 * Make the specified element (or child) select its parent table when double-clicked.
 * @param {Element} element - The element to add the double-click handler to.
 */
function makeElementSelectTableContentsOnDoubleClick(element) {
  if (element.hasAttribute('data-dblclick-select-configured')) { return; } // Idempotent, for swapped/morphed content.
  element.setAttribute('data-dblclick-select-configured', '');
  element.addEventListener('dblclick', (event) => {
    const target = event.currentTarget;
    if (!(target instanceof HTMLElement)) { throw new Error('makeElementSelectTableContentsOnDoubleClick: bad target.'); }
    const table = target.closest('table');
    if (!(table instanceof HTMLTableElement)) {
      throw new Error('makeElementSelectTableContentsOnDoubleClick: non-table target.');
    }
    const range = document.createRange();
    const selection = window.getSelection();
    if (!selection) { throw new Error('No selection available.'); }
    range.selectNodeContents(table);
    selection.removeAllRanges();
    selection.addRange(range);
  });
}


/**
 * Increment the date by one day.
 * @param {Date} date - The date to increment.
 * @returns {Date} - The incremented date.
*/
function nextDate(date) {
  const next = new Date(date);
  next.setDate(next.getDate() + 1);
  return next;
}


/**
 * Decrement the date by one day.
 * @param {Date} date - The date to decrement.
 * @returns {Date} - The decremented date.
 */
function prevDate(date) {
  const prev = new Date(date);
  prev.setDate(prev.getDate() - 1);
  return prev;
}


/**
 * Decrements the date value of the input element's form by one day and submits the form.
 * @param {HTMLInputElement} input - The input element triggering the function.
 */
function decrementDateAndSubmit(input, days = 1) {
  const form = reqInstance(input.closest('form'), HTMLFormElement);
  const date_input = reqInstance(form.querySelector('input[type=date]'), HTMLInputElement);
  const date = nonopt(date_input.valueAsDate);
  date.setUTCDate(date.getUTCDate() - days); // Note: must use UTCDate or else will get hung up on daylight savings transitions.
  date_input.valueAsDate = date;
  form.submit();
}


/**
 * Increments the date value of the input element's form by one day and submits the form.
 * @param {HTMLInputElement} input - The input element triggering the function.
 */
function incrementDateAndSubmit(input, days = 1) {
  const form = reqInstance(input.closest('form'), HTMLFormElement);
  const date_input = reqInstance(form.querySelector('input[type=date]'), HTMLInputElement);
  const date = nonopt(date_input.valueAsDate);
  date.setUTCDate(date.getUTCDate() + days); // Note: must use UTCDate or else will get hung up on daylight savings transitions.
  date_input.valueAsDate = date;
  form.submit();
}


/**
 * Set the date value of the input element's form to today and submit the form.
 * @param {HTMLInputElement} input - The input element triggering the function.
 * @param {string} date: The date to set the input to.
 */
function setDateAndSubmit(input, date) {
  const form = reqInstance(input.closest('form'), HTMLFormElement);
  const date_input = reqInstance(form.querySelector('input[type=date]'), HTMLInputElement);
  date_input.value = date;
  form.submit();
}


/**
 * Close the dialog.modal element closest to the event target, including the target itself.
 * @param {Event} event - The event object.
 * This function can be registered as a click event listener for a child of the modal, e.g. a close button.
  */
function closeClosestModal(event) {
  const target = event.target
  if (!(target instanceof Element)) { throw new Error('closeClosestModal: non-element target.') }
  const modal = target.closest('dialog.modal');
  if (!(modal instanceof HTMLDialogElement)) { throw new Error('No modal found to dismiss.'); }
  event.stopPropagation();
  modal.close();
  removeFromParent(modal);
}


/**
 * Close the dialog.modal element handling this event. Used as a 'click' handler on modal dialogs.
 * @param {Event} event - The event object.
 * The modal closes when the click lands on an element within the modal that has the `data-close-modal` attribute,
 * or on the ::backdrop unless the dialog's `closedby` attribute is `closerequest` or `none`.
 * Clicks elsewhere on the pane are ignored.
  */
function closeTargetModal(event) {
  event.stopPropagation(); // Always stop propagation; clicking on a modal should not affect the non-modal content behind.
  const modal = event.currentTarget;
  if (!(modal instanceof HTMLDialogElement)) { throw new Error('closeTargetModal: non-dialog listener.') }
  const target = event.target;
  if (target === modal) {
    // A backdrop click. Without a `closedby` attribute, pithy modals close on a backdrop click as with `closedby="any"`.
    // Browsers that support the attribute handle the explicit values themselves; this also covers those that do not.
    const closedBy = modal.getAttribute('closedby');
    if (closedBy !== null && closedBy !== 'any') return;
  } else {
    // Because propagation stops here, close buttons are handled by this listener rather than a delegated document listener.
    if (!(target instanceof Element)) return;
    const closer = target.closest('[data-close-modal]');
    if (!closer || !modal.contains(closer)) return;
  }
  modal.close();
}


/**
 * Add the modal 'click' and 'close' listeners to a transient `modal`, so that it is removed when closed.
 * Repeated calls have no effect, because `addEventListener` ignores a listener that is already registered.
 * @param {HTMLDialogElement} modal
 */
function _addModalListeners(modal) {
  _addModalClickListener(modal);
  modal.addEventListener('close', onCloseRemoveTargetModal);
  //^ Removal happens on 'close' because the escape key closes the dialog without a click.
}


/**
 * Add the 'click' listener that closes `modal` on a backdrop click or a click within a `data-close-modal` element.
 * @param {HTMLDialogElement} modal
 */
function _addModalClickListener(modal) {
  // The browser default for a modal dialog without `closedby` ignores backdrop clicks, so pithy implements its own handler.
  modal.addEventListener('click', closeTargetModal);
}


/**
 * Open the modal dialog named by the `data-open-modal` attribute of the element handling this click.
 * @param {Event} event - The event object.
 */
function _openModalOnClick(event) {
  const opener = event.currentTarget;
  if (!(opener instanceof HTMLElement)) { throw new Error('_openModalOnClick: non-element listener.') }
  const id = opener.dataset.openModal;
  const modal = id ? document.getElementById(id) : null;
  if (!(modal instanceof HTMLDialogElement)) { throw new Error(`No modal dialog found with id: ${id}`); }
  if (!modal.open) modal.showModal();
}


/**
 * IF the escape key is pressed, call closeAndRemoveClosestModal;
 * @param {Event} event - The event object.
 * This function is intended to be registered as a keyup event listener.'
 */
function onCloseRemoveTargetModal(event) {
  const target = event.target
  if (!(target instanceof HTMLDialogElement)) { throw new Error('onCloseRemoveTargetModal: non-dialog target.') }
  removeFromParent(target);
}


/**
 * Create a modal dialog.
 * @param {...(string|Node)} contents - The content elements to add to the modal.
 * @returns {HTMLDialogElement} The created modal element.
 * The modal is immediately added to the document body and shown.
 * The modal is closed and removed from its parent when the user clicks on the backdrop.
 */
function createModal(...contents) {
  const modal = document.createElement('dialog');
  modal.className = 'modal';
  _addModalListeners(modal);
  /* In order to distinguish between the visible modal and the dialog::backdrop, we need to add the pane. */
  const pane = document.createElement('div');
  modal.appendChild(pane);
  pane.className = 'pane';
  pane.setAttribute('tabindex', '-1');
  for (const content of contents) {
    let el;
    if (typeof content === 'string') {
      el = document.createTextNode(content);
    } else if (content instanceof Node) {
      el = content;
    } else {
      throw new Error(`createModal: invalid content type: ${typeof content}`);
    }
    pane.appendChild(el);
  }
  return modal;
}


/**
 * Create a modal dialog, insert it into the document body, and show it.
 * @param {...(string|Node)} contents - The content elements to add to the modal.
 * @returns {HTMLDialogElement} The created modal element.
 */
function createAndShowModal(...contents) {
  const modal = createModal(...contents);
  document.body.appendChild(modal);
  modal.showModal();
  return modal;
}
