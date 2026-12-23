const fs = require('node:fs');
const crypto = require('node:crypto');
const path = require('node:path');
const manifest = require('./manifest.json');
const hash = x => crypto.createHash('sha256').update(x).digest('hex');

function splitWorker(source) {
  source = source.replace(/\r\n/g, '\n').replace(/\n?\/\/# sourceMappingURL=.*(?:\n|$)/g, '').trimEnd();
  const start = source.indexOf('async function processImage(inputBuffer) {');
  const end = source.indexOf('\nconst VIDEO_VARIANTS =', start);
  if (start < 0 || end < start) throw Error('Image worker boundary changed; compatibility review required');
  return { body: source.slice(start,end), before: source.slice(0,start), after: source.slice(end) };
}

function prepare(base, source) {
  if (hash(base) !== manifest.baselineWorkerSha256)
    throw Error('Retained worker base changed; refusing to overwrite safety/URL behavior');
  const old = splitWorker(base), next = splitWorker(source);
  if (hash(next.before + '<IMAGE_PROCESSING>' + next.after) !== manifest.sourceWorkerSkeletonSha256)
    throw Error('Non-image worker behavior changed; reconcile it with the live compatibility baseline first');
  if (!next.body.includes('imageOptimizer_js_1.optimizeImageVariants'))
    throw Error('Expected the versioned two-variant image optimizer');
  return old.before + next.body + old.after + '\n';
}

if (require.main === module) {
  const [target,source] = process.argv.slice(2);
  fs.writeFileSync(target, prepare(fs.readFileSync(target,'utf8'), fs.readFileSync(source,'utf8')));
}
module.exports = { prepare, splitWorker, hash };
