const fs = require('node:fs');
const cp = require('node:child_process');
const crypto = require('node:crypto');
const manifest = require('./manifest.json');
for (const [file,digest] of Object.entries(manifest.frozenBuildInputs)) {
  if (crypto.createHash('sha256').update(fs.readFileSync(file,'utf8').replace(/\r\n/g,'\n')).digest('hex') !== digest)
    throw Error(`${file} changed; review the retained runtime dependency compatibility before deploying`);
}
const changed = cp.execFileSync('git',['diff','--name-only',manifest.baseSourceCommit,'--','src'],{encoding:'utf8'})
  .trim().split('\n').filter(Boolean);
for (const file of changed) {
  if (!['src/services/imageOptimizer.ts','src/workers/mediaWorker.ts'].includes(file))
    throw Error(`${file} is outside the image-worker release. API changes need their own compatibility review.`);
}
console.log('Image worker release scope and dependencies verified');
