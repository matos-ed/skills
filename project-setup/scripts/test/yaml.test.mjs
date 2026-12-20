// project-setup v0.1.0
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { parseYaml, YamlError } from '../lib/yaml.mjs';

const bad = (text, re, line) =>
  assert.throws(() => parseYaml(text, 2), (e) => e instanceof YamlError && re.test(e.message) && (line === undefined || e.line === line));

test('plain, quoted scalars and comments', () => {
  const y = parseYaml(`id: booking # trailing\ntitle: "Say \\"hi\\" \\\\ ok"\nname: 'it''s'\nhash: 'a # b'\n# full comment\n\nplain: a#b`);
  assert.deepEqual(y, { id: 'booking', title: 'Say "hi" \\ ok', name: "it's", hash: 'a # b', plain: 'a#b' });
});

test('flow lists, empty list, quotes with commas, trailing comma', () => {
  const y = parseYaml(`a: [x, 'b, c', "d"]\ne: []\nf: [ one , two, ]  # c\ng: ['§3', '§6.3']`);
  assert.deepEqual(y, { a: ['x', 'b, c', 'd'], e: [], f: ['one', 'two'], g: ['§3', '§6.3'] });
});

test('block lists, with and without indentation, comments between', () => {
  const y = parseYaml(`code:\n  - a.ts\n  - 'b c.ts' # x\n# c\ntests:\n- t.ts\nnext: v`);
  assert.deepEqual(y, { code: ['a.ts', 'b c.ts'], tests: ['t.ts'], next: 'v' });
});

test('colon inside plain value, empty key becomes empty string', () => {
  assert.deepEqual(parseYaml('title: Foo: bar\nempty:'), { title: 'Foo: bar', empty: '' });
});

test('errors carry file line numbers (startLine offset)', () => {
  bad('a: 1\nb: [x, y', /must end with "\]"/, 3);
  bad('a: 1\na: 2', /duplicate key "a"/, 3);
  bad('- x', /without a "key:"/, 2);
  bad('a: 1\n  b: 2', /unexpected indentation/, 3);
  bad('a: "oops', /unterminated/, 2);
  bad("a: 'oops", /unterminated/, 2);
  bad('a: [[x]]', /nested/, 2);
  bad('a: [x,,y]', /empty list item/, 2);
  bad('a:\n  -\n', /empty list item/, 3);
  bad('a:\n\t- x', /tabs/, 3);
  bad('just text', /expected "key: value"/, 2);
  bad('a: {x: 1}', /unsupported/, 2);
  bad('a: "x" tail', /unexpected text/, 2);
  bad('a: "bad \\n"', /unsupported escape/, 2);
  bad('a: &anchor', /unsupported/, 2);
});
