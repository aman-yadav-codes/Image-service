import sharp, { type Channels, type Metadata } from 'sharp';
import { config } from '../config/index.js';

// BullMQ runs one image job per worker slot. Bound libvips threads and cache so
// four workers can use the VPS cores without multiplying peak memory use.
sharp.concurrency(config.image.sharpConcurrency);
sharp.cache(false);

const SHARP_INPUT_OPTIONS = {
  limitInputPixels: config.image.maxImagePixels,
  animated: false,
} as const;

const TARGET_FILL_RATIO = 0.97;
const THUMBNAIL_MIN_QUALITY = 20;
const THUMBNAIL_SCALES = [0.6, 0.5, 0.4, 0.25, 0.15] as const;
const THUMBNAIL_FALLBACK_SCALES = [0.4, 0.25, 0.15, 0.1] as const;
const BANNER_BLUR_SIGMAS = [0.8, 1.2, 2, 3, 4.5, 6] as const;
const THUMBNAIL_BLUR_SIGMAS = [1, 2, 4] as const;

interface DecodedImage {
  data: Buffer;
  width: number;
  height: number;
  channels: Channels;
}

async function readValidatedMetadata(inputBuffer: Buffer): Promise<Metadata> {
  const metadata = await sharp(inputBuffer, SHARP_INPUT_OPTIONS).metadata();
  if (!metadata.width || !metadata.height) {
    throw new Error('Image dimensions are unavailable');
  }
  return metadata;
}

async function decodeRawImage(inputBuffer: Buffer, metadata: Metadata): Promise<DecodedImage> {
  const pipeline = sharp(inputBuffer, SHARP_INPUT_OPTIONS);
  if (metadata.space === 'cmyk' || (metadata.depth && metadata.depth !== 'uchar')) {
    pipeline.toColourspace('srgb');
  }
  const { data, info } = await pipeline.raw().toBuffer({ resolveWithObject: true });
  return {
    data,
    width: info.width,
    height: info.height,
    channels: info.channels,
  };
}

async function resizeDecoded(decoded: DecodedImage, scale: number): Promise<DecodedImage> {
  const { data, info } = await sharp(decoded.data, {
    raw: { width: decoded.width, height: decoded.height, channels: decoded.channels },
  })
    .resize({
      width: Math.max(1, Math.floor(decoded.width * scale)),
      height: Math.max(1, Math.floor(decoded.height * scale)),
      fit: 'inside',
      withoutEnlargement: true,
    })
    .raw()
    .toBuffer({ resolveWithObject: true });

  return {
    data,
    width: info.width,
    height: info.height,
    channels: info.channels,
  };
}

async function encodeWebpFromRaw(
  decoded: DecodedImage,
  quality: number,
  blurSigma?: number,
): Promise<Buffer> {
  const pipeline = sharp(decoded.data, {
    raw: { width: decoded.width, height: decoded.height, channels: decoded.channels },
  });
  if (blurSigma !== undefined) {
    pipeline.blur(blurSigma);
  }
  return pipeline
    .webp({
      quality,
      alphaQuality: quality,
      effort: config.image.webpEffort,
    })
    .toBuffer();
}

async function highestFittingQuality(
  decoded: DecodedImage,
  targetBytes: number,
  minQuality = 1,
  blurSigma?: number,
): Promise<Buffer | null> {
  const probeQuality = Math.max(minQuality, 65);
  const probeBuf = await encodeWebpFromRaw(decoded, probeQuality, blurSigma);

  let low: number;
  let high: number;
  let best: Buffer;

  if (probeBuf.length <= targetBytes) {
    best = probeBuf;
    if (probeQuality === 100 || best.length >= targetBytes * TARGET_FILL_RATIO) {
      return best;
    }
    low = probeQuality + 1;
    high = 100;
  } else {
    if (probeQuality === minQuality) {
      return null;
    }
    // Fast-fail in 2 encodes instead of full binary search if minQuality cannot fit.
    const minBuf = await encodeWebpFromRaw(decoded, minQuality, blurSigma);
    if (minBuf.length > targetBytes) {
      return null;
    }
    best = minBuf;
    if (best.length >= targetBytes * TARGET_FILL_RATIO) {
      return best;
    }
    low = minQuality + 1;
    high = probeQuality - 1;
  }

  while (low <= high && (high - low) > 1) {
    const quality = Math.floor((low + high) / 2);
    const candidate = await encodeWebpFromRaw(decoded, quality, blurSigma);
    if (candidate.length <= targetBytes) {
      best = candidate;
      if (best.length >= targetBytes * TARGET_FILL_RATIO) {
        break;
      }
      low = quality + 1;
    } else {
      high = quality - 1;
    }
  }

  return best;
}

