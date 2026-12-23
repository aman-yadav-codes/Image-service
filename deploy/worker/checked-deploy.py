#!/usr/bin/python3
"""Root-owned GitHub Actions to Coolify entry point. Tokens are accepted only on stdin."""
import base64
import copy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request
import yaml

REPO='aman-yadav-codes/Image-service'
UUID='czud77hxrjvmataasc0mre3y'
STATE=Path('/opt/findmy-platform/coolify/media-github-releases')


def validate(payload, caller):
    if caller not in ['root','findmy-media-deploy']:
        raise RuntimeError('Unapproved deployment caller')
    if not re.fullmatch(r'[a-f0-9]{40}',payload.get('sha','')):
        raise RuntimeError('Invalid commit')
    if type(payload.get('run_id')) is not int or payload['run_id'] < 1:
        raise RuntimeError('Invalid Actions run')
    token=payload.get('token')
    if not isinstance(token,str) or not 1 <= len(token) <= 4096:
        raise RuntimeError('Missing verification token')


def github(path, token):
    req=urllib.request.Request('https://api.github.com/repos/'+REPO+path,
        headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json',
                 'X-GitHub-Api-Version':'2022-11-28','User-Agent':'FindMy-media-release'})
    try:
        with urllib.request.urlopen(req,timeout=30) as r:return json.load(r)
    except Exception:
        raise RuntimeError('GitHub release verification unavailable') from None


def checked_head(sha, run_id, token):
    if github('/git/ref/heads/main',token)['object']['sha']!=sha:return False
    run=github('/actions/runs/'+str(run_id),token)
    if (run.get('head_sha')!=sha or run.get('head_branch')!='main'
        or run.get('event') not in ['push','workflow_dispatch']
        or run.get('path')!='.github/workflows/media.yml'):
        raise RuntimeError('Run is not the approved main deployment workflow')
    jobs=github('/actions/runs/'+str(run_id)+'/jobs?per_page=100',token)['jobs']
    if not any(j['name']=='verify' and j.get('conclusion')=='success' for j in jobs):
        raise RuntimeError('The current Actions run has no successful verify job')
    return True


def tinker(code,timeout=120):
    r=subprocess.run(['docker','exec','coolify','php','artisan','tinker','--execute',code],
        capture_output=True,timeout=timeout)
    if r.returncode:raise RuntimeError('Coolify operation failed; private details withheld')
    try:return json.loads(r.stdout)
    except ValueError:raise RuntimeError('Unexpected Coolify response; private details withheld') from None


def remote(command,timeout=180):
    encoded=base64.b64encode(command.encode()).decode()
    return tinker('$s=App\\Models\\Service::where("uuid","'+UUID+'")->firstOrFail();'
        'echo json_encode(instant_remote_process([base64_decode("'+encoded+'")],$s->server,'
        'timeout:'+str(timeout)+'));',timeout+60)


def service():
    result=tinker('$s=App\\Models\\Service::where("uuid","'+UUID+'")->firstOrFail();'
        'echo json_encode(["raw"=>$s->docker_compose_raw,"server"=>$s->server->ip,'
        '"project"=>$s->environment->project->name,"environment"=>$s->environment->name]);')
    assert result['server']=='154.65.99.11' and result['project']=='Findmy-Coolify'
    assert result['environment']=='shared-services'
    return result


def deploy_worker(raw):
    encoded=base64.b64encode(yaml.safe_dump(raw,sort_keys=False).encode()).decode()
    return tinker('$s=App\\Models\\Service::where("uuid","'+UUID+'")->firstOrFail();'
        '$s->docker_compose_raw=base64_decode("'+encoded+'");'
        '$s->description="GitHub-managed image worker; shared media API, Redis and desktop intake. '
        'Push main in aman-yadav-codes/Image-service to verify and redeploy the worker safely.";'
        '$s->save();$s->parse();$a=$s->applications()->where("name","worker")->firstOrFail();'
        '$activity=App\\Actions\\Service\\DeployServiceApplication::run($a,false,false);'
        'echo json_encode(["activity"=>$activity->id,"worker_id"=>$a->id]);')


