import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('checked_deploy',Path(__file__).parents[1]/'worker/checked-deploy.py')
release=importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class ReleaseGuards(unittest.TestCase):
    def test_rejects_wrong_caller_and_malformed_identity(self):
        good={'sha':'a'*40,'run_id':123,'token':'ephemeral-test-token'}
        release.validate(good,'findmy-media-deploy')
        for caller,payload in [('dev',good),('root',{**good,'sha':'main; command'}),
            ('root',{**good,'run_id':True}),('root',{**good,'token':''})]:
            with self.assertRaises(RuntimeError):release.validate(payload,caller)

    def test_stale_push_is_skipped(self):
        with patch.object(release,'github',return_value={'object':{'sha':'b'*40}}):
            self.assertFalse(release.checked_head('a'*40,123,'test'))

    def test_an_unverified_or_wrong_workflow_cannot_deploy(self):
        for run,jobs in [({'path':'.github/workflows/other.yml'},[{'name':'verify','conclusion':'success'}]),
                         ({},[{'name':'verify','conclusion':'failure'}])]:
            identity={'head_sha':'a'*40,'head_branch':'main','event':'push',
                      'path':'.github/workflows/media.yml',**run}
            replies=[{'object':{'sha':'a'*40}},identity,{'jobs':jobs}]
            with patch.object(release,'github',side_effect=replies):
                with self.assertRaises(RuntimeError):release.checked_head('a'*40,123,'test')

    def test_current_verified_main_run_can_deploy(self):
        replies=[{'object':{'sha':'a'*40}}, {'head_sha':'a'*40,'head_branch':'main','event':'push',
            'path':'.github/workflows/media.yml'}, {'jobs':[{'name':'verify','conclusion':'success'}]}]
        with patch.object(release,'github',side_effect=replies):
            self.assertTrue(release.checked_head('a'*40,123,'test'))

    def test_drain_requires_a_paused_queue_and_zero_active_jobs(self):
        with patch.object(release,'queue',return_value={'paused':True,'counts':{'active':0}}):
            release.wait_drained(1)
        with patch.object(release,'queue',return_value={'paused':False,'counts':{'active':0}}):
            with self.assertRaises(RuntimeError):release.wait_drained(1)
        with self.assertRaisesRegex(RuntimeError,'without stopping the old worker'):
            release.wait_drained(0)


if __name__=='__main__':unittest.main()
