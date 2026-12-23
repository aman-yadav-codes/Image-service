"""Isolated upload/queue/worker/status/URL test; never mounts live media or Redis."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import time
import urllib.error
import urllib.request

BASE = Path(os.environ['FINDMY_MEDIA_CHECK_ROOT'])
PREFIX = 'findmy-media-ci-check-' + os.environ['FINDMY_MEDIA_CHECK_SUFFIX']
API, WORKER, REDIS = [PREFIX + '-' + name for name in ['api', 'worker', 'redis']]
URL = 'http://127.0.0.1:14402'


def docker(*args, check=True):
    r = subprocess.run(['docker', *args], capture_output=True, timeout=120)
    if check and r.returncode:
        raise RuntimeError('Isolated Docker operation failed: ' + r.stderr.decode()[-500:])
    return r.stdout.decode().strip()


def main():
    assert not any(n in docker('ps', '-a', '--format', '{{.Names}}').splitlines()
                   for n in [API, WORKER, REDIS])
    assets = BASE / 'check-assets'
    assert not assets.exists()
    assets.mkdir(mode=0o755)
    os.chown(assets, 1001, 1001)
    token = secrets.token_hex(32)
    env = BASE / 'check.private.env'
    env.write_text('\n'.join(['NODE_ENV=production', 'HOST=0.0.0.0', 'PORT=4000',
        'REDIS_HOST=' + REDIS, 'REDIS_PORT=6379', 'STORAGE_DRIVER=local',
        'STORAGE_LOCAL_PATH=/app/storage', 'MEDIA_WORKER_CONCURRENCY=1',
        'IMAGE_SHARP_CONCURRENCY=1', 'IMAGE_BANNER_MAX_BYTES=71680',
        'IMAGE_THUMBNAIL_MAX_BYTES=20480', 'MEDIA_INTERNAL_TOKEN=' + token,
        'AUTH_SERVER_URL=http://unavailable.invalid', 'RATE_LIMIT_ENABLED=false', 'LOG_LEVEL=warn']) + '\n')
    env.chmod(0o600)
    made = []
    network = False
    try:
        docker('network', 'create', PREFIX)
        network = True
        docker('run', '-d', '--name', REDIS, '--network', PREFIX,
            '--memory', '96m', '--cpus', '.1', '--tmpfs', '/data:size=32m',
            'redis@sha256:29e8589c3f9ba699b5f7aa4b3c7733c58852a3626439e619aa0ee78de08c6ca0',
            'redis-server', '--save', '', '--appendonly', 'no')
        made.append(REDIS)
        common = ['--network', PREFIX, '--env-file', str(env), '--read-only',
            '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true', '--pids-limit', '96',
            '--tmpfs', '/tmp:size=256m', '-v', str(assets) + ':/app/storage']
        docker('run', '-d', '--name', API, *common, '--memory', '384m', '--cpus', '.25',
            '-p', '127.0.0.1:14402:4000', 'findmy-media-api:rate-limits-20261216')
        made.append(API)
        docker('run', '-d', '--name', WORKER, *common, '--memory', '1400m', '--cpus', '1',
            os.environ['FINDMY_TEST_WORKER_IMAGE'])
        made.append(WORKER)

        def request(path, data=None, headers=None, auth=True, method=None):
            h = dict(headers or {})
            if auth:
                h.update({'x-media-internal-token': token, 'x-media-owner-id': 'isolated-optimizer-check'})
            req = urllib.request.Request(URL + path, data=data, headers=h, method=method)
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, r.read(), r.headers
            except urllib.error.HTTPError as e:
                return e.code, e.read(), e.headers

        for _ in range(45):
            try:
                if request('/health')[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(1)
        else:
            raise RuntimeError('Isolated API never became ready')
        fixture = next((BASE / 'fixtures').glob('*.png'))
        boundary = 'findmy-isolated-' + secrets.token_hex(12)
        body = ('--' + boundary + '\r\nContent-Disposition: form-data; name="name"\r\n\r\nOptimizer pipeline test\r\n'
            + '--' + boundary + '\r\nContent-Disposition: form-data; name="imageRole"\r\n\r\nlisting_gallery\r\n'
            + '--' + boundary + '\r\nContent-Disposition: form-data; name="file"; filename="fixture.png"\r\nContent-Type: image/png\r\n\r\n').encode()
        body += fixture.read_bytes() + ('\r\n--' + boundary + '--\r\n').encode()
        headers = {'content-type': 'multipart/form-data; boundary=' + boundary}
        assert request('/media/upload', body, headers, auth=False)[0] == 401
        status, data, _ = request('/media/upload', body, headers)
        assert status == 202, (status, data[:200])
        media = json.loads(data)
        media_id = media['id']
        assert media_id.startswith('media_')
        for _ in range(120):
            code, data, _ = request('/media/' + media_id)
            assert code == 200
            media = json.loads(data)
            assert media['id'] == media_id
            assert media['status'] != 'failed', media
            if media['status'] == 'completed':
                break
            time.sleep(1)
        else:
            raise RuntimeError('Isolated image did not finish processing')
        assert set(media['variants']) == {'banner', 'thumbnail'}
        assert media['ownerId'] == 'isolated-optimizer-check'
        files = {f.name for f in (assets / media_id).iterdir()}
        assert files == {'banner.webp', 'thumbnail.webp'}, files
        checks = []
        for variant, limit in [('banner', 71680), ('thumbnail', 20480)]:
            code, content, hdrs = request(media['variants'][variant], auth=False)
            assert code == 200 and hdrs.get_content_type() == 'image/webp'
            assert len(content) <= limit
            assert content == (assets / media_id / (variant + '.webp')).read_bytes()
            checks.append({'variant': variant, 'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest()})
        assert checks[1]['bytes'] < checks[0]['bytes']
        assert request('/media/' + media_id, method='DELETE')[0] == 200
        assert not (assets / media_id).exists()
        report = {'passed': True, 'mediaIdStable': True, 'ownerPreserved': True,
            'unauthorizedUploadRejected': True, 'originalRemoved': True,
            'variants': checks, 'deleteRemovedOnlyTestMedia': True}
        (BASE / 'pipeline-check.json').write_text(json.dumps(report, indent=2))
        print(json.dumps(report), flush=True)
    finally:
        for name in reversed(made):
            docker('rm', '-f', name, check=False)
        if network:
            docker('network', 'rm', PREFIX, check=False)
        env.unlink(missing_ok=True)
        assert assets.resolve().parent == BASE.resolve() and assets.name == 'check-assets'
        shutil.rmtree(assets)


if __name__ == '__main__':
    main()
