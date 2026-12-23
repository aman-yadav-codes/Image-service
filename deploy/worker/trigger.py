"""Send the checked release identity and ephemeral token over verified SSH stdin."""
import json
import os
from pathlib import Path
import re
import subprocess

sha = os.environ['RELEASE_SHA']
run_id = os.environ['RELEASE_RUN_ID']
if not re.fullmatch(r'[a-f0-9]{40}', sha) or not run_id.isdigit():
    raise SystemExit('Invalid release identity')
payload = json.dumps({'sha': sha, 'run_id': int(run_id), 'token': os.environ['GH_TOKEN']}).encode()
result = subprocess.run(['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes',
    '-o', 'StrictHostKeyChecking=yes', '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=4',
    '-o', 'UserKnownHostsFile=' + str(Path(__file__).with_name('known_hosts')),
    '-i', os.environ['MEDIA_DEPLOY_KEY_PATH'], 'findmy-media-deploy@154.65.104.201', 'deploy'],
    input=payload, timeout=2300)
raise SystemExit(result.returncode)
