import sharp from 'sharp';
import { config } from '../config/index.js';

// BullMQ runs one image job per worker slot. Bound libvips threads and cache so
// four workers can use the VPS cores without multiplying peak memory use.
sharp.concurrency(config.image.sharpConcurrency);
sharp.cache(false);

export async function optimizeImage(
  inputBuffer: Buffer,
  targetBytes: number,
  allowResize = false,
): Promise<Buffer> {
  const options = { limitInputPixels: config.image.maxImagePixels, animated: false };
  const metadata = await sharp(inputBuffer, options).metadata();
  if (!metadata.width || !metadata.height) {
    throw new Error('Image dimensions are unavailable');
  }

  // A WebP already under the cap is the highest-fidelity version available.
  if (metadata.format === 'webp' && inputBuffer.length <= targetBytes) {
    return inputBuffer;
  }

  async function highestFittingQuality(blurSigma?: number, scale = 1): Promise<Buffer | null> {
    let low = 1;
    let high = 100;
    let best: Buffer | null = null;
    while (low <= high) {
      const quality = Math.floor((low + high) / 2);
      const pipeline = sharp(inputBuffer, options);
      if (scale < 1) {
        pipeline.resize({
          width: Math.max(1, Math.floor(metadata.width! * scale)),
          height: Math.max(1, Math.floor(metadata.height! * scale)),
          fit: 'inside',
          withoutEnlargement: true,
        });
      }
      if (blurSigma !== undefined) pipeline.blur(blurSigma);
      const candidate = await pipeline
        .webp({
          quality,
          alphaQuality: quality,
          effort: blurSigma === undefined ? config.image.webpEffort : 6,
        })
        .toBuffer();
      if (candidate.length <= targetBytes) {
        best = candidate;
        low = quality + 1;
      } else {
        high = quality - 1;
      }
    }
    return best;
  }

  let best = await highestFittingQuality();

  // Flat logos can compress better in lossless mode than at very low quality.
  if (!best) {
    const lossless = await sharp(inputBuffer, options)
      .webp({ lossless: true, effort: config.image.webpEffort })
      .toBuffer();
    if (lossless.length <= targetBytes) best = lossless;
  }
  // Highly detailed full-size photos can exceed the thumbnail cap even at
  // quality 1. Smooth only as much detail as needed, without resizing pixels.
  if (!best) {
    for (const sigma of [0.8, 1, 1.5, 2, 2.5, 3, 4, 5, 6]) {
      best = await highestFittingQuality(sigma);
      if (best) break;
    }
  }
  // A tiny byte budget can be impossible at the original pixel count. Only
  // thumbnails opt into a dimension reduction after quality and smoothing fail.
  if (!best && allowResize) {
    for (const scale of [0.8, 0.6, 0.4, 0.2, 0.1]) {
      best = await highestFittingQuality(undefined, scale);
      if (best) break;
    }
  }
  if (!best) {
    throw new Error(
      `Cannot fit ${metadata.width}x${metadata.height} image in ${targetBytes} bytes`,
    );
  }

  const result = await sharp(best).metadata();
  if (!allowResize && (result.width !== metadata.width || result.height !== metadata.height)) {
    throw new Error('Image dimensions changed during WebP encoding');
  }
  if (!result.width || !result.height || result.width > metadata.width || result.height > metadata.height) {
    throw new Error('Invalid output dimensions during WebP encoding');
  }
  return best;
}
