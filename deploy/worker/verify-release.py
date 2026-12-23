"""Verify a deployed worker without changing customer images or database records."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import urllib.request


def main(sha):
    release = Path('/opt/findmy/coolify-media/github/releases') / sha
    build = json.loads((release/'build-result.json').read_text())
    worker = json.loads(subprocess.check_output(['docker','inspect','worker-czud77hxrjvmataasc0mre3y']))[0]
    assert worker['State']['Health']['Status']=='healthy' and worker['Image']==build['imageId']
    assert worker['Config']['Labels']['org.opencontainers.image.revision']==sha
    assert worker['HostConfig']['RestartPolicy']['Name']=='unless-stopped'
    for name,identifier in build['preservedContainers'].items():
        actual=json.loads(subprocess.check_output(['docker','inspect',name]))[0]
        assert actual['Id']==identifier and actual['State']['Health']['Status']=='healthy'
    urls=json.loads(Path('/opt/findmy/coolify-media/github/url-baseline.json').read_text())
    for item in urls:
        with urllib.request.urlopen(item['url'],timeout=30) as r:
            data=r.read()
            assert r.status==200 and hashlib.sha256(data).hexdigest()==item['sha256']
    for url in ['http://127.0.0.1:4400/health','http://127.0.0.1:4401/health',
                'https://www.findmy.co.za/health/ready','https://preview.findmy.co.za/health/ready']:
        with urllib.request.urlopen(url,timeout=30) as r:
            assert r.status==200
    result={'sha':sha,'imageId':worker['Image'],'healthy':True,'existingUrlsUnchanged':len(urls),
            'preservedApiRedisAndIntake':True,'readinessChecks':4}
    (release/'verification.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result),flush=True)


if __name__=='__main__':
    main(sys.argv[1])
