"""Manually requested application updates from this project's public releases.

This module never contacts the registration website and contains no credentials.
Constructing it, reading its state and opening the app are local operations only.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests

REPOSITORY = 'Pijeme/district4-offline-registration'
LATEST_URL = 'https://api.github.com/repos/'+REPOSITORY+'/releases/latest'
RELEASES_URL = 'https://github.com/'+REPOSITORY+'/releases'
UPDATE_ASSET = 'IOWO-Offline-Registration-Update.exe'
MAX_INSTALLER = 1024*1024*1024
MAX_RELEASE = 2*1024*1024
BUSY = {'checking','downloading','preparing_install','installing'}


def network_error_message(error, service='website'):
    """Explain a failed manual action without exposing URLs or credentials."""
    target='GitHub updates' if service=='updates' else 'the website'
    if isinstance(error,requests.exceptions.SSLError):
        reason='The HTTPS certificate for '+target+' could not be verified. Check Windows date and time and any antivirus or proxy HTTPS inspection.'
    elif isinstance(error,requests.exceptions.ProxyError):
        reason='The configured proxy could not connect to '+target+'. Check Windows and network proxy settings.'
    elif isinstance(error,requests.Timeout):
        reason='The connection to '+target+' timed out.'
    else:
        reason='Could not connect to '+target+'. Check that the laptop has internet access.'
    return reason+' Local registration still works offline. Retry this action manually when internet is available.'


def version_tuple(value):
    if not isinstance(value,str) or not re.fullmatch(r'(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})',value):
        raise ValueError('Update versions must use major.minor.patch.')
    return tuple(map(int,value.split('.')))


def validate_release(info, current):
    if not isinstance(info,dict):raise ValueError('The release information is invalid.')
    version=info.get('version')
    if version_tuple(version)<=version_tuple(current):raise ValueError('This is not a newer application version.')
    expected=RELEASES_URL+'/download/v'+version+'/'+UPDATE_ASSET
    if info.get('url')!=expected or not re.fullmatch(r'[a-f0-9]{64}',str(info.get('sha256',''))):
        raise ValueError('The update must come from the official release with a SHA-256 checksum.')
    size=info.get('size')
    if type(size) is not int or not 1024<=size<=MAX_INSTALLER:raise ValueError('The update installer size is unsupported.')
    return dict(version=version,url=expected,sha256=info['sha256'],size=size,
        notes=str(info.get('notes',''))[:16000],release_url=RELEASES_URL+'/tag/v'+version)


def parse_release(payload, current):
    if not isinstance(payload,dict):raise ValueError('GitHub returned invalid release information.')
    if payload.get('draft') or payload.get('prerelease'):return None
    tag=payload.get('tag_name','')
    if not isinstance(tag,str) or not tag.startswith('v'):raise ValueError('Published updates must use a vmajor.minor.patch tag.')
    version=tag[1:]
    if version_tuple(version)<=version_tuple(current):return None
    assets=payload.get('assets',[])
    if not isinstance(assets,list):raise ValueError('The release does not have a valid installer list.')
    matches=[asset for asset in assets if isinstance(asset,dict) and asset.get('name')==UPDATE_ASSET]
    if len(matches)!=1:raise ValueError('A newer release exists, but its update installer has not been published yet.')
    asset=matches[0]
    digest=asset.get('digest','')
    if not isinstance(digest,str) or not re.fullmatch(r'sha256:[a-fA-F0-9]{64}',digest):
        raise ValueError('GitHub has not supplied a checksum for this update. Ask the publisher to upload it again.')
    return validate_release(dict(version=version,url=asset.get('browser_download_url'),size=asset.get('size'),
        sha256=digest[7:].lower(),notes=payload.get('body') or ''),current)


def verify_installer(path, release):
    path=Path(path)
    if not path.is_file() or path.stat().st_size!=release['size']:raise ValueError('The update is incomplete or has changed. Download it again.')
    with path.open('rb') as stream:
        if stream.read(2)!=b'MZ':raise ValueError('The update is not a Windows installer.')
        stream.seek(0)
        digest=hashlib.file_digest(stream,'sha256').hexdigest()
    if digest!=release['sha256']:raise ValueError('Update checksum verification failed. The file will not be installed.')


class Cancelled(Exception):
    pass


class AppUpdater:
    def __init__(self, data_root, current, request=None):
        self.root=Path(data_root)/'updates'
        self.current=current
        self.request=request or requests.get
        self.guard=threading.RLock()
        self.cancel_event=threading.Event()
        self.worker=None
        self.release=None
        self.installer=None
        self.state=dict(status='idle',current_version=current,message='Choose Check for updates when you are ready.',
            version='',notes='',downloaded=0,total=0,percent=0)
        self._restore_ready()
        try:
            result=json.loads((self.root/'last-result.json').read_text(encoding='utf-8-sig'))
            if result.get('ok') and result.get('version')==current:
                self.state['message']='Updated to '+current+'. Choose Check for updates when you are ready.'
            elif result.get('ok') is False:
                self.state['message']='The previous update did not finish; your previous version is available. '+str(result.get('message',''))[:500]
        except (OSError,ValueError,AttributeError):pass

    def snapshot(self):
        with self.guard:return dict(self.state)

    def _set(self, **values):
        with self.guard:self.state.update(values)

    def _target(self, release):
        return self.root/('v'+release['version'])/UPDATE_ASSET

    def _restore_ready(self):
        try:
            saved=json.loads((self.root/'ready.json').read_text(encoding='utf-8'))
            release=validate_release(saved,self.current)
            target=self._target(release)
            verify_installer(target,release)
            self.release,self.installer=release,target
            self._set(status='ready',version=release['version'],notes=release['notes'],downloaded=release['size'],
                total=release['size'],percent=100,message='A verified update is ready. Choose Install and restart when registration is finished.')
        except (OSError,ValueError,TypeError):pass

    def _begin(self, status, operation, message):
        with self.guard:
            if self.state['status'] in BUSY:raise ValueError('Wait for the current update action or cancel it first.')
            self.cancel_event.clear()
            self.state.update(status=status,message=message)
            def run():
                try:operation()
                except Cancelled:self._set(status='cancelled',message='Update cancelled. Your installed application and registrations are unchanged.')
                except (OSError,ValueError,requests.RequestException) as error:
                    if self.cancel_event.is_set():self._set(status='cancelled',message='Update cancelled. Your installed application and registrations are unchanged.')
                    else:self._set(status='error',message=str(error) if not isinstance(error,requests.RequestException) else network_error_message(error,'updates'))
                except Exception:
                    self._set(status='error',message='The update action could not finish. Your installed version is still available; try again manually.')
            self.worker=threading.Thread(target=run,name='iowo-manual-app-update',daemon=True)
            self.worker.start()

    def _cancelled(self):
        if self.cancel_event.is_set():raise Cancelled()

    def _response(self, url, *, download=False):
        allowed={'github.com','release-assets.githubusercontent.com','objects.githubusercontent.com'} if download else {'api.github.com'}
        for _ in range(5):
            self._cancelled()
            parsed=urlsplit(url)
            if parsed.scheme!='https' or parsed.hostname not in allowed or parsed.username or parsed.password or parsed.port not in (None,443):
                raise ValueError('The update redirected outside the official GitHub download service.')
            response=self.request(url,stream=True,allow_redirects=False,timeout=(8,20),headers={
                'User-Agent':'IOWO-Offline-Registration/'+self.current,
                'Accept':'application/octet-stream' if download else 'application/vnd.github+json',
                'X-GitHub-Api-Version':'2022-11-28'})
            if response.status_code in (301,302,303,307,308):
                location=response.headers.get('Location','')
                response.close()
                if not location:raise ValueError('GitHub returned an empty download redirect.')
                url=urljoin(url,location)
                continue
            return response
        raise ValueError('GitHub returned too many update redirects.')

    def check(self):
        def work():
            with self.guard:
                self.release=None;self.installer=None
                self.state.update(version='',notes='',downloaded=0,total=0,percent=0)
            with self._response(LATEST_URL) as response:
                self._cancelled()
                if response.status_code==404:
                    self._set(status='unpublished',message='No public application updates have been published yet. Your installed version is ready to use.');return
                if response.status_code in (403,429):raise ValueError('GitHub update checks are temporarily limited. Try again later.')
                response.raise_for_status()
                content=bytearray()
                for chunk in response.iter_content(65536):
                    self._cancelled();content.extend(chunk)
                    if len(content)>MAX_RELEASE:raise ValueError('The release response is too large.')
            self._cancelled()
            release=parse_release(json.loads(content),self.current)
            with self.guard:
                self.release=release
                if release:self.state.update(status='available',version=release['version'],notes=release['notes'],total=release['size'],message='Version '+release['version']+' is available. Review its notes, then choose Download update.')
                else:self.state.update(status='current',message='You are using the latest published version.')
        self._begin('checking',work,'Checking the official GitHub release...')

    def download(self):
        with self.guard:
            release=validate_release(self.release,self.current)
        def work():
            target=self._target(release);target.parent.mkdir(parents=True,exist_ok=True)
            partial=target.with_suffix('.partial')
            self._set(downloaded=0,total=release['size'],percent=0)
            try:
                with self._response(release['url'],download=True) as response:
                    response.raise_for_status()
                    written=0
                    with partial.open('wb') as output:
                        for chunk in response.iter_content(65536):
                            self._cancelled()
                            if not chunk:continue
                            written+=len(chunk)
                            if written>release['size']:raise ValueError('The download exceeded its published size.')
                            output.write(chunk)
                            self._set(downloaded=written,percent=min(99,int(written*100/release['size'])),
                                message='Downloading version '+release['version']+'...')
                self._cancelled()
                self._set(message='Verifying the downloaded installer...')
                verify_installer(partial,release)
                self._cancelled()
                os.replace(partial,target)
                cache=self.root/'ready.json'
                temporary=cache.with_suffix('.tmp')
                temporary.write_text(json.dumps(release),encoding='utf-8');os.replace(temporary,cache)
                self.installer=target
                self._set(status='ready',percent=100,message='Download verified. Choose Install and restart after registration and printing are finished.')
            finally:partial.unlink(missing_ok=True)
        self._begin('downloading',work,'Preparing your requested update download...')

    def cancel(self):
        with self.guard:
            if self.state['status'] not in {'checking','downloading'}:raise ValueError('There is no update check or download to cancel.')
            self.cancel_event.set()
            self.state['message']='Cancelling the update action...'

    def install(self, handoff):
        with self.guard:
            if self.state['status']!='ready':raise ValueError('Download and verify an update before installing.')
            release=validate_release(self.release,self.current)
            target=self._target(release)
        def work():
            verify_installer(target,release)
            self._set(message='Creating a local recovery backup before installation...')
            handoff(target,release)
            self._set(status='installing',message='Closing the application to install the verified update and restart...')
        self._begin('preparing_install',work,'Checking the update and preparing a recovery backup...')
