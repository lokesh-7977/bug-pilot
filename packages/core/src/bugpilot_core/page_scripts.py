"""Read-only JavaScript evaluated in the tested page. Every result is untrusted data."""

# One selector shared by discovery, execution and generated regressions: indices must agree.
CONTROL_SELECTOR = (
    # Switches and lists of component libraries keep a hidden copy for the browser (aria-hidden).
    "input:not([type=submit]):not([type=button]):not([type=reset]):not([type=image])"
    ":not([type=hidden]):not([aria-hidden=true]),select:not([aria-hidden=true]),textarea,"
    "[role=switch]:not(input),[role=checkbox]:not(input),"
    "[role=combobox]:not(input):not(select):not(:has(input)),"
    "button[aria-haspopup=listbox]:not([role=combobox]),"
    "button[aria-haspopup=dialog]:not([role=combobox])"
)
# A button without a type submits its form, unless it is really a switch or a dropdown.
SUBMIT_SELECTOR = (
    "button[type=submit],input[type=submit],input[type=image],"
    "button:not([type]):not([role]):not([aria-haspopup])"
)

_HELPERS = r"""
 const vis = el => {
  if (!el || !el.isConnected) return false;
  const box = el.getBoundingClientRect(), css = getComputedStyle(el);
  return box.width > 0 && box.height > 0 && css.visibility !== 'hidden' && css.display !== 'none';
 };
 const clean = value => (value || '').replace(/\s+/g, ' ').trim();
 const byIds = ids => clean((ids || '').split(/\s+/).filter(Boolean)
  .map(id => document.getElementById(id)?.textContent || '').join(' '));
 const labelText = el => clean(Array.from(el.labels || []).map(label => {
  const copy = label.cloneNode(true);
  copy.querySelectorAll('select,textarea,input,button,datalist').forEach(n => n.remove());
  return copy.textContent;
 }).join(' '));
 const nameOf = el => clean(el.getAttribute('aria-label') || byIds(el.getAttribute('aria-labelledby'))
  || el.innerText || el.textContent || el.title).slice(0, 120);
 const roleOf = el => el.getAttribute('role') || ({SUMMARY: 'summary', BUTTON: 'button', A: 'link'}
  [el.tagName] || el.tagName.toLowerCase());
 const texts = selector => Array.from(document.querySelectorAll(selector)).filter(vis)
  .map(el => clean(el.innerText)).filter(Boolean).slice(0, 20);
"""

