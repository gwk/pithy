// Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

/*
 * dbview.js implements the query form behavior of `pithy.web.dbview.DbView`.
 * Load it on any page that renders a DbView; it requires dbview.css and has no other dependencies.
 *
 * The listeners are delegated from the document to forms with the `dbview-query` class.
 * The markup therefore needs no inline handlers, which a strict Content-Security-Policy would block,
 * and the script works whether it loads before or after the view is rendered.
 */

'use strict';

(() => {

  /** @param {unknown} form @returns {form is HTMLFormElement} */
  const isQueryForm = form => form instanceof HTMLFormElement && form.classList.contains('dbview-query');

  /** The text input named `name`. @param {HTMLFormElement} form @param {string} name @returns {HTMLInputElement} */
  const field = (form, name) => /** @type {HTMLInputElement} */ (form.elements.namedItem(name));

  /** The value of the checked mode radio button. @param {HTMLFormElement} form */
  const mode = form => /** @type {RadioNodeList} */ (form.elements.namedItem('mode')).value;

  /** @param {HTMLFormElement} form */
  const clearColumns = form => /** @type {HTMLElement} */ (form.querySelector('#columns')).replaceChildren();

  /**
   * The target of an input or change event, typed as a form control.
   * Other targets have no `form` property, so the `isQueryForm` check that follows rejects them.
   * @param {Event} event
   */
  const control = event => /** @type {HTMLInputElement|HTMLSelectElement} */ (event.target);


  // In Count mode, an order that equals the generated group order is implied, so it is omitted from the submitted URL.
  // The listener captures because it is attached to the document and formdata is dispatched at the form.
  document.addEventListener('formdata', event => {
    const form = event.target;
    if (!isQueryForm(form)) return;
    const order = field(form, 'order_by');
    if (mode(form) === 'count' && order.value === order.dataset.groupOrder) event.formData.delete('order_by');
    if (mode(form) !== 'count' || !event.formData.get('visualize')) event.formData.delete('visualize');
  }, true);


  document.addEventListener('input', event => {
    const el = control(event);
    const form = el.form;
    if (!isQueryForm(form)) return;
    if (el.name !== 'offset' && el.name !== 'visualize') field(form, 'offset').value = '0'; // Query edits restart paging.
    if (el.name === 'custom' || el.closest('#columns')) updateGroupOrder(form);
  });


  // Changing the table or mode submits immediately.
  // The column checkboxes are removed first, because their names belong to the previous table or mode.
  document.addEventListener('change', event => {
    const el = control(event);
    const form = el.form;
    if (!isQueryForm(form)) return;
    if (el.name === 'table') {
      el.querySelector('.schema')?.remove();
      //^ The schema prefix belongs to the previous selection, so it is removed before the submission reloads the page.
      clearColumns(form);
      for (const input of form.querySelectorAll('input')) {
        if (input.classList.contains('clear-on-table-change')) input.value = input.dataset.default ?? '';
      }
      form.submit();
    } else if (el.name === 'mode') {
      clearColumns(form);
      field(form, 'order_by').value = '';
      form.submit();
    }
  });


  // The All and None buttons set every column checkbox, dispatching input events so that the group order follows.
  document.addEventListener('click', event => {
    const el = event.target;
    if (!(el instanceof HTMLInputElement) || !el.dataset.check) return;
    const form = el.form;
    if (!isQueryForm(form)) return;
    const checked = el.dataset.check === 'all';
    for (const checkbox of form.querySelectorAll('input')) {
      if (checkbox.type !== 'checkbox' || !checkbox.closest('.en-col')) continue;
      if (checkbox.checked === checked) continue;
      checkbox.checked = checked;
      checkbox.dispatchEvent(new Event('input', { bubbles: true }));
    }
  });


  /**
   * In Count mode, keep the order field in step with the group keys, unless the user has edited it.
   * The keys are the checked columns followed by the custom columns, which are referenced by result position.
   * @param {HTMLFormElement} form
   */
  function updateGroupOrder(form) {
    if (mode(form) !== 'count') return;
    const order = field(form, 'order_by');
    const custom = field(form, 'custom');
    const checked = Array.from(form.querySelectorAll('input')).filter(el => el.dataset.groupKey !== undefined && el.checked);
    /** @type {(string|number|undefined)[]} */
    const keys = checked.map(el => el.dataset.groupKey);
    const width = checked.reduce((n, el) => n + Number(el.dataset.width), 0);
    if (custom.value === custom.defaultValue) {
      for (let i = 0; i !== Number(custom.dataset.numCols); i++) keys.push(width + i + 1);
    }
    const next = keys.length || custom.value.trim() ? [order.dataset.countOrder, ...keys].join(', ') : '';
    if (!order.value || order.value === order.dataset.groupOrder) order.value = next;
    order.dataset.groupOrder = next;
  }

})();