async function optimizeDecoded(
  decoded: DecodedImage,
  targetBytes: number,
  allowResize: boolean,
): Promise<Buffer> {
  let best: Buffer | null = null;

  if (allowResize) {
    // Keep full dimensions when crisp quality fits; otherwise downscale cleanly
    // before falling back to lower quality or smoothing.
    best = await highestFittingQuality(decoded, targetBytes, THUMBNAIL_MIN_QUALITY);

    if (!best) {
      for (const scale of THUMBNAIL_SCALES) {
        const resized = await resizeDecoded(decoded, scale);
        best = await highestFittingQuality(resized, targetBytes, THUMBNAIL_MIN_QUALITY);
        if (best) break;
      }
    }

    if (!best) {
      for (const scale of THUMBNAIL_FALLBACK_SCALES) {
        const resized = await resizeDecoded(decoded, scale);
        best = await highestFittingQuality(resized, targetBytes, 1);
        if (best) break;
      }
    }

    if (!best) {
      const tiny = await resizeDecoded(decoded, THUMBNAIL_FALLBACK_SCALES[THUMBNAIL_FALLBACK_SCALES.length - 1]);
      for (const sigma of THUMBNAIL_BLUR_SIGMAS) {
        best = await highestFittingQuality(tiny, targetBytes, 1, sigma);
        if (best) break;
      }
    }
  } else {
    best = await highestFittingQuality(decoded, targetBytes, 1);

    // Flat logos can compress better in lossless mode than at very low quality.
    if (!best) {
      const lossless = await sharp(decoded.data, {
        raw: { width: decoded.width, height: decoded.height, channels: decoded.channels },
      })
        .webp({ lossless: true, effort: config.image.webpEffort })
        .toBuffer();
      if (lossless.length <= targetBytes) {
        best = lossless;
      }
    }

    if (!best) {
      for (const sigma of BANNER_BLUR_SIGMAS) {
        best = await highestFittingQuality(decoded, targetBytes, 1, sigma);
        if (best) break;
      }
    }
  }

  if (!best) {
    throw new Error(
      `Cannot fit ${decoded.width}x${decoded.height} image in ${targetBytes} bytes`,
    );
  }

  const result = await sharp(best).metadata();
  if (!allowResize && (result.width !== decoded.width || result.height !== decoded.height)) {
    throw new Error('Image dimensions changed during WebP encoding');
  }
  if (!result.width || !result.height || result.width > decoded.width || result.height > decoded.height) {
    throw new Error('Invalid output dimensions during WebP encoding');
  }

  return best;
}

export async function optimizeImage(
  inputBuffer: Buffer,
  targetBytes: number,
  allowResize = false,
): Promise<Buffer> {
  const metadata = await readValidatedMetadata(inputBuffer);

  // A WebP already under the cap is the highest-fidelity version available.
  if (metadata.format === 'webp' && inputBuffer.length <= targetBytes) {
    return inputBuffer;
  }

  const decoded = await decodeRawImage(inputBuffer, metadata);
  return optimizeDecoded(decoded, targetBytes, allowResize);
}

export async function optimizeImageVariants(
  inputBuffer: Buffer,
  bannerMaxBytes: number,
  thumbnailMaxBytes: number,
): Promise<{ banner: Buffer; thumbnail: Buffer }> {
  const metadata = await readValidatedMetadata(inputBuffer);
  let decodedPromise: Promise<DecodedImage> | undefined;

  const getDecoded = (): Promise<DecodedImage> => {
    if (!decodedPromise) {
      decodedPromise = decodeRawImage(inputBuffer, metadata);
    }
    return decodedPromise;
  };

  const banner = metadata.format === 'webp' && inputBuffer.length <= bannerMaxBytes
    ? inputBuffer
    : await optimizeDecoded(await getDecoded(), bannerMaxBytes, false);

  // The thumbnail is a lighter asset even when the banner is already below
  // 20 KiB. Encode from the original so quality loss does not stack.
  const thumbnailLimit = Math.min(
    thumbnailMaxBytes,
    Math.floor(banner.length * 0.8),
  );

  const thumbnail = metadata.format === 'webp' && inputBuffer.length <= thumbnailLimit
    ? inputBuffer
    : await optimizeDecoded(await getDecoded(), thumbnailLimit, true);

  if (thumbnail.length >= banner.length) {
    throw new Error('Thumbnail is not smaller than its banner');
  }

  return { banner, thumbnail };
}