# Describes controls, given as pairs of an element and its index under the root they belong to.
_FIELDS = r"""
 const shell = el => !!el.closest('nav,aside,[role=navigation],[data-sidebar],[class*=sidebar i]')
  || (!!el.closest('header,[role=banner]') && !el.closest('main,[role=main],[role=dialog],dialog'));
 // A button that opens a calendar is a field. Other buttons that open something are not.
 const DATE_TEXT = new RegExp(['^(pick|select|choose|enter)( a| the)? ?\\w* ?date', '^dd[ /.-]mm', '^mm[ /.-]dd', '^yyyy',
  '^\\d{1,2}(st|nd|rd|th)?[ /.-](\\d{1,2}|[a-z]{3,9})[ /.,-]+\\d{2,4}$', '^[a-z]{3,9} \\d{1,2}(st|nd|rd|th)?,? \\d{4}$',
  '^\\d{4}-\\d{2}-\\d{2}$'].join('|'), 'i');
 const opensDate = el => el.tagName === 'BUTTON' && el.getAttribute('aria-haspopup') === 'dialog'
  && el.getAttribute('role') !== 'combobox' && DATE_TEXT.test(clean(el.innerText));
 const isField = el => !el.matches('button[aria-haspopup=dialog]:not([role=combobox])') || opensDate(el);
 // Many labels are only text next to their field. Look around, as long as no other field is near.
 const nearLabel = (el, others) => {
  let box = el;
  for (let step = 0; step < 4 && box.parentElement; step++) {
   box = box.parentElement;
   if (/^(FORM|MAIN|BODY|TABLE|TR|DIALOG)$/.test(box.tagName) || box.getAttribute('role') === 'dialog') return '';
   if (others.some(other => other !== el && box.contains(other))) return '';
   const marked = Array.from(box.querySelectorAll('label,legend')).find(item => !item.contains(el) && vis(item));
   const before = marked || Array.from(box.children).find(item => !item.contains(el) && vis(item)
    && el.compareDocumentPosition(item) & Node.DOCUMENT_POSITION_PRECEDING);
   const text = clean(before?.innerText);
   if (text && text.length <= 60 && /[a-z]/i.test(text)) return text;
  }
  return '';
 };
 const describe = pairs => {
  const everyone = pairs.map(([el]) => el);
  const grouped = [], radios = new Map(), all = new Map(pairs.map(([el, i]) => [i, el]));
  pairs.forEach(([el, controlIndex]) => {
   if (el.type === 'radio' && el.name) {
    let group = radios.get(el.name);
    if (!group) {
     group = {el, control_indices: [], options: []};
     radios.set(el.name, group); grouped.push(group);
    }
    group.control_indices.push(controlIndex); group.options.push(el.value);
   } else grouped.push({el, control_indices: [controlIndex], options: null});
  });
  const legendOf = el => clean(el.closest('fieldset')?.querySelector('legend')?.textContent)
   || clean(el.closest('[role=radiogroup]')?.getAttribute('aria-label'));
  const custom = el => !['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName);
  const combo = el => el.tagName !== 'SELECT' && (el.getAttribute('role') === 'combobox'
   || (custom(el) && el.getAttribute('aria-haspopup') === 'listbox'));
  return grouped.map((group, fieldIndex) => {
   const el = group.el;
   return {
    index: fieldIndex, control_indices: group.control_indices,
    label: ((group.options ? legendOf(el) : '') || labelText(el) || clean(el.getAttribute('aria-label')) || byIds(el.getAttribute('aria-labelledby'))
     || nearLabel(el, everyone) || (custom(el) ? nameOf(el) : '') || el.placeholder || el.name || `Field ${fieldIndex}`).trim(),
    kind: group.options ? 'radio' : combo(el) ? 'combobox' : opensDate(el) ? 'datepicker' : custom(el) ? 'toggle' : el.tagName === 'SELECT' ? 'select'
     : el.tagName === 'TEXTAREA' ? 'textarea' : el.type,
    name: el.name || el.id || '', placeholder: el.placeholder || '', autocomplete: el.autocomplete || '',
    required: group.control_indices.some(i => all.get(i).required)
     || el.getAttribute('aria-required') === 'true'
     || /\*\s*$/.test(labelText(el) || nearLabel(el, everyone)),
    current: combo(el) || opensDate(el) ? clean('value' in el && el.tagName === 'INPUT' ? el.value : el.innerText).slice(0, 200) : '',
    min_length: el.minLength ?? -1, max_length: el.maxLength ?? -1,
    min_value: el.min || null, max_value: el.max || null, step: el.step || null,
    accept: el.accept || '', multiple: !!el.multiple,
    visible: vis(el) || Array.from(el.labels || []).some(vis),
    options: group.options || (el.options && !custom(el)
     ? Array.from(el.options).filter(o => o.value && !o.disabled).map(o => o.value) : [])
   };
  });
 };
 // Many applications save without a <form>. Such a part is marked, so that it can be found again.
 const markForms = selector => {
  document.querySelectorAll('[data-bugpilot-form]').forEach(el => el.removeAttribute('data-bugpilot-form'));
  const saves = /^\W*(save|create|submit|register|sign up|update|add)\b/i;
  const writing = /\/(new|create|add|edit|register|sign-?up)(\/|$)/i.test(location.pathname);
 // On any other page: the smallest part around the button that has fields, unless it is a list.
 const nearby = (button, fields) => {
  if (/^\W*add\b/i.test(nameOf(button)) || button.closest('table,[role=row],[role=listitem],li')) return null;
  let box = button.parentElement;
  while (box && !/^(BODY|HTML)$/.test(box.tagName) && !fields.some(el => box.contains(el))) box = box.parentElement;
  return box && !/^(BODY|HTML)$/.test(box.tagName) && !box.querySelector('table,[role=grid],input[type=search]') ? box : null;
 };
  const adds = label => /^\W*add\b/i.test(label);
  const searches = el => el.type === 'search' || /^\W*(search|filter|find)\b/i.test(el.placeholder || el.getAttribute('aria-label') || '');
  const found = [];
  for (const button of document.querySelectorAll('button,[role=button]')) {
   if (button.closest('form') || shell(button) || !vis(button) || !saves.test(nameOf(button))) continue;
   const root = button.closest('[role=dialog],[role=alertdialog],dialog')
    || (writing ? button.closest('main,[role=main]') || document.body
     : nearby(button, Array.from(document.querySelectorAll(selector)).filter(el => vis(el) && !shell(el) && isField(el))));
   if (!root || root.querySelector('form')) continue;
   const fields = Array.from(root.querySelectorAll(selector)).filter(el => vis(el) && !shell(el));
   // A list with a search box and an "Add" button is no form. The button opens one.
   if (fields.every(searches) || (adds(nameOf(button)) && root.querySelector('table,[role=grid],[role=table]'))) continue;
   const same = found.find(item => item.root === root);
   // "Add a line" comes before "Save order". The last button that saves is the one that sends.
   if (same && (adds(same.label) || !adds(nameOf(button)))) { same.label = nameOf(button); continue; }
   if (same || found.some(item => item.root.contains(root) || root.contains(item.root))) continue;
   root.setAttribute('data-bugpilot-form', String(found.length));
   found.push({root, label: nameOf(button)});
  }
  return found;
 };
"""

