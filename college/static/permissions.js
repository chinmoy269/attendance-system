// Choices are browser preferences only. The server checks each form independently.
for (const box of document.querySelectorAll('input[data-choice]')) {
  const token = document.querySelector('[name=csrfmiddlewaretoken]');
  const link = box.dataset.choice === 'maps' ? box.closest('label').nextElementSibling : null;
  let pending = Promise.resolve();
  function updateLink() {
    if (!link) return;
    if (box.checked && link.dataset.href) link.href = link.dataset.href;
    else link.removeAttribute('href');
    link.setAttribute('aria-disabled', String(!link.hasAttribute('href')));
  }
  box.checked = false;
  updateLink();
  box.addEventListener('change', () => {
    updateLink();
    const body = new URLSearchParams({key: box.dataset.choice, value: box.checked ? 'yes' : 'no',
      csrfmiddlewaretoken: token.value});
    // Order rapid changes so a delayed check cannot replace a later withdrawal.
    pending = pending.then(() => fetch('/privacy/choice/', {
      method:'POST', body, keepalive:true, credentials:'same-origin'
    })).catch(() => { /* The form also records its choices on submission. */ });
  });
  window.addEventListener('pageshow', event => {
    if (event.persisted) {
      box.checked = false;
      updateLink();
    }
  });
}
