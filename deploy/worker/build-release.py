"""Root-owned Background-Server builder. Receives a checked public commit SHA only."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path('/opt/findmy/coolify-media/github/releases')
BASE_ID = 'sha256:cf057f4c7da1af2974b222cc205c4235c0ecd9b94c8a34ffccb808c5bf4ad493'
API_NAMES = ['api-czud77hxrjvmataasc0mre3y', 'desktop-intake-czud77hxrjvmataasc0mre3y',
             'redis-czud77hxrjvmataasc0mre3y']


def command(args, timeout=180, env=None):
    r = subprocess.run(args, capture_output=True, timeout=timeout, env=env)
    if r.returncode:
        raise RuntimeError('Build or isolated verification failed: ' + r.stderr.decode(errors='replace')[-1200:])
    return r.stdout


def main(sha):
    assert re.fullmatch(r'[a-f0-9]{40}', sha), 'Invalid source commit'
    os.umask(0o077)
    ROOT.mkdir(parents=True, exist_ok=True)
    release = ROOT / sha
    release.mkdir(exist_ok=True)
    manifest = json.loads(command(['docker','image','inspect','findmy-media-worker:cf057f4c7da1']))[0]
    assert manifest['Id'] == BASE_ID, 'The reviewed compatibility base is missing or changed'
    if shutil.disk_usage(ROOT).free < 8 * 1024**3:
        raise RuntimeError('Less than 8 GiB build space; investigate before another release')
    source = release / 'source'
    if not source.exists():
        command(['git','clone','--quiet','--no-checkout',
            'https://github.com/aman-yadav-codes/Image-service.git',str(source)])
    command(['git','-C',str(source),'fetch','--quiet','origin',sha])
    command(['git','-C',str(source),'checkout','--quiet','--detach',sha])
    assert command(['git','-C',str(source),'rev-parse','HEAD']).decode().strip() == sha
    preserved = {name:json.loads(command(['docker','inspect',name]))[0]['Id'] for name in API_NAMES}
    image = 'findmy-media-worker:git-' + sha
    env = {**os.environ, 'DOCKER_BUILDKIT':'0'}
    build = subprocess.run(['docker','build','--pull=false','--memory','768m','--cpu-period','100000',
        '--cpu-quota','100000','--build-arg','RELEASE_SHA='+sha,'-t',image,
        '-f',str(source/'Dockerfile.coolify-worker'),str(source)],capture_output=True,timeout=1500,env=env)
    (release/'build.log').write_bytes(build.stdout+build.stderr)
    if build.returncode:
        raise RuntimeError('Image build failed; serving worker is unchanged. Private build log retained.')
    tests = command(['docker','run','--rm','--network','none','--read-only','--memory','1400m',
        '--cpus','1','--pids-limit','96','--cap-drop','ALL','--security-opt','no-new-privileges:true',
        '--tmpfs','/tmp:size=128m','-v',str(source/'tests')+':/app/tests:ro',
        '-v',str(source/'deploy/worker')+':/app/deploy/worker:ro',image,
        'node','--test','/app/tests/optimizer.test.cjs'],timeout=240)
    (release/'optimizer-tests.log').write_bytes(tests)
    check = release/'verification'
    check.mkdir(exist_ok=True)
    fixtures = check/'fixtures'
    fixtures.mkdir(exist_ok=True)
    script = "const s=require('sharp');s({create:{width:640,height:480,channels:4,background:'#1268ccee'}}).composite([{input:Buffer.from('<svg width=\"640\" height=\"480\"><circle cx=\"240\" cy=\"160\" r=\"130\" fill=\"orange\"/></svg>')}]).png().toBuffer().then(b=>process.stdout.write(b))"
    (fixtures/'fixture.png').write_bytes(command(['docker','run','--rm','--network','none',
        '--memory','256m','--cpus','.5',image,'node','-e',script]))
    env = {**os.environ,'FINDMY_MEDIA_CHECK_ROOT':str(check),'FINDMY_MEDIA_CHECK_SUFFIX':sha[:12],
           'FINDMY_TEST_WORKER_IMAGE':image}
    pipeline = command(['python3','/usr/local/lib/findmy-media/check-pipeline.py'],timeout=240,env=env)
    (release/'pipeline-tests.log').write_bytes(pipeline)
    artifact = json.loads(command(['docker','image','inspect',image]))[0]
    assert artifact['Config']['Labels']['org.opencontainers.image.revision'] == sha
    result = {'sha':sha,'image':image,'imageId':artifact['Id'],'verified':True,
              'preservedContainers':preserved}
    (release/'build-result.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result),flush=True)


if __name__ == '__main__':
    main(sys.argv[1])
