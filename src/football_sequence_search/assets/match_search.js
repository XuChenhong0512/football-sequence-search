const RESULT_LIMIT = 12;
const SEPARATORS = new Set(['v', 'vs', 'versus']);

function tokens(value) {
  return value.normalize('NFKD').replace(/\p{Mark}/gu, '').toLowerCase()
    .match(/[\p{Letter}\p{Number}]+/gu) || [];
}

export function indexMatches(matches) {
  return matches.map(match => ({
    match, terms: [...new Set(tokens(`${match.label} ${match.details} ${match.search_text}`))],
  }));
}

export function searchMatches(index, query) {
  const queryTerms = [...new Set(tokens(query).filter(term => !SEPARATORS.has(term)))];
  const matches = [];
  for (const {match, terms} of index) {
    let exact = 0;
    let matched = 0;
    for (const queryTerm of queryTerms) {
      if (terms.includes(queryTerm)) {
        exact += 1;
        matched += 1;
      } else if (terms.some(term => term.startsWith(queryTerm))) {
        matched += 1;
      }
    }
    if (matched === queryTerms.length) matches.push({match, exact});
  }
  return matches.sort((left, right) => right.exact - left.exact).map(entry => entry.match);
}

export default function mountMatchSearch({parentElement, data, setTriggerValue}) {
  const root = parentElement.querySelector('[data-match-picker]');
  const input = root.querySelector('input');
  const toggle = root.querySelector('[data-match-toggle]');
  const selectedText = root.querySelector('[data-match-selected]');
  const menu = root.querySelector('[data-match-menu]');
  const list = menu.querySelector('[role="listbox"]');
  const status = menu.querySelector('[data-match-count]');
  const index = indexMatches(data.matches);
  const controller = new AbortController();
  const listen = {signal: controller.signal};
  let selected = data.matches.find(match => match.id === data.selected_id);
  let visibleMatches = [];
  let activeIndex = -1;

  function setActive(nextIndex, scroll = false) {
    activeIndex = nextIndex;
    const options = Array.from(list.children);
    options.forEach((option, index) => option.setAttribute('aria-selected', String(index === nextIndex)));
    const option = options[nextIndex];
    if (option) {
      input.setAttribute('aria-activedescendant', option.id);
      if (scroll) option.scrollIntoView({block: 'nearest'});
    } else {
      input.removeAttribute('aria-activedescendant');
    }
  }

  function close() {
    menu.hidden = true;
    toggle.removeAttribute('data-open');
    toggle.setAttribute('aria-label', 'Show matches');
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
    input.value = selected?.label || '';
    selectedText.textContent = selected?.details || '';
  }

  function choose(match) {
    const changed = match.id !== selected?.id;
    selected = match;
    close();
    if (changed) setTriggerValue('select_match', match.id);
  }

  function render() {
    const matches = searchMatches(index, input.value);
    visibleMatches = matches.slice(0, RESULT_LIMIT);
    const options = visibleMatches.map((match, index) => {
      const option = root.ownerDocument.createElement('li');
      option.id = `${list.id}-option-${index}`;
      option.dataset.matchOption = String(index);
      option.setAttribute('role', 'option');
      const label = root.ownerDocument.createElement('span');
      const details = root.ownerDocument.createElement('span');
      label.className = 'match-option-label';
      details.className = 'match-option-details';
      label.textContent = match.label;
      details.textContent = match.details;
      option.append(label, details);
      return option;
    });
    list.replaceChildren(...options);
    list.scrollTop = 0;
    status.textContent = matches.length === 0
      ? 'No matches found. Try another team, year or stage.'
      : matches.length > RESULT_LIMIT ? `Showing ${RESULT_LIMIT} of ${matches.length} matches.` : '';
    setActive(input.value.trim() && options.length ? 0 : -1);
  }

  function open(clearInput = true) {
    if (!menu.hidden) return;
    menu.hidden = false;
    toggle.setAttribute('data-open', '');
    toggle.setAttribute('aria-label', 'Close match search');
    input.setAttribute('aria-expanded', 'true');
    if (clearInput) input.value = '';
    selectedText.textContent = selected ? `Selected: ${selected.label} · ${selected.details}` : '';
    render();
  }

  input.addEventListener('focus', () => open(), listen);
  input.addEventListener('click', () => open(), listen);
  input.addEventListener('input', () => {
    if (menu.hidden) open(false);
    else render();
  }, listen);
  input.addEventListener('blur', close, listen);
  toggle.addEventListener('mousedown', event => event.preventDefault(), listen);
  list.addEventListener('mousedown', event => event.preventDefault(), listen);
  list.addEventListener('click', event => {
    const option = event.target.closest('[data-match-option]');
    if (option) choose(visibleMatches[Number(option.dataset.matchOption)]);
  }, listen);
  toggle.addEventListener('click', () => {
    if (menu.hidden) {
      input.focus();
      open();
    } else {
      close();
      input.select();
    }
  }, listen);
  input.addEventListener('keydown', event => {
    if (event.isComposing) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      open();
      if (visibleMatches.length === 0) return;
      const last = visibleMatches.length - 1;
      const next = event.key === 'ArrowDown'
        ? Math.min(activeIndex + 1, last)
        : activeIndex < 0 ? last : Math.max(activeIndex - 1, 0);
      setActive(next, true);
    } else if (event.key === 'Enter' && !menu.hidden) {
      event.preventDefault();
      if (activeIndex >= 0) choose(visibleMatches[activeIndex]);
    } else if (event.key === 'Escape' && !menu.hidden) {
      event.preventDefault();
      close();
      input.select();
    }
  }, listen);

  close();
  return () => controller.abort();
}
