// Each section option carries the actual course, batch and semester relationship.
for (const section of document.querySelectorAll('select[data-academic="section"]')) {
  const form = section.form;
  const keys = ['department', 'course', 'batch', 'semester'];
  const groups = [...section.options].filter(o => o.value);
  const subject = form.querySelector('[data-academic="subject"]');
  const subjects = subject ? [...subject.options].filter(o => o.value) : [];
  const choices = Object.fromEntries(keys.map(key => [key, [...form.elements[key].options].slice(1)]));
  function replace(field, options) {
    const previous = field.value;
    field.replaceChildren(field.options[0], ...options);
    field.value = options.some(o => o.value === previous) ? previous : '';
  }
  function refresh(changed) {
    let remaining = groups;
    for (const key of keys) {
      const field = form.elements[key];
      if (changed && keys.indexOf(key) > keys.indexOf(changed)) field.value = '';
      const possible = new Set(remaining.map(o => o.dataset[key]));
      replace(field, choices[key].filter(o => possible.has(o.value)));
      if (field.value) remaining = remaining.filter(o => o.dataset[key] === field.value);
    }
    if (changed) section.value = '';
    const specific = new Set(remaining.map(o => [o.dataset.course,o.dataset.batch,o.dataset.semester].join('/'))).size === 1;
    for (const o of remaining) {
      o.dataset.full ||= o.textContent;
      o.textContent = specific ? 'Section ' + o.dataset.letter : o.dataset.full;
    }
    replace(section, remaining);
    if (subject) {
      const relevant = section.value ? [section.selectedOptions[0]] : remaining;
      const pairs = new Set(relevant.map(o => o.dataset.course + '/' + o.dataset.semester));
      replace(subject, subjects.filter(o => pairs.has(o.dataset.course + '/' + o.dataset.semester)));
    }
  }
  for (const key of keys) form.elements[key].addEventListener('change', () => refresh(key));
  function sync() {
    if (section.value && (form.method === 'post' || !keys.some(key => form.elements[key].value))) {
      for (const key of keys) form.elements[key].value = section.selectedOptions[0].dataset[key];
    }
    refresh();
  }
  section.addEventListener('change', sync);
  sync();
}
