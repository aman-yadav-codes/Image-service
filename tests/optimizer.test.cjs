const { test } = require('node:test');
const assert = require('node:assert/strict');
const sharp = require('sharp');
const { optimizeImageVariants } = require('../dist/services/imageOptimizer.js');

test('image variants retain dimensions, alpha and byte limits', async () => {
  const svg = Buffer.from('<svg width="640" height="480"><rect width="330" height="420" fill="#ff9800"/><circle cx="330" cy="220" r="160" fill="blue" fill-opacity="0.5"/></svg>');
  for (const format of ['png','jpeg','webp']) {
    const input = await sharp(svg)[format]().toBuffer();
    const {banner,thumbnail} = await optimizeImageVariants(input,71680,20480);
    const b = await sharp(banner).metadata(), t = await sharp(thumbnail).metadata();
    assert.equal(b.format,'webp'); assert.equal(t.format,'webp');
    assert.equal(b.width,640); assert.equal(b.height,480);
    assert.ok(t.width <= b.width && t.height <= b.height);
    assert.ok(banner.length <= 71680);
    assert.ok(thumbnail.length <= Math.min(20480, Math.floor(banner.length*.8)));
    if (format !== 'jpeg') assert.ok(b.hasAlpha && t.hasAlpha);
  }
});

test('invalid images and excessive dimensions are rejected', async () => {
  await assert.rejects(optimizeImageVariants(Buffer.from('invalid'),71680,20480));
  const image=Buffer.from('<svg width="10000" height="10000"><rect width="10000" height="10000" fill="red"/></svg>');
  await assert.rejects(optimizeImageVariants(image,71680,20480),/pixel limit/i);
});

test('release adapter rejects drift instead of overwriting live fixes', () => {
  const {prepare}=require('../deploy/worker/prepare-worker.cjs');
  assert.throws(()=>prepare('unexpected base','unexpected source'),/Retained worker base changed/);
});