def healthy(image_id,seconds=360):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            d=json.loads(remote('docker inspect worker-'+UUID))[0]
            if d['Image']==image_id and d['State'].get('Health',{}).get('Status')=='healthy':return
        except Exception:pass
        time.sleep(10)
    raise RuntimeError('Worker failed to reach healthy state')


def queue(action):
    assert action in ['pause','status','resume']
    return json.loads(remote('python3 /usr/local/lib/findmy-media/queue-control.py '+action,45))


def wait_drained(seconds=180):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        state=queue('status')
        if not state['paused']:raise RuntimeError('Queue pause changed during handover')
        if state['counts']['active']==0:return
        time.sleep(5)
    raise RuntimeError('Active image did not finish; deployment aborted without stopping the old worker')


def main():
    import fcntl
    os.umask(0o077)
    payload=json.loads(sys.stdin.buffer.read(16385))
    validate(payload,os.environ.get('SUDO_USER','root'))
    sha,run_id,token=payload['sha'],payload['run_id'],payload['token']
    STATE.mkdir(parents=True,exist_ok=True)
    with open('/run/lock/findmy-coolify-checked-build.lock','w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if not checked_head(sha,run_id,token):print('Skipped stale main commit',flush=True);return
        for _ in range(180):
            active=tinker('echo json_encode(App\\Models\\ApplicationDeploymentQueue::whereIn('
                '"status",["queued","in_progress"])->count());')
            if not active:break
            time.sleep(10)
        else:raise RuntimeError('Another deployment is still active; nothing was cancelled')
        current=service()
        original=yaml.safe_load(current['raw'])
        old=json.loads(remote('docker inspect worker-'+UUID))[0]
        record=STATE/(sha+'-'+str(run_id))
        record.mkdir(exist_ok=True)
        (record/'compose-before.private.yml').write_text(current['raw'])
        print('Building and testing checked GitHub commit '+sha,flush=True)
        build=json.loads(remote('python3 /usr/local/lib/findmy-media/build-release.py '+sha,1800))
        assert build['sha']==sha and build['verified']
        if not checked_head(sha,run_id,token):print('Skipped stale main commit after build',flush=True);return
        assert service()['raw']==current['raw'], 'Service configuration changed during build'
        remote('docker tag '+old['Image']+' findmy-media-worker:github-rollback')
        updated=copy.deepcopy(original)
        updated['services']['worker']['image']=build['image']
        updated['services']['worker']['stop_grace_period']='240s'
        assert all(updated['services'][k]==v for k,v in original['services'].items() if k!='worker')
        pause_state=None
        try:
            pause_state=queue('pause')
            (record/'queue-drain.json').write_text(json.dumps(pause_state,indent=2))
            print('New claims paused; waiting for active images to finish',flush=True)
            wait_drained()
            activity=deploy_worker(updated)
            (record/'deployment.json').write_text(json.dumps({'sha':sha,'run_id':run_id,'build':build,'activity':activity},indent=2))
            print('Coolify worker deployment queued; waiting for health',flush=True)
            healthy(build['imageId'])
            verified=json.loads(remote('python3 /usr/local/lib/findmy-media/verify-release.py '+sha,180))
            (record/'verified.json').write_text(json.dumps(verified,indent=2))
        except Exception:
            now=yaml.safe_load(service()['raw'])
            if now['services']['worker']['image']==build['image']:
                now['services']['worker']=original['services']['worker']
                deploy_worker(now)
                healthy(old['Image'])
                print('Previous healthy worker restored through Coolify',flush=True)
            raise
        finally:
            if pause_state and not pause_state['wasPaused']:
                resumed=queue('resume')
                assert not resumed['paused'], 'Queue did not resume'
                print('Media queue resumed; preserved jobs continue automatically',flush=True)
        print(json.dumps({'deployedSha':sha,'image':build['image'],'healthy':True,
                          'existingUrlsUnchanged':verified['existingUrlsUnchanged'],
                          'queuePausedBeforeRelease':pause_state['wasPaused']}),flush=True)


if __name__=='__main__':
    try:main()
    except Exception as error:
        print(str(error),file=sys.stderr,flush=True)
        raise SystemExit(1)