# Real forms come first and keep their position in the document. Parts without a <form> follow.
UNMARKED = 100
DISCOVER = r"""(controlSelector) => {""" + _HELPERS + _FIELDS + r"""
 const look = (form, index, label) => {
  const native = label === null;
  const pairs = Array.from(form.querySelectorAll(controlSelector)).map((el, i) => [el, i])
   .filter(([el]) => isField(el) && (native || (vis(el) && !shell(el)))).slice(0, 60);
  const controls = pairs.map(([el]) => el);
  const submit = Array.from(form.querySelectorAll(
   'button[type=submit],input[type=submit],button:not([type]):not([role]):not([aria-haspopup])'));
  const shown = submit.find(vis) || submit[0];
  const typed = controls.filter(el => vis(el) && !el.readOnly && (el.tagName === 'TEXTAREA'
   || (el.tagName === 'INPUT' && ['text', 'email', 'tel', 'url'].includes(el.type))));
  return {
   index, text: (form.innerText || '').slice(0, 3000),
   submit_label: label ?? (clean(shown?.value || shown?.textContent) || 'Submit'),
   visible: vis(form) && (controls.length === 0 || controls.some(el =>
    vis(el) || Array.from(el.labels || []).some(vis))),
   prefilled: typed.length > 0 && typed.filter(el => el.value.trim()).length * 2 >= typed.length,
   fields: describe(pairs)
  };
 };
 const marked = markForms(controlSelector);
 return [...Array.from(document.forms).slice(0, 10).map((form, index) => look(form, index, null)),
  ...marked.slice(0, 5).map(({root, label}, index) => look(root, 100 + index, label))];
}"""

# Visible controls that belong to no form, such as filters. Indices count from the whole document.
FREE_FIELDS = r"""(controlSelector) => {""" + _HELPERS + _FIELDS + r"""
 const roots = markForms(controlSelector).map(item => item.root);
 const pairs = Array.from(document.querySelectorAll(controlSelector)).map((el, i) => [el, i])
  .filter(([el]) => vis(el) && isField(el) && !el.disabled && !el.readOnly && !el.closest('form')
   && el.getAttribute('aria-disabled') !== 'true' && !roots.some(root => root.contains(el)));
 const shared = new Map(pairs.map(([el, i]) => [i, shell(el)]));
 return describe(pairs.slice(0, 150)).map(field => ({field, shared: shared.get(field.control_indices[0])}));
}"""

# An embedded same-origin document is explored and audited as a page of its own.
LINKS = """() => [
 ...Array.from(document.querySelectorAll('a[href]')).slice(0, 300).map(a => ({
  href: a.href, download: a.hasAttribute('download'),
  name: (a.getAttribute('aria-label') || a.innerText || a.title || '').replace(/\\s+/g, ' ').trim().slice(0, 120)
 })),
 ...Array.from(document.querySelectorAll('iframe[src]')).slice(0, 10).map(frame => ({
  href: frame.src, download: false, name: ''
 }))
]"""

# The number of a visible link that leads to this address in the same tab. -1 when there is none.
LINK_TO = r"""wanted => {
 const plain = value => { const url = new URL(value, location.href); return url.origin + (url.pathname || '/') + url.search; };
 const links = Array.from(document.querySelectorAll('a[href]'));
 return links.findIndex(link => {
  const box = link.getBoundingClientRect(), css = getComputedStyle(link);
  return plain(link.href) === plain(wanted) && box.width > 0 && box.height > 0
   && css.visibility !== 'hidden' && (!link.target || link.target === '_self');
 });
}"""

# Evaluated on an opened dropdown. Options are often rendered elsewhere in the document.
OPTIONS = r"""control => {""" + _HELPERS + r"""
 const ids = [control.getAttribute('aria-controls'), control.getAttribute('aria-owns')].join(' ');
 const owned = ids.split(/\s+/).filter(Boolean).map(id => document.getElementById(id)).filter(Boolean);
 const read = roots => [...new Set(roots.flatMap(root => Array.from(root.querySelectorAll('[role=option]')))
  .filter(vis).filter(el => el.getAttribute('aria-disabled') !== 'true')
  .map(el => clean(el.innerText)).filter(text => text && text.length <= 200))].slice(0, 50);
 const own = read(owned);
 return own.length ? own : read([document]);
}"""
COMBOBOX_VALUE = r"""el => ('value' in el && el.tagName === 'INPUT' ? el.value : el.innerText || '')
 .replace(/\s+/g, ' ').trim()"""

CONTROLS = r"""() => {""" + _HELPERS + _FIELDS + r"""
 const selector = 'button,[role=button],[role=tab],[role=menuitem],[role=combobox],[aria-haspopup],'
  + '[aria-expanded],summary';
 const counts = new Map();
 return Array.from(document.querySelectorAll(selector)).slice(0, 300).filter(vis).map(el => {
  const role = roleOf(el), name = nameOf(el), key = role + '\u0000' + name;
  const nth = counts.get(key) || 0; counts.set(key, nth + 1);
  const popup = el.getAttribute('aria-haspopup');
  const expanded = el.tagName === 'SUMMARY' ? String(!!el.parentElement?.open)
   : el.getAttribute('aria-expanded');
  const kind = role === 'tab' ? 'tab' : popup === 'dialog' ? 'dialog'
   : popup && popup !== 'false' ? 'menu' : expanded !== null ? 'disclosure' : 'button';
  return {
   role, name, nth, kind, expanded, selected: el.getAttribute('aria-selected'),
   disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true',
   form_field: opensDate(el) || (!!el.closest('form') && (role === 'combobox' || popup === 'listbox')),
   row: !!el.closest('tr,[role=row]') && !el.closest('thead,[role=columnheader]'),
   submits: !!el.form && (el.type === 'submit' || el.type === 'reset'),
   in_form: !!el.closest('form'), shared: shell(el),
   in_dialog: !!el.closest('[role=dialog],[role=alertdialog],dialog')
  };
 });
}"""

