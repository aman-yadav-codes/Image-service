"""Pause/drain/resume only the existing media queue; never deletes or retries jobs."""
import json
import subprocess
import sys

ACTIONS={'pause','status','resume'}


def main(action):
    assert action in ACTIONS
    script='''const {mediaQueue}=require("/app/dist/queues/mediaQueue.js");
      (async()=>{
        const wasPaused=await mediaQueue.isPaused();
        if(ACTION==="pause")await mediaQueue.pause();
        if(ACTION==="resume")await mediaQueue.resume();
        const counts=await mediaQueue.getJobCounts("waiting","active","paused","delayed");
        console.log(JSON.stringify({wasPaused,paused:await mediaQueue.isPaused(),counts}));
        await mediaQueue.close();process.exit(0);
      })().catch(()=>process.exit(1));'''.replace('ACTION',json.dumps(action))
    result=subprocess.run(['docker','exec','-e','LOG_LEVEL=silent',
        'worker-czud77hxrjvmataasc0mre3y','node','-e',script],capture_output=True,timeout=30)
    if result.returncode:raise RuntimeError('Media queue control failed; job contents withheld')
    state=json.loads(result.stdout)
    print(json.dumps(state),flush=True)


if __name__=='__main__':main(sys.argv[1])
