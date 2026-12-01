const fs = require('node:fs');
const path = require('node:path');

// The proxy saves get_content(), which already removes HTTP compression.
// Original Content-Encoding headers are retained, so do not decompress twice.
const input = path.join(__dirname, 'captures');
const output = path.join(__dirname, 'decoded_responses');
fs.mkdirSync(output, { recursive: true });
const index = [];
const summaries = [];
for (const name of fs.readdirSync(input).filter(n => n.endsWith('.jsonl'))) {
  const summary = { source: name, responses: 0, exported: 0, truncated: 0, types: {} };
  let lineNumber = 0;
  for (const line of fs.readFileSync(path.join(input, name), 'utf8').split(/\r?\n/)) {
    lineNumber++;
    if (!line.trim()) continue;
    let record;
    try { record = JSON.parse(line); } catch { continue; }
    const type = record.type || (record.request ? 'http' : record.tls_failed ? 'tls_failed' : 'other');
    summary.types[type] = (summary.types[type] || 0) + 1;
    if (!record.response) continue;
    summary.responses++;
    const body = record.response.body || {};
    if (body.truncated) summary.truncated++;
    const entry = { source: name, line: lineNumber, status: record.response.status,
      url: record.request?.url, size: body.size || 0, truncated: !!body.truncated };
    let bytes;
    let ext = 'bin';
    if (typeof body.text === 'string') {
      ext = 'txt';
      bytes = Buffer.from(body.text, 'utf8');
      entry.containsReplacementCharacter = body.text.includes('\ufffd');
      try {
        bytes = Buffer.from(JSON.stringify(JSON.parse(body.text), null, 2) + '\n');
        ext = 'json';
      } catch {}
    } else if (body.base64) {
      bytes = Buffer.from(body.base64, 'base64');
      const hex = bytes.subarray(0, 12).toString('hex');
      entry.magic = hex;
      if (hex.startsWith('89504e470d0a1a0a')) ext = 'png';
      else if (hex.startsWith('ffd8ff')) ext = 'jpg';
      else if (bytes.subarray(0, 3).toString() === 'GIF') ext = 'gif';
      else if (bytes.subarray(0, 4).toString() === 'RIFF' && bytes.subarray(8, 12).toString() === 'WEBP') ext = 'webp';
      else if (hex.startsWith('1f8b')) entry.note = 'Gzip signature remains; body may require further decompression.';
      else if (hex.startsWith('28b52ffd')) entry.note = 'Zstandard signature remains; body may require further decompression.';
      try {
        const text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
        try { bytes = Buffer.from(JSON.stringify(JSON.parse(text), null, 2) + '\n'); ext = 'json'; }
        catch { ext = 'txt'; }
      } catch {}
    }
    if (bytes) {
      const dir = path.join(output, path.basename(name, '.jsonl'));
      fs.mkdirSync(dir, { recursive: true });
      const file = path.join(dir, `${String(lineNumber).padStart(5, '0')}.${ext}`);
      fs.writeFileSync(file, bytes);
      entry.file = path.relative(output, file);
      summary.exported++;
    }
    index.push(entry);
  }
  summaries.push(summary);
}
fs.writeFileSync(path.join(output, 'index.json'), JSON.stringify(index, null, 2));
fs.writeFileSync(path.join(output, 'summary.json'), JSON.stringify(summaries, null, 2));
console.log(JSON.stringify({ responses: index.length, exported: summaries.reduce((n, s) => n + s.exported, 0),
  truncated: index.filter(e => e.truncated).length,
  remainingCompression: index.filter(e => e.note).length,
  replacementCharacters: index.filter(e => e.containsReplacementCharacter).length,
  extensions: index.reduce((r, e) => { if (e.file) { const x = path.extname(e.file); r[x] = (r[x] || 0) + 1; } return r; }, {}) }, null, 2));