PAGE_SUMMARY = r"""() => {""" + _HELPERS + r"""
 const count = selector => Array.from(document.querySelectorAll(selector)).filter(vis).length;
 return {
  title: document.title.slice(0, 200), headings: texts('h1,h2').slice(0, 8),
  iframes: count('iframe'), links: count('a[href]'), buttons: count('button,[role=button]'), forms: document.forms.length,
  tabs: count('[role=tab]'), dialogs: count('[role=dialog],[role=alertdialog],dialog[open]'),
  tables: count('table,[role=grid]'), search: count('input[type=search],[role=search],[role=searchbox]'),
  pagination: count('nav[aria-label*=pagination i],[aria-label*=pagination i],a[rel=next]')
 };
}"""

# Says where the browser is, without anything a person typed and without the records of a list.
PLACE = r"""() => {""" + _HELPERS + r"""
 const interactive = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[role=button],'
  + '[role=tab],[role=menuitem],[role=switch],[role=checkbox],[role=combobox]';
 const open = Array.from(document.querySelectorAll('[role=dialog],[role=alertdialog],dialog[open]')).filter(vis);
 const nameOfDialog = el => clean(byIds(el.getAttribute('aria-labelledby')) || el.getAttribute('aria-label')
  || el.querySelector('h1,h2,h3,[role=heading]')?.innerText || 'Dialog').slice(0, 120);
 const label = el => ['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName)
  ? (clean(el.getAttribute('aria-label')) || labelText(el) || el.placeholder || el.name || '') : nameOf(el);
 return {
  url: location.href, title: document.title, heading: texts('h1')[0] || texts('h2')[0] || '',
  dialogs: open.map(nameOfDialog), tabs: texts('[role=tab][aria-selected=true]'),
  step: clean(Array.from(document.querySelectorAll('[aria-current=step]')).filter(vis)[0]?.innerText),
  controls: Array.from(document.querySelectorAll(interactive)).filter(vis)
   .filter(el => !el.closest('tbody tr,[role=row],[role=listitem],li[data-id]')).slice(0, 150)
   .map(el => [roleOf(el), label(el)])
 };
}"""

STATE = r"""() => {""" + _HELPERS + r"""
 const interactive = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[role=button],'
  + '[role=tab],[role=menuitem],[role=option],[role=switch],[role=checkbox]';
 return {
  path: location.pathname + location.search, title: document.title,
  controls: Array.from(document.querySelectorAll(interactive)).filter(vis).slice(0, 80).map(el => [
   roleOf(el), nameOf(el).slice(0, 60), el.getAttribute('aria-expanded'), el.getAttribute('aria-selected'),
   el.getAttribute('aria-checked') ?? (el.type === 'checkbox' || el.type === 'radio' ? el.checked : null),
   !!el.disabled, 'value' in el && !['BUTTON', 'LI'].includes(el.tagName) ? !!el.value : null
  ]),
  dialogs: texts('[role=dialog],[role=alertdialog],dialog[open]').map(t => t.slice(0, 200)),
  messages: texts('[role=status],[role=alert]'),
  text: clean(document.body?.innerText).slice(0, 4000)
 };
}"""

