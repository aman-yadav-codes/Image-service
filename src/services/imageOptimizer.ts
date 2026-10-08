import sharp from 'sharp';
import { config } from '../config/index.js';

// BullMQ runs one image job per worker slot. Bound libvips threads and cache so
// four workers can use the VPS cores without multiplying peak memory use.
sharp.concurrency(config.image.sharpConcurrency);
sharp.cache(false);

export async function optimizeImage(inputBuffer: Buffer, targetBytes: number): Promise<Buffer> {
  const options = { limitInputPixels: config.image.maxImagePixels, animated: false };
  const metadata = await sharp(inputBuffer, options).metadata();
  if (!metadata.width || !metadata.height) {
    throw new Error('Image dimensions are unavailable');
  }

  // A WebP already under the cap is the highest-fidelity version available.
  if (metadata.format === 'webp' && inputBuffer.length <= targetBytes) {
    return inputBuffer;
  }

  async function highestFittingQuality(blurSigma?: number): Promise<Buffer | null> {
    let low = 1;
    let high = 100;
    let best: Buffer | null = null;
    while (low <= high) {
      const quality = Math.floor((low + high) / 2);
      const pipeline = sharp(inputBuffer, options);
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
  if (!best) {
    throw new Error(
      `Cannot fit ${metadata.width}x${metadata.height} image in ${targetBytes} bytes without resizing`,
    );
  }

  const result = await sharp(best).metadata();
  if (result.width !== metadata.width || result.height !== metadata.height) {
    throw new Error('Image dimensions changed during WebP encoding');
  }
  return best;
}
