import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';

const path = new URL('../../src/football_sequence_search/assets/match_search.js', import.meta.url);
const source = await readFile(path, 'utf8');
const { default: mountMatchSearch, indexMatches, searchMatches } = await import(
  'data:text/javascript;base64,' + Buffer.from(source).toString('base64')
);

const portugalSpain = {
  id: 7576,
  label: 'Portugal vs Spain · 15 Jun 2018',
  details: 'FIFA World Cup 2018 · Group Stage',
  search_text: 'POR ESP',
};
const ivoryCoast = {
  id: 42,
  label: 'Côte d’Ivoire vs Japan · 14 Jun 2018',
  details: 'FIFA World Cup 2018 · Group Stage',
  search_text: 'Ivory Coast',
};
const europeanFinal = {
  id: 100,
  label: 'Italy vs England · 11 Jul 2021',
  details: 'UEFA Euro 2020 · Final',
  search_text: 'European Championship',
};

test('Searches the whole index with partial words, punctuation and reversed teams', () => {
  const otherMatches = Array.from({length: 248}, (_, id) => ({
    id, label: 'France vs Germany', details: 'World Cup 2018', search_text: '',
  }));
  const index = indexMatches([...otherMatches, portugalSpain]);
  for (const query of ['2018 Portugal Spain', '2018 Spain vs Portugal', 'world cup 2018 por spa', '2018 POR ESP']) {
    assert.deepEqual(searchMatches(index, query).map(match => match.id), [7576]);
  }
});

test('Searches accents, stage, season year and actual date', () => {
  const index = indexMatches([europeanFinal, ivoryCoast, portugalSpain]);
  assert.deepEqual(searchMatches(index, 'cote ivoire 2018'), [ivoryCoast]);
  assert.deepEqual(searchMatches(index, '2020 euro final'), [europeanFinal]);
  assert.deepEqual(searchMatches(index, '2021 11 Jul England'), [europeanFinal]);
  assert.deepEqual(searchMatches(index, '2016 Portugal Spain'), []);
});

test('Ranks exact tokens first and preserves catalog order for ties', () => {
  const other = {...portugalSpain, id: 105, label: 'Portana vs Spain · 20 Jun 2018', search_text: ''};
  const index = indexMatches([other, portugalSpain, ivoryCoast]);
  assert.deepEqual(searchMatches(index, 'por 2018'), [portugalSpain, other]);
  assert.deepEqual(searchMatches(index, '2018'), [other, portugalSpain, ivoryCoast]);
});

class Element extends EventTarget {
  attributes = new Map();
  children = [];
  dataset = {};
  elements = new Map();
  value = '';

  querySelector(selector) { return this.elements.get(selector); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  setAttribute(name, value) { this.attributes.set(name, value); }
  removeAttribute(name) { this.attributes.delete(name); }
  scrollIntoView() {}
  select() {}
}

function mountPicker() {
  const parentElement = new Element();
  const root = new Element();
  const input = new Element();
  const list = new Element();
  const menu = new Element();
  list.id = 'match-search-list';
  root.ownerDocument = {createElement: () => new Element()};
  parentElement.elements.set('[data-match-picker]', root);
  root.elements.set('input', input);
  root.elements.set('[data-match-toggle]', new Element());
  root.elements.set('[data-match-selected]', new Element());
  root.elements.set('[data-match-menu]', menu);
  menu.elements.set('[role="listbox"]', list);
  menu.elements.set('[data-match-count]', new Element());
  const events = [];
  const cleanup = mountMatchSearch({
    parentElement,
    data: {matches: [europeanFinal, portugalSpain], selected_id: europeanFinal.id},
    setTriggerValue: (...event) => events.push(event),
  });
  const key = value => input.dispatchEvent(Object.assign(new Event('keydown'), {key: value}));
  return {input, list, menu, events, key, cleanup};
}

test('Typing and escaping stay local, then Enter emits the selected match ID', () => {
  const {input, list, menu, events, key, cleanup} = mountPicker();
  assert.equal(input.value, europeanFinal.label);
  input.dispatchEvent(new Event('focus'));
  input.value = '2018 Portugal Spain';
  input.dispatchEvent(new Event('input'));
  assert.equal(input.attributes.get('aria-expanded'), 'true');
  assert.deepEqual(list.children.map(option => option.children[0].textContent), [portugalSpain.label]);
  assert.deepEqual(events, []);
  key('Escape');
  assert.equal(input.value, europeanFinal.label);
  assert.equal(menu.hidden, true);
  assert.deepEqual(events, []);
  input.value = '2018 Portugal Spain';
  input.dispatchEvent(new Event('input'));
  key('Enter');
  assert.deepEqual(events, [['select_match', portugalSpain.id]]);
  assert.equal(input.value, portugalSpain.label);
  assert.equal(menu.hidden, true);
  cleanup();
});

test('Arrow navigation selects the highlighted option before Enter', () => {
  const {input, list, events, key, cleanup} = mountPicker();
  key('ArrowDown');
  key('ArrowDown');
  assert.equal(input.attributes.get('aria-activedescendant'), list.children[1].id);
  key('Enter');
  assert.deepEqual(events, [['select_match', portugalSpain.id]]);
  cleanup();
});
