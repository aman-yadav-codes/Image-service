# Media Processing Microservice

Production-ready, horizontally scalable media processing API for images, videos, PDFs, and Excel files. Built with Node.js, TypeScript, Sharp, FFmpeg, Ghostscript, BullMQ, Redis, and MinIO.

## Architecture

```text
POST /media/upload
        |
        v
   Media Queue
        |
        +-- Sharp WebP image compression
        +-- FFmpeg video variants
        +-- Ghostscript PDF compression
        +-- Excel pass-through
        |
        v
      MinIO
```

All uploads go through the unified `/media` API.

## Media Endpoints

| Method | Path | Description |
|---|---|---|
| `POST` | `/media/upload` | Upload an image, video, PDF, or Excel file (`file` multipart field) |
| `GET` | `/media/:id` | Poll processing status |
| `GET` | `/media/:id/:variant` | Stream a processed variant |
| `GET` | `/media/:id/:variant/:seoname` | Stream a processed variant with SEO filename |
| `PATCH` | `/media/:id` | Update mutable metadata |
| `PUT` | `/media/:id` | Replace the file for an existing media record |
| `DELETE` | `/media/:id` | Delete a media record and its files |

## Upload Example

```text
POST /media/upload
Content-Type: multipart/form-data
Cookie: __Secure-better-auth.session_token=<session-token>

file: <file>
name: my-photo
```

The service also accepts `Authorization: Bearer <session-token>` for tools such as Postman.

## Variants

Each image upload exposes three variants: the unchanged `original`, a WebP `banner` capped at 70 KiB, and a WebP `thumbnail` capped at 20 KiB. The thumbnail also targets at most 80% of its banner's bytes, so even a small banner produces a lighter thumbnail. Sharp searches for the highest fitting WebP quality. It keeps source dimensions whenever possible, progressively smooths highly detailed images when needed, and may reduce thumbnail dimensions only if the byte target cannot be met otherwise.

Trusted internal migrations may send `profile=original-only` with a PDF upload. That PDF is stored byte-for-byte as its public `original` variant and is marked complete without a compression job. Normal PDF uploads retain the existing compressed workflow.
Video uploads create `hd`, `medium`, and `low` MP4 variants.
PDF uploads create a `compressed` PDF variant.
Excel files are stored as `original` and marked complete immediately.

## Scaling

Workers share one BullMQ queue. Each image job produces both banner and thumbnail in one worker slot, while four replicas process different images in parallel. Sharp uses bounded libvips threads and no pixel cache. The unchanged original is stored once at upload.

```bash
docker compose up -d --build
```

Capacity is configured through `MEDIA_WORKER_REPLICAS`, `MEDIA_WORKER_CONCURRENCY`, `MEDIA_WORKER_CPU_LIMIT`, and `MEDIA_WORKER_MEMORY_LIMIT`. Increase those environment values when the VPS gains more cores; no code change is required. BullMQ retries failed jobs and its shared Redis queue provides backpressure when uploads temporarily arrive faster than workers can transform them.

## Storage

MinIO stores originals privately by object key and processed variants alongside them. Processed variants are served through the `/media` API and can also be exposed through the configured object-store/CDN layer.

## Local Development

```bash
cp .env.example .env
npm install
npm run dev:api
npm run dev:media-worker
```

For media processing, the worker host needs Sharp's native binary, `ffmpeg`, and `gs` (Ghostscript). Docker includes these dependencies. Python is no longer required.

## Safety Limits

`MEDIA_MAX_FILE_SIZE_BYTES` defaults to 500 MB. Accepted media MIME types are configurable with `MEDIA_ALLOWED_MIME_TYPES`.
