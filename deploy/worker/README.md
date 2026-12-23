# GitHub-managed production image worker

Push to `main` in `aman-yadav-codes/Image-service`. The **Image worker** GitHub
Actions workflow runs typecheck, build, optimizer tests and release-guard tests.
After `verify` passes, the deploy job sends the exact SHA and Actions run identity
over verified SSH to a restricted, root-owned release entry point.

The control host independently checks the current GitHub main head, the workflow
identity and that run's successful verify job. It builds from that exact public
Git commit on Background-Server under CPU/memory limits, tests the resulting
container without live storage, then exercises upload/queue/variant/cleanup with
a separate API, Redis and disposable storage. Only then does Coolify recreate the
`worker` application in:

`Findmy-Coolify / shared-services / findmy-media-service`

The API, Redis, desktop intake, ports, public routes, media IDs and shared image
volume remain owned by the existing service. The worker is visible **inside**
that service; this pipeline does not create another resource card or another
production queue consumer. The service description identifies GitHub as release
owner. Coolify's independent push auto-deploy remains off to prevent duplicates.

## Release scope and compatibility

`Dockerfile.coolify-worker` builds the checked TypeScript optimizer and image
processing function. A hash-verified adapter integrates them with the retained
live runtime, preserving the deployed owner checks, URL handling, completion,
PDF/video limits and original cleanup. The immutable compatibility base is
recorded in `manifest.json` and retained on Background-Server. Do not prune it.

Optimizer changes and the image-processing function in `mediaWorker.ts` are the
supported automatic release scope. Dependency, API, configuration and unrelated
worker changes fail verification instead of silently replacing the newer live
behavior with the older source repository's behavior. Those changes need an
explicit compatibility reconciliation and updated manifest first. Root-owned
deployment helpers are provisioned separately from application source; changes
to them require reviewing and reinstalling the corresponding helper.

## Safety and verification

- GitHub and host locks serialize releases; running updates are never cancelled.
  The current head is checked again after building so stale commits are skipped.
- After testing, the queue is paused for new claims and the active image is
  allowed to finish. Coolify replaces the worker only after active work reaches
  zero. If draining takes over three minutes the release aborts with the old
  worker still running. The queue resumes after a healthy replacement or a
  rollback; a queue already paused by an operator stays paused. Queued work is
  retained in Redis throughout handover. No drain step deletes or retries jobs.
- A dedicated SSH key in the repository's `MEDIA_DEPLOY_SSH_KEY` Actions secret
  can invoke only the fixed deployment entry point. Tokens travel on SSH stdin
  and are not written to disk or build logs. No runtime credentials enter GitHub.
- One worker, concurrency one, existing resource limits, automatic restart and
  a 240-second shutdown period are retained. The existing minute-by-minute feed
  dispatchers keep submitting unfinished images and reconciling DB attachments.
- For each successful image, both WebP variants are saved to the existing media
  ID folder, the temporary original is removed, and only then is media marked
  completed. An exhausted failed job also removes its temporary original.
- Post-deploy checks verify the exact image/SHA, health, preserved API/Redis/
  intake container identities, public readiness and unchanged sampled media
  bytes. Failure restores the previous worker through Coolify. No customer
  images are rewritten by release verification.
- No database migration, schema reset, asset import or database backup belongs
  to this pipeline. Existing daily retention/capacity policies remain separate.

The control host stores private release records under
`/opt/findmy-platform/coolify/media-github-releases/`. Background-Server keeps
build/test records under `/opt/findmy/coolify-media/github/releases/<SHA>/`.

Use a Git revert followed by a main push for a reviewed code rollback. The
pipeline also retains the preceding image as `findmy-media-worker:github-rollback`
for recovery and automatically restores the preceding worker after a failed
deployment health or public compatibility check.