# Attached to one form just before submission. Native validity alone never proves that a browser
# blocked a submission: novalidate forms and scripts may ignore it, and a form reset after success
# makes required fields invalid again. The captured invalid/submit events distinguish these cases.
PREPARE_SUBMIT = r"""(form, controlSelector) => {""" + _HELPERS + r"""
 const controls = Array.from(form.querySelectorAll(controlSelector));
 const probe = {form, controls, submitted: false, invalid: [], said: [], watcher: null};
 window.__bugpilotProbe?.watcher?.disconnect();
 document.addEventListener('invalid', event => {
  const index = controls.indexOf(event.target);
  if (index >= 0 && !probe.invalid.includes(index)) probe.invalid.push(index);
 }, true);
 document.addEventListener('submit', event => { if (event.target === form) probe.submitted = true; }, true);

 // The part of the page that belongs to one field alone. A new text in it is about that field.
 const homeOf = el => {
  let home = el;
  while (home.parentElement && home.parentElement !== form && form.contains(home.parentElement)
   && !controls.some(other => other !== el && other.name !== (el.name || ' ') && vis(other)
    && home.parentElement.contains(other))) home = home.parentElement;
  return home;
 };
 probe.leaves = root => Array.from(root.querySelectorAll('*')).filter(el => vis(el)
  && !/^(OPTION|SCRIPT|STYLE|TEXTAREA|SELECT)$/.test(el.tagName)
  && Array.from(el.childNodes).some(node => node.nodeType === 3 && node.data.trim()))
  .map(el => ({el, text: clean(el.innerText).slice(0, 300)})).filter(item => item.text);
 probe.homes = controls.map(el => vis(el) ? homeOf(el) : null);
 probe.before = new Set(probe.leaves(form).map(item => item.text));

 // Messages in a corner of the page often disappear before anybody can read them.
 const corner = '[data-sonner-toast],[class*=toast i],[class*=snackbar i],[class*=notistack i],'
  + '.ant-message-notice,.ant-notification-notice,.swal2-popup,[role=status],[role=alert]';
 const floating = el => {
  const known = el.closest(corner);
  if (known && !known.contains(form)) return known;
  for (let part = el; part && part !== document.body; part = part.parentElement) {
   if (part.contains(form)) return null;
   if (getComputedStyle(part).position === 'fixed') {
    const box = part.getBoundingClientRect();
    return box.width * box.height < innerWidth * innerHeight * 0.3
     && !part.querySelector('[role=option],[role=menuitem],[role=grid],[role=listbox],input') ? part : null;
   }
  }
  return null;
 };
 const hear = node => {
  const el = node.nodeType === 1 ? node : node.parentElement;
  if (!el || !el.isConnected || form.contains(el)) return;
  const box = floating(el) || floating(el.querySelector?.(corner) || el);
  const text = box && vis(box) ? clean(box.innerText) : '';
  if (!text || text.length > 300 || !/[a-z]{2}/i.test(text)) return;
  const said = probe.said.find(item => item.text === text);
  const hint = [box, ...box.querySelectorAll('[data-type],[class*=error i],[class*=success i]')].slice(0, 5)
   .map(part => `${part.getAttribute('data-type') || ''} ${part.getAttribute('class') || ''}`).join(' ');
  const kind = /error|destructive|danger/i.test(hint) ? 'error' : /success/i.test(hint) ? 'success' : '';
  if (!said) probe.said.push({text, kind}); else said.kind ||= kind;
 };
 probe.watcher = new MutationObserver(changes => {
  for (const change of changes) {
   if (change.type === 'characterData') hear(change.target);
   else change.addedNodes.forEach(node => { hear(node); setTimeout(() => hear(node), 120); });
  }
 });
 probe.watcher.observe(document.documentElement, {childList: true, subtree: true, characterData: true});
 window.__bugpilotProbe = probe;
}"""

OBSERVE = r"""() => {""" + _HELPERS + r"""
 const probe = window.__bugpilotProbe;
 const controls = probe ? probe.controls : [];
 // Colors may be given in any notation. A canvas turns each into red, green and blue.
 const pen = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
 const red = el => {
  if (!pen) return false;
  pen.clearRect(0, 0, 1, 1); pen.fillStyle = getComputedStyle(el).color; pen.fillRect(0, 0, 1, 1);
  const [r, g, b, a] = pen.getImageData(0, 0, 1, 1).data;
  return a > 60 && r > 120 && r - g > 60 && r - b > 50;
 };
 const words = /\b(required|invalid|must|cannot|can['’]?t|should|at least|at most|exceed|too (short|long|small|large)|already|not (valid|allowed|match)|incorrect|please)\b/i;
 const complains = ({el, text}) => /[a-z]{2}/i.test(text) && text.length <= 200 && (red(el)
  || (words.test(text) && !!el.closest('[class*=error i],[class*=invalid i],[class*=destructive],[class*=danger],[role=alert],[id*=error i],[aria-live]')));
 const problems = [], general = [];
 if (probe && probe.form.isConnected) {
  const seen = new Set();
  controls.forEach((el, index) => {
   const home = probe.homes[index];
   const named = [el.getAttribute('aria-errormessage'), el.getAttribute('aria-invalid') === 'true' ? el.getAttribute('aria-describedby') : '']
    .join(' ').split(/\s+/).filter(Boolean).map(id => document.getElementById(id)).filter(vis)
    .map(item => ({el: item, text: clean(item.innerText)}));
   const around = home && home !== el && home.isConnected
    ? probe.leaves(home).filter(item => !el.contains(item.el) && !probe.before.has(item.text) && complains(item)) : [];
   const found = [...around, ...named.filter(item => complains(item) || !probe.before.has(item.text))].find(item => item.text);
   if (found) { problems.push({index, message: found.text.slice(0, 200)}); seen.add(found.text); }
  });
  for (const item of probe.leaves(probe.form))
   if (!seen.has(item.text) && !probe.before.has(item.text) && complains(item)
    && !controls.some(el => el.contains(item.el))) general.push(item.text.slice(0, 200));
 }
 return {
  url: location.href, title: document.title, text: (document.body?.innerText || '').slice(0, 6000),
  statuses: texts('[role=status]'), alerts: texts('[role=alert]'),
  toasts: probe ? probe.said.slice(0, 10) : [], problems, general: general.slice(0, 5),
  form_open: !!probe && probe.form.isConnected && vis(probe.form),
  probe: probe ? {submitted: probe.submitted, invalid: probe.invalid} : null,
  validity: controls.map((el, index) => ({
   index, valid: !el.isConnected || !el.willValidate || el.validity.valid,
   message: el.isConnected && el.willValidate ? el.validationMessage || '' : '',
   flagged: el.isConnected && el.getAttribute('aria-invalid') === 'true'
  }))
 };
}"""

