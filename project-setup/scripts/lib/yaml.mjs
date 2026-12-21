// project-setup v0.2.0
// YAML subset: `key: scalar`, `key: [a, 'b', "c"]`, `key:` + `- item` lines, `#` comments, `[]`.

export class YamlError extends Error {
  constructor(message, line) {
    super(`line ${line}: ${message}`);
    this.name = 'YamlError';
    this.line = line;
  }
}

/** Removes a trailing ` # comment` outside quotes. Returns the trimmed remainder. */
function stripComment(s, lineNo) {
  let quote = null;
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (quote === "'") {
      if (c === "'") {
        if (s[i + 1] === "'") i++;
        else quote = null;
      }
    } else if (quote === '"') {
      if (c === '\\') i++;
      else if (c === '"') quote = null;
    } else if (c === "'" || c === '"') {
      // a quote only opens a quoted scalar at the start of a token
      const prev = s.slice(0, i).trimEnd().slice(-1);
      if (prev === '' || prev === '[' || prev === ',' || prev === '-' || prev === ':') quote = c;
    } else if (c === '#' && (i === 0 || /\s/.test(s[i - 1]))) {
      return s.slice(0, i).trimEnd();
    }
  }
  if (quote) throw new YamlError('unterminated quoted string', lineNo);
  return s.trimEnd();
}

/** Parses one scalar token (whole string must be the scalar). */
function parseScalar(raw, lineNo) {
  const s = raw.trim();
  if (s[0] === "'") {
    if (s.length < 2 || s[s.length - 1] !== "'") throw new YamlError('unterminated quoted string', lineNo);
    const inner = s.slice(1, -1);
    if (/'(?!')/.test(inner.replace(/''/g, ''))) throw new YamlError('unexpected text after quoted string', lineNo);
    return inner.replace(/''/g, "'");
  }
  if (s[0] === '"') {
    let out = '';
    let i = 1;
    for (; i < s.length; i++) {
      const c = s[i];
      if (c === '\\') {
        const n = s[i + 1];
        if (n === '"' || n === '\\') {
          out += n;
          i++;
        } else throw new YamlError(`unsupported escape "\\${n ?? ''}"`, lineNo);
      } else if (c === '"') break;
      else out += c;
    }
    if (i >= s.length) throw new YamlError('unterminated quoted string', lineNo);
    if (s.slice(i + 1).trim() !== '') throw new YamlError('unexpected text after quoted string', lineNo);
    return out;
  }
  if (/^[[\]{}&*!|>%@`]/.test(s) || s === '-' ) {
    throw new YamlError(`unsupported syntax: ${s}`, lineNo);
  }
  return s;
}

/** Splits flow list content on commas outside quotes. */
function splitFlow(inner, lineNo) {
  const items = [];
  let cur = '';
  let quote = null;
  for (let i = 0; i < inner.length; i++) {
    const c = inner[i];
    if (quote === "'") {
      cur += c;
      if (c === "'") {
        if (inner[i + 1] === "'") {
          cur += "'";
          i++;
        } else quote = null;
      }
    } else if (quote === '"') {
      cur += c;
      if (c === '\\') {
        cur += inner[i + 1] ?? '';
        i++;
      } else if (c === '"') quote = null;
    } else if ((c === "'" || c === '"') && cur.trim() === '') {
      quote = c;
      cur += c;
    } else if (c === ',') {
      items.push(cur);
      cur = '';
    } else if (c === '[' || c === ']') {
      throw new YamlError('nested lists are not supported', lineNo);
    } else cur += c;
  }
  if (quote) throw new YamlError('unterminated quoted string', lineNo);
  items.push(cur);
  if (items.length === 1 && items[0].trim() === '') return [];
  // allow one trailing comma
  if (items.length > 1 && items[items.length - 1].trim() === '') items.pop();
  return items.map((it) => {
    if (it.trim() === '') throw new YamlError('empty list item', lineNo);
    return parseScalar(it, lineNo);
  });
}

function parseValue(rest, lineNo) {
  if (rest.startsWith('[')) {
    if (!rest.endsWith(']')) throw new YamlError('flow list must end with "]" on the same line', lineNo);
    return splitFlow(rest.slice(1, -1), lineNo);
  }
  return parseScalar(rest, lineNo);
}

/**
 * Parses the subset. Returns a plain object (scalars as strings, lists as string arrays).
 * `startLine` is the file line number of the first line of `text` (for error messages).
 */
export function parseYaml(text, startLine = 1) {
  const out = {};
  let openList = null; // key awaiting block items
  const lines = text.replace(/\r\n/g, '\n').split('\n');
  for (let i = 0; i < lines.length; i++) {
    const lineNo = startLine + i;
    const raw = lines[i];
    if (/\t/.test(raw.match(/^\s*/)[0])) throw new YamlError('tabs are not allowed for indentation', lineNo);
    const body = stripComment(raw, lineNo);
    if (body.trim() === '') continue;
    const dash = /^\s*-(\s+(.*))?$/.exec(body);
    if (dash) {
      if (openList === null) throw new YamlError('list item without a "key:" line before it', lineNo);
      if (dash[2] === undefined || dash[2].trim() === '') throw new YamlError('empty list item', lineNo);
      out[openList].push(parseScalar(dash[2], lineNo));
      continue;
    }
    if (/^\s/.test(body)) throw new YamlError('unexpected indentation (nested mappings are not supported)', lineNo);
    const m = /^([A-Za-z_][\w-]*)\s*:(?:\s+(.*)|(.?))$/.exec(body);
    if (!m || (m[3] !== undefined && m[3] !== '')) throw new YamlError(`expected "key: value", got: ${body.trim()}`, lineNo);
    const key = m[1];
    if (Object.prototype.hasOwnProperty.call(out, key)) throw new YamlError(`duplicate key "${key}"`, lineNo);
    const rest = (m[2] ?? '').trim();
    openList = null;
    if (rest === '') {
      out[key] = [];
      openList = key;
      out[`\u0000empty:${key}`] = lineNo;
    } else {
      out[key] = parseValue(rest, lineNo);
    }
  }
  // `key:` with no block items is an empty list-or-scalar: keep as empty list marker -> ''
  for (const k of Object.keys(out)) {
    if (k.startsWith('\u0000empty:')) {
      const real = k.slice(7);
      delete out[k];
      if (out[real].length === 0) out[real] = '';
    }
  }
  return out;
}
