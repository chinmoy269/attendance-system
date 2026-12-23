const menuButton = document.querySelector('#menu-toggle');
if (menuButton) {
  const bar = menuButton.closest('.topbar');
  const mobile = window.matchMedia('(max-width: 1160px)');
  const setMenu = (open) => {
    menuButton.setAttribute('aria-expanded', String(open));
    menuButton.querySelector('path').setAttribute('d', open ? 'M5 5l14 14M5 19 19 5' : 'M3 6h18M3 12h18M3 18h18');
    menuButton.querySelector('span').textContent = open ? 'Close' : 'Menu';
  };
  bar.classList.add('collapsible');
  menuButton.addEventListener('click', () => setMenu(menuButton.getAttribute('aria-expanded') !== 'true'));
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && menuButton.getAttribute('aria-expanded') === 'true') {
      setMenu(false);
      menuButton.focus();
    }
  });
  document.addEventListener('click', event => {
    if (!bar.contains(event.target)) setMenu(false);
  });
  bar.addEventListener('focusout', event => {
    if (event.relatedTarget && !bar.contains(event.relatedTarget)) setMenu(false);
  });
  mobile.addEventListener('change', () => setMenu(false));
  window.addEventListener('pageshow', () => setMenu(false));
}

for (const field of document.querySelectorAll('[data-filter-submit]')) {
  field.addEventListener('change', () => {
    const {department, status} = field.form.elements;
    if (status?.value === 'unassigned') {
      if (field === department) status.value = '';
      else department.value = '';
    }
    field.form.requestSubmit();
  });
}

// Keep destructive action confirmations compatible with the portal's script policy.
document.addEventListener('submit', event => {
  const prompt = event.submitter?.dataset.confirm || event.target.dataset.confirm;
  if (prompt && !window.confirm(prompt)) event.preventDefault();
});

// Reuse each column's visible heading as its label when rows stack on small screens.
for (const table of document.querySelectorAll('.scroll table')) {
  if (!table.tHead) continue;
  const labels = [...table.tHead.rows[0].cells].map(cell =>
    [...cell.childNodes].map(node => node.textContent.trim()).filter(Boolean).join(' · '));
  for (const body of table.tBodies) {
    for (const row of body.rows) {
      for (const cell of row.cells) {
        if (cell.tagName === 'TD' && cell.colSpan === 1) cell.dataset.label = labels[cell.cellIndex];
      }
    }
  }
  table.classList.add('labelled');
}
// Enhance password fields while keeping the original input and its autofill settings.
for (const input of document.querySelectorAll('input[type="password"]')) {
  const wrapper = document.createElement('span');
  wrapper.className = 'password-field';
  input.before(wrapper);
  wrapper.append(input);
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'password-toggle';
  toggle.setAttribute('aria-label', 'Show password');
  toggle.setAttribute('aria-pressed', 'false');
  toggle.innerHTML = '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
  toggle.addEventListener('click', () => {
    const visible = input.type === 'password';
    const start = input.selectionStart, end = input.selectionEnd;
    input.type = visible ? 'text' : 'password';
    if (start !== null && end !== null) input.setSelectionRange(start, end);
    toggle.setAttribute('aria-label', visible ? 'Hide password' : 'Show password');
    toggle.setAttribute('aria-pressed', String(visible));
    wrapper.classList.toggle('password-visible', visible);
  });
  wrapper.append(toggle);
  input.form?.addEventListener('reset', () => {
    input.type = 'password';
    toggle.setAttribute('aria-label', 'Show password');
    toggle.setAttribute('aria-pressed', 'false');
    wrapper.classList.remove('password-visible');
  });
}