# The rows of the list on this page. `known` describes a list that was found earlier, so that the
# same one is read again after a search, also when it has one row or none.
RESULTS = r"""(known) => {""" + _HELPERS + _FIELDS + r"""
 const top = Array.from(document.querySelectorAll('[role=dialog],dialog[open]')).filter(vis).pop();
 const root = top || document.querySelector('main,[role=main]') || document.body;
 const sign = el => [el.tagName, el.getAttribute('class') || '', el.getAttribute('role') || ''].join('|');
 const plain = text => clean(text).replace(/[\u2190-\u21ff\u25a0-\u25ff\u2b00-\u2bff]/g, '').trim();
 const lists = [];
 for (const table of root.querySelectorAll('table,[role=table],[role=grid]')) {
  if (!vis(table) || shell(table)) continue;
  const columns = Array.from(table.querySelectorAll('th,[role=columnheader]')).filter(vis).map(el => plain(el.innerText));
  const rows = Array.from(table.querySelectorAll('tr,[role=row]')).filter(vis)
   .filter(row => !row.querySelector('th[scope=col],[role=columnheader]') && !row.closest('thead'));
  lists.push({sign: 'table|' + columns.join('|'), columns, weight: 1000 + rows.length, rows: rows.map(row => ({el: row,
   cells: Array.from(row.querySelectorAll('td,th,[role=gridcell],[role=cell]')).map(cell => plain(cell.innerText))}))});
 }
 if (!lists.length) for (const box of root.querySelectorAll('ul,ol,[role=list],[role=listbox],div,section')) {
  if (!vis(box) || shell(box) || box.querySelector('input,select,textarea')) continue;
  const children = Array.from(box.children).filter(vis).filter(el => clean(el.innerText).length > 2);
  const groups = new Map();
  children.forEach(el => groups.set(sign(el), [...(groups.get(sign(el)) || []), el]));
  const [kind, rows] = [...groups.entries()].sort((a, b) => b[1].length - a[1].length)[0] || ['', []];
  const mine = known && known === sign(box) + '>' + kind;
  if (!mine && (rows.length < 2 || rows.length < children.length * 0.6)) continue;
  lists.push({sign: sign(box) + '>' + kind, columns: [], weight: (box.matches('ul,ol,[role=list]') ? 100 : 0) + rows.length,
   rows: rows.map(row => ({el: row, cells: (row.innerText || '').split('\n').map(plain).filter(Boolean)}))});
 }
 const chosen = known ? lists.find(item => item.sign === known) : lists.sort((a, b) => b.weight - a.weight)[0];
 const none = /\b(no|nothing|not found|none|empty|0 (results|records|items))\b/i;
 const rows = (chosen?.rows || []).filter(row => row.cells.some(Boolean)
  && !(row.cells.length === 1 && (chosen.columns.length > 1 || none.test(row.cells[0]) || /\bcould ?n[o']t\b/i.test(row.cells[0]))));
 const inside = new Set(rows.map(row => row.el));
 const leaves = Array.from(root.querySelectorAll('*')).filter(el => vis(el) && !el.children.length
  && !/^(OPTION|SCRIPT|STYLE)$/.test(el.tagName)).map(el => ({el, text: clean(el.innerText)}))
  .filter(item => item.text && item.text.length < 200 && ![...inside].some(row => row.contains(item.el)));
 return {
  sign: chosen?.sign || '', columns: chosen?.columns || [],
  rows: rows.slice(0, 200).map(row => ({cells: row.cells.slice(0, 30), text: plain(row.el.innerText).slice(0, 600),
   key: row.el.querySelector('a[href]')?.getAttribute('href') || row.el.getAttribute('data-id') || ''})),
  messages: leaves.filter(item => none.test(item.text)).map(item => item.text).slice(0, 5),
  problems: leaves.filter(item => /\b(try again|could ?n[o']t|cannot|failed|offline|unavailable|error|went wrong|problem)\b/i
   .test(item.text)).map(item => item.text).slice(0, 5),
  total: Number((leaves.map(item => item.text.match(/(?:of\s+)?([\d,]+)\s*(?:results?|found|records?|items?|entries)\b/i)).find(Boolean)
   || [])[1]?.replace(/,/g, '') ?? -1),
  text: clean(root.innerText).slice(0, 3000)
 };
}"""

# Days that can be chosen in an opened calendar.
CALENDAR_DAYS = ("[role=grid] button:not([disabled]):not([aria-disabled=true]), "
                 "[role=gridcell]:not([aria-disabled=true]):not(:has(button)), "
                 "button[name=day]:not([disabled])")

# Closed parts of a form that say they are still needed. Their button is marked to be clicked.
CLOSED_PART = r"""(form) => {""" + _HELPERS + r"""
 const opens = /^\W*(add|edit|expand|show|open|fill|complete)\b.{0,25}$/i;
 for (const button of form.querySelectorAll('button,[role=button],summary')) {
  if (!vis(button) || button.disabled || button.type === 'submit' && button.getAttribute('type')
   || button.hasAttribute('data-bugpilot-opened')) continue;
  const closed = button.getAttribute('aria-expanded') === 'false';
  if (!closed && !opens.test(nameOf(button))) continue;
  let box = button;
  for (let step = 0; step < 4 && box.parentElement && box.parentElement !== form; step++) {
   box = box.parentElement;
   if (clean(box.innerText).length > 400) break;
   if (/\b(required|incomplete|not yet|missing|needs attention)\b/i.test(box.innerText)) {
    button.setAttribute('data-bugpilot-opened', '');
    return nameOf(button) || 'part';
   }
  }
 }
 return '';
}"""

