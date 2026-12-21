"""Synthetic public releases and temporary files only; no installer is executed."""
import hashlib
import json
import tempfile
import unittest
import requests
from pathlib import Path
from unittest.mock import Mock

import app_updates as updates


INSTALLER=b'MZ'+b'fake-installer-for-tests-'*180


def release(version='0.3.1',data=INSTALLER):
    return dict(tag_name='v'+version,draft=False,prerelease=False,body='<b>Notes stay plain text</b>',assets=[dict(
        name=updates.UPDATE_ASSET,browser_download_url=updates.RELEASES_URL+'/download/v'+version+'/'+updates.UPDATE_ASSET,
        size=len(data),digest='sha256:'+hashlib.sha256(data).hexdigest())])


class Response:
    def __init__(self,data=b'',status=200,headers=None):self.data=data;self.status_code=status;self.headers=headers or {};self.closed=False
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
    def close(self):self.closed=True
    def raise_for_status(self):
        if self.status_code>=400:raise ValueError('Synthetic HTTP failure')
    def iter_content(self,size):
        for offset in range(0,len(self.data),250):yield self.data[offset:offset+250]


class AppUpdateTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory(prefix='iowo-app-update-test-')
        self.addCleanup(self.directory.cleanup)
        self.request=Mock(side_effect=lambda url,**kwargs:Response(json.dumps(release()).encode()) if url==updates.LATEST_URL else Response(INSTALLER))
        self.updater=updates.AppUpdater(self.directory.name,'0.3.0',request=self.request)

    def wait(self):
        self.updater.worker.join(5)
        self.assertFalse(self.updater.worker.is_alive())
        return self.updater.snapshot()

    def available(self):
        self.updater.check();self.assertEqual(self.wait()['status'],'available')

    def ready(self):
        self.available();self.updater.download();self.assertEqual(self.wait()['status'],'ready')

    def test_opening_and_state_reads_are_local_and_versions_compare_numerically(self):
        self.updater.snapshot();self.updater.snapshot();self.request.assert_not_called()
        self.assertGreater(updates.version_tuple('0.2.10'),updates.version_tuple('0.2.9'))
        self.assertIsNone(updates.parse_release(release('0.3.0'),'0.3.0'))
        self.assertIsNone(updates.parse_release(dict(release(),prerelease=True),'0.3.0'))
        for invalid in ['v0.3.1','0.3','0.3.1-beta','0.03.1','../0.3.1']:
            with self.assertRaises(ValueError):updates.version_tuple(invalid)

    def test_descriptor_rejects_unpublished_checksum_wrong_host_and_wrong_asset(self):
        for changes in [dict(digest=None),dict(browser_download_url='https://evil.example/setup.exe'),dict(size=-1),dict(size=True),dict(name='other.exe')]:
            payload=release();payload['assets'][0].update(changes)
            with self.assertRaises(ValueError):updates.parse_release(payload,'0.3.0')

    def test_manual_check_download_verified_cache_and_no_automatic_installation(self):
        self.ready();self.assertEqual(self.updater.installer.read_bytes(),INSTALLER)
        self.assertEqual(self.updater.snapshot()['percent'],100)
        self.assertEqual(len(self.request.call_args_list),2)
        self.assertEqual(self.updater.snapshot()['notes'],'<b>Notes stay plain text</b>')
        restarted=updates.AppUpdater(self.directory.name,'0.3.0',request=self.request)
        self.assertEqual(restarted.snapshot()['status'],'ready')
        self.assertEqual(len(self.request.call_args_list),2)
        handoff=Mock()
        restarted.install(handoff);restarted.worker.join(5)
        handoff.assert_called_once();self.assertEqual(restarted.snapshot()['status'],'installing')

    def test_changed_download_is_never_offered_or_executed_and_partial_is_removed(self):
        self.available()
        self.request.side_effect=lambda *args,**kwargs:Response(b'MZ'+b'x'*(len(INSTALLER)-2))
        self.updater.download();self.assertEqual(self.wait()['status'],'error')
        self.assertFalse(list(Path(self.directory.name).rglob('*.partial')))
        self.assertIsNone(self.updater.installer)
        with self.assertRaises(ValueError):self.updater.install(Mock())

    def test_cancellation_stops_download_and_never_installs(self):
        self.available();updater=self.updater
        class CancelResponse(Response):
            def iter_content(self,size):
                yield INSTALLER[:250]
                updater.cancel()
                yield INSTALLER[250:]
        self.request.side_effect=lambda *args,**kwargs:CancelResponse()
        self.updater.download();self.assertEqual(self.wait()['status'],'cancelled')
        self.assertFalse(list(Path(self.directory.name).rglob('*.partial')))
        self.assertFalse(list(Path(self.directory.name).rglob('*.exe')))

    def test_official_redirects_are_allowed_and_external_redirects_are_rejected(self):
        self.available()
        self.request.side_effect=[Response(status=302,headers={'Location':'https://release-assets.githubusercontent.com/file'}),Response(INSTALLER)]
        self.updater.download();self.assertEqual(self.wait()['status'],'ready')
        self.updater._set(status='available')
        self.request.side_effect=[Response(status=302,headers={'Location':'http://evil.example/setup.exe'})]
        self.updater.download();self.assertEqual(self.wait()['status'],'error')
        self.assertIn('official GitHub',self.updater.snapshot()['message'])

    def test_empty_feed_and_rate_limits_do_not_claim_an_update_or_retry(self):
        for status,expected in [(404,'unpublished'),(403,'error'),(429,'error')]:
            self.request.side_effect=lambda *args,**kwargs:Response(status=status)
            count=self.request.call_count
            self.updater.check();self.assertEqual(self.wait()['status'],expected)
            self.assertEqual(self.request.call_count,count+1)

    def test_connection_failures_explain_tls_proxy_timeout_and_offline_without_retry(self):
        for error,expected in [(requests.exceptions.SSLError('private diagnostic'),'certificate'),
                (requests.exceptions.ProxyError('private diagnostic'),'proxy'),
                (requests.Timeout('private diagnostic'),'timed out'),
                (requests.ConnectionError('private diagnostic'),'internet access')]:
            self.request.side_effect=error
            count=self.request.call_count
            self.updater.check();state=self.wait()
            self.assertEqual(state['status'],'error')
            self.assertIn(expected,state['message'])
            self.assertIn('registration still works offline',state['message'])
            self.assertNotIn('private diagnostic',state['message'])
            self.assertEqual(self.request.call_count,count+1)
            self.assertIsNot(self.request.call_args.kwargs.get('verify'),False)

    def test_tampering_after_download_is_rechecked_before_handoff(self):
        self.ready();self.updater.installer.write_bytes(b'MZ'+b'x'*(len(INSTALLER)-2))
        handoff=Mock();self.updater.install(handoff)
        self.assertEqual(self.wait()['status'],'error');handoff.assert_not_called()

    def test_oversized_or_short_download_is_removed(self):
        self.available()
        for content in [INSTALLER+b'excess',INSTALLER[:-20]]:
            self.request.side_effect=lambda *args,**kwargs:Response(content)
            self.updater.download();self.assertEqual(self.wait()['status'],'error')
            self.assertFalse(list(Path(self.directory.name).rglob('*.partial')))