OVERFLOW = r"""() => {""" + _HELPERS + r"""
 const root = document.documentElement, width = root.clientWidth;
 const excess = Math.max(root.scrollWidth, document.body?.scrollWidth || 0) - width;
 if (excess <= 1 || ['hidden', 'clip'].includes(getComputedStyle(root).overflowX)
  || ['hidden', 'clip'].includes(getComputedStyle(document.body).overflowX)) return {excess: 0, offenders: []};
 const describe = el => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '')
  + (typeof el.className === 'string' && el.className ? '.' + el.className.trim().split(/\s+/)[0] : '');
 return {excess: Math.round(excess), width, offenders: Array.from(document.body.querySelectorAll('*'))
  .filter(vis).filter(el => el.getBoundingClientRect().right > width + 1).slice(0, 5).map(describe)};
}"""

SIGN_IN_SIGNS = r"""() => {""" + _HELPERS + r"""
 const word = /^\W*(log ?in|log ?on|sign ?in|sign ?on)\b.{0,20}$/i;
 return {
  title: document.title.slice(0, 200), headings: texts('h1,h2,h3').slice(0, 5).join(' '),
  password: Array.from(document.querySelectorAll('input[type=password]')).some(vis),
  link: Array.from(document.querySelectorAll('a[href],button,[role=button]')).filter(vis).some(el => word.test(nameOf(el)))
 };
}"""

# empty: a visitor sees nothing. thin: hardly more than a loading sign.
CONTENT = r"""() => {""" + _HELPERS + r"""
 if (!document.body) return 'empty';
 const text = clean(document.body.innerText);
 if (text.length >= 40 || Array.from(document.querySelectorAll('a[href],button,input,select,textarea')).some(vis))
  return 'ready';
 return text || Array.from(document.querySelectorAll('img,svg,canvas,video,iframe')).some(vis) ? 'thin' : 'empty';
}"""

# Answers as soon as the page has nothing left to work on, for example after it became usable.
IDLE = """() => new Promise(done => requestIdleCallback(() => done(true), {timeout: 1000}))"""

LOADING = r"""() => {""" + _HELPERS + r"""
 return Array.from(document.querySelectorAll('[aria-busy=true],[role=progressbar],[role=status],p,div,span'))
  .filter(vis).filter(el => el.getAttribute('aria-busy') === 'true'
   || (el.children.length === 0 && /^(loading|please wait)\b.{0,40}$/i.test(clean(el.textContent))))
  .slice(0, 5).map(el => clean(el.innerText).slice(0, 80) || el.tagName.toLowerCase() + '[aria-busy]');
}"""

AXE_RUN = r"""async (tags) => {
 const result = await axe.run(document, {
  runOnly: {type: 'tag', values: tags}, resultTypes: ['violations'], iframes: false
 });
 return {version: axe.version, violations: result.violations.slice(0, 30).map(rule => ({
  id: rule.id, impact: rule.impact, help: rule.help, help_url: rule.helpUrl, count: rule.nodes.length,
  nodes: rule.nodes.slice(0, 5).map(node => ({
   target: node.target.flat().join(' ').slice(0, 200), summary: [...node.any, ...node.all, ...node.none].slice(0, 3)
    .map(check => check.message.trim().replace(/\.?$/, '.')).join(' ').slice(0, 300)
  }))
 }))};
}"""

# Elements a saved test can act on, in page order.
CANDIDATES = (
    "a[href], button, input:not([type=hidden]), select, textarea, summary, [role=button], "
    "[role=link], [role=tab], [role=menuitem], [role=checkbox], [role=radio], [role=switch], "
    "[role=combobox], [role=option], [role=textbox], [contenteditable=true]"
)

DESCRIBE_ELEMENT = """(el) => {
  const clean = (value, size = 200) => (value || '').replace(/\\s+/g, ' ').trim().slice(0, size);
  const tag = el.tagName.toLowerCase();
  const type = tag === 'input' ? (el.getAttribute('type') || 'text').toLowerCase() : '';
  const implied = {a: 'link', button: 'button', select: 'combobox', textarea: 'textbox'}[tag]
    || {checkbox: 'checkbox', radio: 'radio', submit: 'button', button: 'button', reset: 'button',
        number: 'spinbutton', search: 'searchbox', range: 'slider', text: 'textbox',
        email: 'textbox', tel: 'textbox', url: 'textbox'}[type] || '';
  const labelled = clean((el.getAttribute('aria-labelledby') || '').split(/\\s+/).filter(Boolean)
    .map((id) => document.getElementById(id)?.innerText || '').join(' '));
  const label = clean(Array.from(el.labels || []).map((item) => {
    const copy = item.cloneNode(true);
    copy.querySelectorAll('input, select, textarea').forEach((child) => child.remove());
    return copy.textContent;
  }).join(' ')) || clean(el.getAttribute('aria-label')) || labelled;
  const field = ['input', 'select', 'textarea'].includes(tag);
  const own = field ? (['submit', 'button', 'reset'].includes(type) ? clean(el.value) : '')
    : clean(el.innerText);
  const around = el.closest('form, dialog, [role=dialog], nav, section, main, header, footer');
  const box = el.getBoundingClientRect();
  const style = getComputedStyle(el);
  return {
    tag, type, role: el.getAttribute('role') || implied,
    name: clean(el.getAttribute('aria-label')) || labelled || label || own
      || clean(el.getAttribute('title')) || clean(el.getAttribute('placeholder')),
    label: field ? label : '', placeholder: clean(el.getAttribute('placeholder')),
    test_id: el.getAttribute('data-testid') || '', id: el.id || '',
    field_name: el.getAttribute('name') || '', text: own,
    classes: Array.from(el.classList).slice(0, 30),
    container: around ? clean(around.getAttribute('aria-label')
      || around.querySelector('h1, h2, h3, legend')?.innerText || around.tagName, 100) : '',
    visible: box.width > 0 && box.height > 0 && style.visibility !== 'hidden',
  };
}"""

# What the browser measured while the page loaded. Other sites hide their sizes, so the amount of
# data is a lower limit.
# Pages also move, and draw their largest part, shortly after they have loaded.
PERFORMANCE = r"""async () => {
 const loaded = performance.getEntriesByType('navigation')[0]?.loadEventEnd || 0;
 await new Promise(done => setTimeout(done, Math.max(0, loaded + 1000 - performance.now())));
 const read = (type) => new Promise((done) => {
  const all = [];
  let observer;
  try {
   observer = new PerformanceObserver((list) => all.push(...list.getEntries()));
   observer.observe({type, buffered: true});
  } catch { return done([]); }
  setTimeout(() => { all.push(...observer.takeRecords()); observer.disconnect(); done(all); }, 150);
 });
 const name = (node) => !node || !node.tagName ? '' : node.tagName.toLowerCase()
  + (node.id ? '#' + node.id : Array.from(node.classList || []).slice(0, 2).map(c => '.' + c).join(''));
 const [paints, shifts] = await Promise.all([read('largest-contentful-paint'), read('layout-shift')]);
 // The largest group of movements: at most one second apart and five seconds long.
 let worst = 0, sum = 0, start = 0, last = -Infinity, moved = '', biggest = 0;
 for (const item of shifts) {
  if (item.hadRecentInput) continue;
  if (item.startTime - last > 1000 || item.startTime - start > 5000) { sum = 0; start = item.startTime; }
  sum += item.value; last = item.startTime; worst = Math.max(worst, sum);
  if (item.value > biggest) {
   biggest = item.value;
   moved = name((item.sources || [])[0]?.node);
  }
 }
 const page = performance.getEntriesByType('navigation')[0];
 const parts = performance.getEntriesByType('resource');
 const paint = paints[paints.length - 1];
 const round = (value) => Math.max(0, Math.round(value || 0));
 return {
  largest_paint_ms: paint ? round(paint.startTime) : null, largest_element: name(paint?.element),
  layout_shift: Math.round(worst * 1000) / 1000, moved_element: moved,
  first_byte_ms: round(page?.responseStart), loaded_ms: round(page?.loadEventEnd),
  requests: parts.length + 1,
  bytes: round(parts.reduce((all, item) => all + (item.transferSize || 0), page?.transferSize || 0)),
  slowest: parts.map((item) => ({url: item.name, ms: round(item.duration), type: item.initiatorType}))
   .sort((a, b) => b.ms - a.ms).slice(0, 10),
 };
}"""

# Tells people who watch the run where BugPilot points, clicks and types. It runs in a world of its
# own: the page can neither see it nor call it, and nothing is added to the page. What is typed is
# never included, only the name of the field.
HANDS = r"""(() => {
 if (window !== window.top) return;
 const clean = text => (text || '').replace(/\s+/g, ' ').trim().slice(0, 60);
 const nameOf = el => {
  const part = el.closest?.('button,a,summary,label,input,select,textarea,[role]') || el;
  return clean(part.getAttribute?.('aria-label')) || clean(part.labels?.[0]?.innerText)
   || clean(part.placeholder)
   || (part.matches?.('button,a,summary,label,[role]:not([role=dialog],[role=main])')
    ? clean(part.innerText) : '');
 };
 const tell = (kind, x, y, el) => bugpilotHand(JSON.stringify({
  kind, x: x / innerWidth, y: y / innerHeight, label: nameOf(el)}));
 addEventListener('mousemove', event => event.isTrusted
  && tell('move', event.clientX, event.clientY, event.target), true);
 addEventListener('mousedown', event => event.isTrusted
  && tell('click', event.clientX, event.clientY, event.target), true);
 addEventListener('input', ({target}) => {
  if (!target?.getBoundingClientRect || /^(checkbox|radio|button)$/.test(target.type)) return;
  const box = target.getBoundingClientRect();
  tell('type', box.x + box.width / 2, box.y + box.height / 2, target);
 }, true);
})()"""
