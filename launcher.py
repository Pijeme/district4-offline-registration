"""Native Windows preparation screen, local HTTPS hosting and recovery.

Run --preview for the splash design only; --self-test never changes networking.
Hotspot and firewall changes happen only in the normal user-launched application.
"""
from __future__ import annotations

import argparse
import ctypes
import errno
import hashlib
import ipaddress
import io
import json
import logging
import os
import plistlib
import queue
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
import app_updates
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import HTTPSHandler, ProxyHandler, build_opener

from PIL import Image, ImageTk

ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
TITLE = 'IOWO District 4 · Offline Registration'
APP_VERSION='0.3.15'


def acquire_application_lock(path):
    """Lock before accessing the byte: Windows denies reads of a locked region."""
    import msvcrt
    handle=open(path,'a+b')
    try:
        # Windows permits locking beyond EOF, including a new, empty lock file.
        # Never read, truncate or replace this file before obtaining the lock.
        handle.seek(0)
        msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
    except OSError as exc:
        handle.close()
        if exc.errno in (errno.EACCES,errno.EAGAIN,errno.EDEADLK):
            raise RuntimeError('The registration software is already running. Open its existing window, or close it before opening this version.') from exc
        raise
    except BaseException:
        handle.close()
        raise
    return handle


def startup_error_message(exc, log_path):
    if isinstance(exc,PermissionError):
        message='Windows denied access to '+str(exc.filename or 'a required application file')+'. Check that your Windows account can access this file and the registration data folder.'
    else:
        message=str(exc)
    return message+'\n\nDetails: '+str(log_path)+'\nYour registration data is retained.'


def local_health(url,ca_file):
    # A system/browser proxy must never route preparation checks off the laptop.
    context=ssl.create_default_context(cafile=str(ca_file))
    opener=build_opener(ProxyHandler({}),HTTPSHandler(context=context))
    with opener.open(url,timeout=5) as response:
        return json.load(response)


def windows_info(action='Inspect', **options):
    if os.name != 'nt':
        return dict(ok=False, error='Hotspot preparation is available on Windows only.', addresses=[])
    command = ['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
               '-File',str(ROOT/'windows_setup.ps1'),'-Action',action]
    for key,value in options.items():
        command.extend(['-'+key,str(value)])
    try:
        result=subprocess.run(command,capture_output=True,text=True,encoding='utf-8',errors='replace',
                              timeout=120 if action=='RepairFirewall' else 8 if action in ('Printers','Clients') else 45,creationflags=subprocess.CREATE_NO_WINDOW)
    except (subprocess.TimeoutExpired,OSError):
        if action=='Clients':return dict(ok=False,error='Windows could not refresh connected devices. The check will retry.',devices=[])
        return dict(ok=False,error='Windows printer check is unavailable; connect the printer later.' if action=='Printers' else 'Windows firewall repair did not finish. Approve the Windows prompt, then choose Verify firewall or retry.' if action=='RepairFirewall' else 'Windows hotspot check did not finish. Retry or open hotspot settings.',addresses=[])
    if result.returncode:
        return dict(ok=False,error='Windows preparation helper failed. Open Mobile hotspot settings and retry.',addresses=[])
    try:
        return json.loads(result.stdout.strip().lstrip('\ufeff'))
    except ValueError:
        return dict(ok=False,error='Windows returned an unreadable hotspot status. Retry or open hotspot settings.',addresses=[])


def windows_print_job(payload, directory):
    """Show printer settings in a separate desktop process, then spool this batch."""
    if os.name!='nt':return dict(ok=False,error='Native printing requires Windows.')
    request_path=Path(directory)/'request.json'
    request_path.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
    with subprocess.Popen(['powershell.exe','-NoProfile','-STA','-ExecutionPolicy','Bypass',
        '-File',str(ROOT/'windows_print.ps1'),'-RequestPath',str(request_path)],
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8',errors='replace',
        creationflags=subprocess.CREATE_NO_WINDOW) as process:
        # Windows foreground permission belongs to the app the user clicked.
        # Grant it only to this batch's helper, never to every process.
        try:ctypes.windll.user32.AllowSetForegroundWindow(process.pid)
        except (AttributeError,OSError):pass
        output,_=process.communicate()
    # No timeout/retry: a slow driver must never cause duplicate submission.
    try:return json.loads(output.strip().lstrip('\ufeff'))
    except ValueError:return dict(ok=False,error='Windows did not confirm submission. Check the printer before retrying.')


def ensure_certificates(data_dir, addresses):
    """Keep a per-laptop CA; renew the server certificate when its IP changes."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    folder=Path(data_dir)/'certificates'
    folder.mkdir(parents=True,exist_ok=True)
    ca_key_path,ca_path=folder/'root-key.pem',folder/'root.pem'
    instant=datetime.now(timezone.utc)
    if ca_key_path.exists() and ca_path.exists():
        ca_key=serialization.load_pem_private_key(ca_key_path.read_bytes(),password=None)
        ca=x509.load_pem_x509_certificate(ca_path.read_bytes())
        if ca.not_valid_after_utc<instant+timedelta(days=30):
            raise ValueError('The laptop trust certificate is expiring. Renew it and prepare the phone certificates before registration.')
    else:
        ca_key=ec.generate_private_key(ec.SECP256R1())
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'IOWO Offline Registration · This Laptop')])
        ca=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(ca_key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(instant-timedelta(days=1))
            .not_valid_after(instant+timedelta(days=3650)).add_extension(x509.BasicConstraints(ca=True,path_length=0),critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),critical=False)
            .add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,key_encipherment=False,
                data_encipherment=False,key_agreement=False,key_cert_sign=True,crl_sign=True,
                encipher_only=False,decipher_only=False),critical=True).sign(ca_key,hashes.SHA256()))
        ca_key_path.write_bytes(ca_key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (folder/'root.cer').write_bytes(ca.public_bytes(serialization.Encoding.DER))
    (folder/'IOWO-Laptop-Trust.mobileconfig').write_bytes(plistlib.dumps(dict(
        PayloadContent=[dict(PayloadType='com.apple.security.root',PayloadVersion=1,
            PayloadIdentifier='org.iowod4.offline.root',PayloadUUID=str(uuid.uuid4()),
            PayloadDisplayName='IOWO Registration Laptop Certificate',PayloadContent=ca.public_bytes(serialization.Encoding.DER))],
        PayloadType='Configuration',PayloadVersion=1,PayloadIdentifier='org.iowod4.offline.trust',
        PayloadUUID=str(uuid.uuid4()),PayloadDisplayName='IOWO Offline Registration',
        PayloadDescription='Trust only the registration laptop used by your event team.')))
    cert_path,key_path=folder/'server.pem',folder/'server-key.pem'
    ips=sorted({str(ipaddress.ip_address(address)) for address in ['127.0.0.1',*addresses]})
    reuse=False
    if cert_path.exists() and key_path.exists():
        saved=x509.load_pem_x509_certificate(cert_path.read_bytes())
        actual={str(ip) for ip in saved.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)}
        reuse=actual==set(ips) and saved.not_valid_after_utc>instant+timedelta(days=7) and saved.issuer==ca.subject
    if not reuse:
        key=ec.generate_private_key(ec.SECP256R1())
        cert=(x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'IOWO Registration Laptop')]))
              .issuer_name(ca.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
              .not_valid_before(instant-timedelta(days=1)).not_valid_after(instant+timedelta(days=365))
              .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost'),*[x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips]]),critical=False)
              .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),critical=False)
              .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),critical=False)
              .add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,key_encipherment=False,
                  data_encipherment=False,key_agreement=False,key_cert_sign=False,crl_sign=False,
                  encipher_only=False,decipher_only=False),critical=True)
              .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),critical=False).sign(ca_key,hashes.SHA256()))
        key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return dict(root=folder/'root.cer',ca=ca_path,certificate=cert_path,key=key_path,
                fingerprint=ca.fingerprint(hashes.SHA256()).hex())


def make_setup_application(core):
    """HTTP is restricted to certificate onboarding, never attendee/admin data."""
    from flask import Flask, abort, send_file
    setup=Flask('iowo_device_preparation')

    @setup.get('/')
    @setup.get('/connect')
    def instructions():
        return '''<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>Prepare your phone</title>
        <style>body{font:16px/1.7 system-ui;background:#edf2f8;color:#18314e;margin:0;padding:28px}main{max-width:600px;margin:auto;background:white;padding:26px;border-radius:18px}a{display:block;padding:14px;background:#153d6d;color:white;margin:16px 0;border-radius:8px;text-align:center;text-decoration:none}small{color:#657890}</style></head><body><main><h1>Prepare your registration phone</h1><p>The event team must help you trust this laptop before using the live camera.</p>
        <a href="/trust/ios.mobileconfig">iPhone / iPad: download trust profile</a><p>Open Settings → Profile Downloaded → Install. Then Settings → General → About → Certificate Trust Settings, and enable full trust for the IOWO laptop certificate.</p>
        <a href="/trust/root.cer">Android: download laptop certificate</a><p>In your phone’s security settings, install this as a CA certificate. Menu names differ by phone. Ask the event administrator to verify the certificate fingerprint shown on the laptop.</p><p>After preparation, scan the laptop’s <strong>Open Registration System</strong> QR again.</p><small>This setup page contains no attendee information. Install this certificate only when you trust the event laptop and its operator.</small></main></body></html>'''

    @setup.get('/trust/<kind>')
    def certificate(kind):
        if kind=='root.cer':
            return send_file(Path(core.data_path('certificates/root.cer')),mimetype='application/x-x509-ca-cert',as_attachment=True,download_name='IOWO-Laptop-Root.cer')
        if kind=='ios.mobileconfig':
            return send_file(Path(core.data_path('certificates/IOWO-Laptop-Trust.mobileconfig')),mimetype='application/x-apple-aspen-config',as_attachment=True,download_name='IOWO-Laptop-Trust.mobileconfig')
        abort(404)
    return setup


def start_server(application,address,port,certificates=None):
    from cheroot.wsgi import Server
    from cheroot.ssl.builtin import BuiltinSSLAdapter
    from cheroot.server import HTTPConnection
    server=Server((address,port),application,numthreads=16,request_queue_size=32,timeout=30)
    if certificates:
        class WorkerTLSAdapter(BuiltinSSLAdapter):
            def wrap(self, sock):
                # A speculative browser TCP connection must not block accept()
                # and leave every subsequent TLS handshake waiting behind it.
                return self.context.wrap_socket(sock,server_side=True,do_handshake_on_connect=False), {}

        class WorkerTLSConnection(HTTPConnection):
            def communicate(self):
                if not getattr(self,'tls_ready',False):
                    try:
                        self.socket.settimeout(3)
                        self.socket.do_handshake()
                        self.ssl_env=server.ssl_adapter.get_environ(self.socket)
                        self.tls_ready=True
                    except (OSError,ssl.SSLError):
                        return False
                    finally:
                        self.socket.settimeout(server.timeout)
                return super().communicate()

        server.ssl_adapter=WorkerTLSAdapter(str(certificates['certificate']),str(certificates['key']))
        server.ConnectionClass=WorkerTLSConnection
    errors=[]
    def serve():
        try:
            server.start()
        except Exception as exc:
            errors.append(exc)
    thread=threading.Thread(target=serve,name='iowo-local-server',daemon=True)
    thread.start()
    deadline=time.monotonic()+10
    while time.monotonic()<deadline:
        if errors:
            raise errors[0]
        if server.ready:
            return server
        time.sleep(.05)
    raise RuntimeError('Local server did not become ready. Check whether its port is already occupied.')


def apply_pending_restore(core):
    pending=Path(core.data_path('restore-pending.zip'))
    if not pending.exists():
        return False
    import sqlite3
    import zipfile
    core.validate_backup(pending)
    with core.app.app_context():
        core.initialize_storage()
        if Path(core.app.config['DATABASE']).exists():
            core.create_backup()
    # No listeners have started, and the application lock excludes another instance.
    with tempfile.TemporaryDirectory(prefix='iowo-restore-') as directory,zipfile.ZipFile(pending) as archive:
        source_path=Path(directory)/'registration.db'
        source_path.write_bytes(archive.read('registration.db'))
        manifest=json.loads(archive.read('manifest.json'))
        for filename in manifest['images']:
            core.event_asset_write(archive.read('event_assets/'+filename))
        with closing(sqlite3.connect(source_path)) as source,closing(sqlite3.connect(core.app.config['DATABASE'])) as destination:
            source.backup(destination)
            destination.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    settings=core.load_settings()
    settings['secret_key']=uuid.uuid4().hex+uuid.uuid4().hex
    core.save_settings(settings)
    core.app.secret_key=settings['secret_key']
    pending.unlink()
    return True


def qr_picture(text,size=220):
    from reportlab.graphics.barcode.qrencoder import QRCode,QRErrorCorrectLevel
    from PIL import ImageDraw
    code=QRCode(None,QRErrorCorrectLevel.M)
    code.addData(text)
    code.make()
    count=code.moduleCount+8
    scale=max(2,size//count)
    picture=Image.new('RGB',(count*scale,)*2,'white')
    draw=ImageDraw.Draw(picture)
    for y,row in enumerate(code.modules):
        for x,dark in enumerate(row):
            if dark:
                draw.rectangle(((x+4)*scale,(y+4)*scale,(x+5)*scale-1,(y+5)*scale-1),fill='#061c38')
    return picture.resize((size,size),Image.Resampling.NEAREST)


def wifi_payload(ssid,password,authentication='WPA',hidden=False):
    escape=lambda value: ''.join('\\'+character if character in '\\;,:"' else character for character in value)
    if authentication not in ('WPA','WEP','nopass'):raise ValueError('Unsupported Wi-Fi authentication.')
    return 'WIFI:T:'+authentication+';S:'+escape(ssid)+';P:'+escape(password)+(';'+'H:true' if hidden else '')+';;'


def wifi_profile_details(document):
    """Return shareable credentials only for a current personal/open WLAN profile."""
    import xml.etree.ElementTree as ET
    root=ET.fromstring(document)
    namespace={'w':'http://www.microsoft.com/networking/WLAN/profile/v1'}
    value=lambda path:root.findtext(path,default='',namespaces=namespace)
    ssid=value('w:SSIDConfig/w:SSID/w:name')
    security='w:MSM/w:security/'
    auth=value(security+'w:authEncryption/w:authentication')
    encryption=value(security+'w:authEncryption/w:encryption')
    password=value(security+'w:sharedKey/w:keyMaterial')
    protected=value(security+'w:sharedKey/w:protected')
    personal=auth in ('WPAPSK','WPA2PSK','WPA3SAE','WPA3SAEEXT')
    open_network=auth=='open' and encryption=='none'
    wep=auth in ('open','shared') and encryption=='WEP'
    shareable=bool(ssid and (open_network or ((personal or wep) and password and protected=='false')))
    return dict(ssid=ssid,password=password if shareable else '',wifi_qr_available=shareable,
                wifi_auth='nopass' if open_network else 'WEP' if wep else 'WPA',
                wifi_hidden=value('w:SSIDConfig/w:nonBroadcast')=='true')


def current_wifi_details(interface_guid):
    """Read the selected adapter's *connected* WLAN profile into memory only.

    Native WLAN avoids localized netsh output and plaintext export files. Windows
    may deny profile/key access; callers then show manual network instructions.
    https://learn.microsoft.com/windows/win32/api/wlanapi/nf-wlanapi-wlangetprofile
    """
    if os.name!='nt' or not interface_guid:return {}
    from ctypes import wintypes as wt
    handle=wt.HANDLE();connection=ctypes.c_void_p();profile=ctypes.c_void_p()
    api=ctypes.WinDLL('wlanapi')
    api.WlanOpenHandle.argtypes=[wt.DWORD,ctypes.c_void_p,ctypes.POINTER(wt.DWORD),ctypes.POINTER(wt.HANDLE)]
    api.WlanQueryInterface.argtypes=[wt.HANDLE,ctypes.c_void_p,wt.DWORD,ctypes.c_void_p,ctypes.POINTER(wt.DWORD),ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(wt.DWORD)]
    api.WlanGetProfile.argtypes=[wt.HANDLE,ctypes.c_void_p,wt.LPCWSTR,ctypes.c_void_p,ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(wt.DWORD),ctypes.POINTER(wt.DWORD)]
    api.WlanFreeMemory.argtypes=[ctypes.c_void_p]
    api.WlanCloseHandle.argtypes=[wt.HANDLE,ctypes.c_void_p]
    try:
        guid=ctypes.create_string_buffer(uuid.UUID(str(interface_guid).strip('{}')).bytes_le)
        version=wt.DWORD();size=wt.DWORD();opcode=wt.DWORD();flags=wt.DWORD(4);access=wt.DWORD()
        if api.WlanOpenHandle(2,None,ctypes.byref(version),ctypes.byref(handle)):return {}
        if api.WlanQueryInterface(handle,guid,7,None,ctypes.byref(size),ctypes.byref(connection),ctypes.byref(opcode)):return {}
        # WLAN_CONNECTION_ATTRIBUTES begins with two DWORD enums and WCHAR[256].
        if size.value<520:return {}
        profile_name=ctypes.wstring_at(connection.value+8,256).split('\0',1)[0]
        if not profile_name:return {}
        if api.WlanGetProfile(handle,guid,profile_name,None,ctypes.byref(profile),ctypes.byref(flags),ctypes.byref(access)):return {}
        return wifi_profile_details(ctypes.wstring_at(profile))
    except Exception:return {}
    finally:
        if connection.value:api.WlanFreeMemory(connection)
        if profile.value:api.WlanFreeMemory(profile)
        if handle.value:api.WlanCloseHandle(handle,None)


def setup_items(result):
    items=[]
    if not result.get('password_ready'):
        items.append('set your local Admin password')
    if not result.get('hotspot_ready'):
        items.append('enable the laptop hotspot')
    elif not result.get('firewall_ready'):
        items.append('allow phone access through Windows Firewall')
    if not result.get('event_ready'):
        items.append('create or download an event in Admin')
    return items


def preparation_summary(result):
    missing=setup_items(result)
    if missing:
        return 'Setup needed: '+'; '.join(missing)+'.'
    return 'Ready. Open Admin or connect your phones. Online synchronization stays manual.'


class PreparationWindow:
    def __init__(self,root,preview=False,capture=None):
        import tkinter as tk
        from tkinter import ttk
        self.root,self.preview,self.capture=root,preview,capture
        self.messages=queue.Queue()
        self.core=None
        self.servers={}
        self.details=[]
        self.network={}
        self.certificates=None
        self.preparing=False
        self.result={}
        self.target_progress=0
        self.progress=0.0
        self.stripe_offset=0
        self.qr_images=[]
        self.lock_handle=None
        self.closed=False
        self.dashboard_visible=False
        self.current_page='home'
        self.root.title(TITLE)
        with Image.open(ROOT/'static/img/logo.png') as logo:
            self.window_icon=ImageTk.PhotoImage(logo.copy())
        self.root.iconphoto(True,self.window_icon)
        self.root.configure(bg='#071b35')
        screen_width,screen_height=root.winfo_screenwidth(),root.winfo_screenheight()
        self.width=min(1240,screen_width-70,int((screen_height-200)*1672/941))
        self.height=round(self.width*941/1672)
        root.resizable(False,False)
        root.geometry(f'{self.width}x{self.height+82}+{(screen_width-self.width)//2}+{max(20,(screen_height-self.height-82)//2)}')
        self.canvas=tk.Canvas(root,width=self.width,height=self.height,highlightthickness=0,bg='#071b35')
        self.canvas.pack()
        with Image.open(ROOT/'static/splash.png') as source:
            self.art=ImageTk.PhotoImage(source.resize((self.width,self.height),Image.Resampling.LANCZOS))
        self.canvas.create_image(0,0,image=self.art,anchor='nw')
        self.progress_text='Preparing your registration system…'
        panel=self.splash_panel=tk.Frame(root,bg='#071b35',padx=18,pady=9)
        panel.pack(fill='both',expand=True)
        self.summary=tk.StringVar(value='Your registrations stay on this laptop. Online synchronization is always manual.')
        tk.Label(panel,textvariable=self.summary,bg='#071b35',fg='#d5e4f5',font=('Segoe UI',10),anchor='w',justify='left',wraplength=self.width-40).pack(fill='x',pady=(0,9))
        self.address=tk.StringVar(value='Checking storage, hotspot, and local server…')
        tk.Label(panel,textvariable=self.address,bg='#071b35',fg='#87b7dc',font=('Segoe UI',9),anchor='w').pack(fill='x',pady=(0,10))
        style=ttk.Style()
        style.theme_use('clam')
        style.configure('IOWO.TButton',font=('Segoe UI',9),padding=(10,8),background='#133d65',foreground='#eef7ff',borderwidth=0)
        style.map('IOWO.TButton',background=[('active','#1b568b')],foreground=[('disabled','#71879c')])
        self.build_dashboard()
        self.open_button.state(['disabled'])
        self.connect_button.state(['disabled'])
        self.root.protocol('WM_DELETE_WINDOW',self.close)
        self.root.after(50,self.poll)
        self.root.after(50,self.animate)
        self.root.after(250,self.prepare)
        if capture:
            self.root.after(3500,self.capture_preview)

    def capture_preview(self):
        from PIL import ImageGrab
        self.root.update_idletasks()
        x,y=self.root.winfo_rootx(),self.root.winfo_rooty()
        ImageGrab.grab(bbox=(x,y,x+self.root.winfo_width(),y+self.root.winfo_height())).save(self.capture)
        if self.preview:
            self.root.after(300,self.close)

    def rounded(self,x0,y0,x1,y1,radius,**kwargs):
        points=[x0+radius,y0,x1-radius,y0,x1,y0,x1,y0+radius,x1,y1-radius,x1,y1,
                x1-radius,y1,x0+radius,y1,x0,y1,x0,y1-radius,x0,y0+radius,x0,y0]
        return self.canvas.create_polygon(points,smooth=True,**kwargs)

    def animate(self):
        if self.closed:return
        if self.dashboard_visible:
            self.root.after(100,self.animate)
            return
        difference=self.target_progress-self.progress
        self.progress+=difference*.14 if abs(difference)>.1 else difference
        self.stripe_offset=(self.stripe_offset+2)%28
        c,w,h=self.canvas,self.width,self.height
        c.delete('live-progress')
        # Keep the reference artwork unchanged; replace its pictured loading region
        # with an actual native control drawn at the same position.
        c.create_rectangle(w*.241,h*.714,w*.763,h*.816,fill='#09182d',outline='',tags='live-progress')
        c.create_text(w*.251,h*.742,text=self.progress_text,anchor='w',fill='white',
                      font=('Segoe UI',max(10,round(w*.014)),'bold'),tags='live-progress')
        c.create_text(w*.751,h*.742,text=str(round(self.progress))+'%',anchor='e',fill='white',
                      font=('Segoe UI',max(12,round(w*.016)),'bold'),tags='live-progress')
        x0,x1,y0,y1=w*.247,w*.754,h*.767,h*.804
        radius=(y1-y0)/2
        self.rounded(x0-2,y0-2,x1+2,y1+2,radius,fill='#dff3ff',outline='#92c9ff',width=1,tags='live-progress')
        self.rounded(x0,y0,x1,y1,radius,fill='#071b37',outline='#0d416b',width=1,tags='live-progress')
        fill_end=x0+max(0,x1-x0)*self.progress/100
        if fill_end-x0>3:
            self.rounded(x0+2,y0+2,fill_end-2,y1-2,min(radius,max(1,(fill_end-x0)/2)),fill='#00c9ff',outline='',tags='live-progress')
            for x in range(round(x0)-28,round(fill_end),28):
                left=max(x0+3,x+self.stripe_offset)
                right=min(fill_end-3,x+self.stripe_offset+13)
                if right>left:
                    c.create_polygon(left,y1-3,right,y1-3,min(fill_end-3,right+14),y0+3,min(fill_end-3,left+14),y0+3,fill='#00f0ed',outline='',tags='live-progress')
            c.create_line(x0+radius,y0+4,max(x0+radius,fill_end-4),y0+4,fill='#d6ffff',width=2,tags='live-progress')
        self.root.after(45,self.animate)

    def emit(self,percent,text,label=None,ok=True,detail=''):
        self.messages.put(('progress',percent,text))
        if label:
            self.messages.put(('detail',label,ok,detail or text))

    def prepare(self):
        if self.preparing:return
        self.preparing=True
        self.retry_button.state(['disabled'])
        self.details=[]
        if self.preview:
            def preview_run():
                for percent,text in [(10,'Checking local database…'),(26,'Preparing event and ID artwork…'),(45,'Preparing laptop hotspot…'),(67,'Preparing secure phone connections…')]:
                    self.emit(percent,text,'Preview',True,'Design preview only. No system settings are changed.')
                    time.sleep(.45)
                self.messages.put(('preview_ready',))
            threading.Thread(target=preview_run,daemon=True).start()
        else:
            threading.Thread(target=self.prepare_worker,name='iowo-preparation',daemon=True).start()

    def prepare_worker(self):
        try:
            import app as core
            self.core=core
            if self.lock_handle is None:
                self.lock_handle=acquire_application_lock(core.data_path('application.lock'))
            self.emit(8,'Checking your local data…')
            if not self.servers:
                apply_pending_restore(core)
            with core.app.app_context():
                core.initialize_storage()
                if core.get_db().execute('PRAGMA quick_check').fetchone()[0]!='ok':
                    raise RuntimeError('Database check failed. Use Restore backup before opening registration.')
                event=core.event_current()
                count=core.get_db().execute("SELECT COUNT(*) FROM event_attendees WHERE complete=1 AND deleted_at='' ").fetchone()[0]
                if event:
                    core.event_background_path(dict(event))
            self.emit(24,'Database and ID artwork ready','Local data',True,str(count)+' completed registrations preserved. '+('Event: '+event['name'] if event else 'Create or download an event in Admin.'))
            self.emit(30,'Preparing the laptop hotspot…')
            settings=core.load_settings()
            port=int(settings.get('port',5443))
            self.network=windows_info('Start',SecurePort=port,ProgramPath=str(Path(sys.executable).resolve()))
            addresses=[item['IPAddress'] for item in self.network.get('addresses',[])]
            for address in addresses:
                if not ipaddress.ip_address(address).is_private:
                    raise RuntimeError('Detected hotspot address is not a private local address.')
            hotspot_ready=bool(self.network.get('ok') and addresses)
            self.emit(48,'Preparing trusted local connections…','Hotspot',hotspot_ready,
                      ('Running at '+addresses[0] if hotspot_ready else self.network.get('error') or 'Turn on Mobile hotspot in Windows settings and retry.'))
            self.certificates=ensure_certificates(core.data_path(),addresses)
            self.emit(62,'Starting the local registration server…','Local HTTPS',True,
                      'Certificate prepared. Each phone must trust the laptop certificate before its camera can work.')
            core.app.config['TRUSTED_HOSTS']=['localhost','127.0.0.1',*addresses]
            for address in ['127.0.0.1',*addresses]:
                key=(address,port)
                if key not in self.servers:
                    self.servers[key]=start_server(core.app,address,port,self.certificates)
            if local_health('https://localhost:'+str(port)+'/healthz',self.certificates['ca']).get('application')!='IOWO Offline Registration':
                raise RuntimeError('Unexpected service responded on the local registration port.')
            for address in addresses:
                key=(address,5080)
                if key not in self.servers:
                    self.servers[key]=start_server(make_setup_application(core),address,5080)
            self.emit(78,'Checking printer and preparing QR codes…','Local server',True,'Running securely. No website connection has been attempted.')
            printer=windows_info('Printers')
            epson=[item for item in printer.get('printers',[]) if 'L1300' in item.get('Name','').upper()]
            printer_ready=bool(epson and not epson[0].get('WorkOffline'))
            self.emit(89,'Finishing your registration workspace…','Printer (optional)',printer_ready,
                      'Epson L1300 detected. Printing remains manual.' if printer_ready else 'Connect the Epson L1300 later when you want to print. The software and phone registration can start without it.')
            password_ready=bool(settings.get('admin_password_hash'))
            self.messages.put(('detail','Admin password',password_ready,'Local password configured.' if password_ready else 'Choose Admin password below before using Admin.'))
            self.messages.put(('detail','Phone firewall',bool(self.network.get('firewall_ready')),'Use Connect phones → Configure firewall if Windows is blocking local phones.'))
            ready=hotspot_ready and password_ready and bool(event) and bool(self.network.get('firewall_ready'))
            result=dict(ready=ready,hotspot_ready=hotspot_ready,printer_ready=printer_ready,
                        password_ready=password_ready,event_ready=bool(event),firewall_ready=bool(self.network.get('firewall_ready')),
                        admin_url='https://localhost:'+str(port)+'/event-registration?tab=admin',
                        phone_url='https://'+addresses[0]+':'+str(port)+'/' if addresses else '',
                        setup_url='http://'+addresses[0]+':5080/connect' if addresses else '',
                        local_address=addresses[0] if addresses else '',port=port)
            # Progress measures completed checks. Readiness is shown separately so
            # a first-time setup action never looks like an indefinitely busy 94%.
            self.emit(100,'Registration system ready' if ready else 'Checks complete — finish setup')
            self.messages.put(('ready',result))
        except Exception as exc:
            logging.exception('Startup preparation failed')
            self.messages.put(('fatal',str(exc)))

    def poll(self):
        if self.closed:return
        try:
            while True:
                item=self.messages.get_nowait()
                if item[0]=='progress':
                    self.target_progress,self.progress_text=item[1],item[2]
                elif item[0]=='detail':
                    self.details.append(dict(check=item[1],ok=item[2],detail=item[3]))
                    self.summary.set(('✓ ' if item[2] else 'Attention: ')+item[3])
                elif item[0]=='ready':
                    self.preparing=False
                    self.result=item[1]
                    self.retry_button.state(['!disabled'])
                    self.open_button.state(['!disabled'])
                    self.connect_button.state(['!disabled'] if self.result['hotspot_ready'] else ['disabled'])
                    self.address.set(self.result['phone_url'] or 'Laptop Admin is available. Enable Mobile hotspot and retry to connect phones.')
                    self.summary.set(preparation_summary(self.result))
                    self.root.after(450,lambda:self.show_main(self.current_page))
                elif item[0]=='fatal':
                    self.preparing=False
                    self.progress_text='Preparation stopped — review required'
                    self.summary.set(item[1])
                    self.details.append(dict(check='Preparation',ok=False,detail=item[1]))
                    self.retry_button.state(['!disabled'])
                    self.show_main('details')
                elif item[0]=='preview_ready':
                    self.preparing=False
                    self.summary.set('Splash design preview · The animated loading bar will follow actual preparation checks.')
                    self.address.set('Preview only — no hotspot, database, firewall or website changes.')
                    self.retry_button.state(['!disabled'])
        except queue.Empty:
            pass
        self.root.after(100,self.poll)

    def open_admin(self):
        if self.preview:return
        self.summary.set('Admin is available in the embedded desktop workspace. Restart using the current launcher.')

    def build_dashboard(self):
        import tkinter as tk
        from tkinter import ttk
        self.dashboard=tk.Frame(self.root,bg='#f2f5fa')
        sidebar=tk.Frame(self.dashboard,bg='#0b2445',width=190,padx=15,pady=24)
        sidebar.pack(side='left',fill='y')
        sidebar.pack_propagate(False)
        with Image.open(ROOT/'static/img/logo.png') as logo:
            self.brand_icon=ImageTk.PhotoImage(logo.resize((48,54),Image.Resampling.LANCZOS))
        tk.Label(sidebar,image=self.brand_icon,bg='#0b2445').pack(anchor='w')
        tk.Label(sidebar,text='DISTRICT 4',bg='#0b2445',fg='white',font=('Segoe UI',17,'bold')).pack(anchor='w',pady=(12,3))
        tk.Label(sidebar,text='OFFLINE REGISTRATION',bg='#0b2445',fg='#92afd0',font=('Segoe UI',8)).pack(anchor='w',pady=(0,25))
        def nav(label,command):
            button=ttk.Button(sidebar,text=label,command=command,style='IOWO.TButton')
            button.pack(fill='x',pady=5)
            return button
        nav('Overview',lambda:self.show_main('home'))
        self.connect_button=nav('Connect phones',self.connections)
        self.setup_button=nav('Settings & setup',self.finish_setup)
        nav('Diagnostics',self.show_details)
        tk.Frame(sidebar,height=1,bg='#2c4261').pack(fill='x',pady=18)
        self.open_button=nav('Open Admin',self.open_admin)
        nav('Sync & backups',self.open_sync)
        self.password_button=nav('Admin password',self.admin_password)
        nav('Restore backup',self.restore_backup)
        self.retry_button=nav('Recheck preparation',self.prepare)
        nav('Close application',self.close)
        tk.Label(sidebar,text='Printer optional\nOnline sync is manual',bg='#0b2445',fg='#92afd0',font=('Segoe UI',9),justify='left').pack(side='bottom',anchor='w',pady=10)
        main=tk.Frame(self.dashboard,bg='#f2f5fa',padx=24,pady=22)
        main.pack(side='left',fill='both',expand=True)
        self.page_title=tk.StringVar(value='Registration desk')
        tk.Label(main,textvariable=self.page_title,font=('Segoe UI',23,'bold'),fg='#142f52',bg='#f2f5fa',anchor='w').pack(fill='x')
        tk.Label(main,textvariable=self.address,font=('Segoe UI',10),fg='#607b99',bg='#f2f5fa',anchor='w').pack(fill='x',pady=(6,17))
        tk.Label(main,textvariable=self.summary,font=('Segoe UI',10),fg='#315372',bg='#e5edf7',padx=14,pady=12,anchor='w',justify='left',wraplength=790).pack(fill='x',pady=(0,18))
        holder=tk.Frame(main,bg='#f2f5fa')
        holder.pack(fill='both',expand=True)
        self.page_canvas=tk.Canvas(holder,bg='#f2f5fa',highlightthickness=0)
        scroll=ttk.Scrollbar(holder,orient='vertical',command=self.page_canvas.yview)
        self.page_canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        self.page_canvas.pack(side='left',fill='both',expand=True)
        self.page_body=tk.Frame(self.page_canvas,bg='#f2f5fa')
        self.page_window=self.page_canvas.create_window(0,0,window=self.page_body,anchor='nw')
        self.page_body.bind('<Configure>',lambda event:self.page_canvas.configure(scrollregion=self.page_canvas.bbox('all')))
        self.page_canvas.bind('<Configure>',lambda event:self.page_canvas.itemconfigure(self.page_window,width=event.width))

    def open_sync(self):
        if self.preview:return
        self.summary.set('Synchronization is available in the embedded desktop workspace.')

    def show_main(self,page='home'):
        import tkinter as tk
        from tkinter import ttk
        if self.closed:return
        self.dashboard_visible=True
        self.current_page=page
        self.canvas.pack_forget()
        self.splash_panel.pack_forget()
        self.dashboard.pack(fill='both',expand=True)
        width=min(1180,self.root.winfo_screenwidth()-70)
        height=min(800,self.root.winfo_screenheight()-100)
        self.root.geometry(f'{width}x{height}+{max(0,(self.root.winfo_screenwidth()-width)//2)}+{max(0,(self.root.winfo_screenheight()-height)//2)}')
        self.root.resizable(True,True)
        for widget in self.page_body.winfo_children():widget.destroy()
        self.qr_images=[]
        self.page_canvas.yview_moveto(0)
        titles=dict(home='Registration desk',phones='Connect your phones',settings='Settings & first-time setup',details='Preparation diagnostics')
        self.page_title.set(titles.get(page,titles['home']))
        def text(value,bold=False):
            label=tk.Label(self.page_body,text=value,font=('Segoe UI',13 if bold else 10,'bold' if bold else 'normal'),bg='#f2f5fa',fg='#183b60' if bold else '#60748b',anchor='w',justify='left',wraplength=max(400,width-280))
            label.pack(fill='x',pady=(0,13))
            return label
        def action(label,command):
            button=ttk.Button(self.page_body,text=label,command=command)
            button.pack(anchor='w',pady=(0,12),ipady=6)
            return button
        if page=='phones':
            self.render_phone_connections()
        elif page=='settings':
            text('Finish these steps once on this laptop.',True)
            text('The printer can be connected later. No online synchronization is required to prepare the local registration system.')
            for title,description,command in [
                ('Local Admin password','Protect payment, printing and release screens on the laptop and phones.',self.admin_password),
                ('Trust HTTPS on this laptop','Install the laptop certificate before opening Admin in your browser.',self.trust_laptop),
                ('Allow phones through Windows Firewall','Approve the Windows prompt to permit connections from your local hotspot.',self.configure_firewall),
                ('Windows hotspot settings','Use this if Windows needs help enabling or configuring the hotspot.',lambda:webbrowser.open('ms-settings:network-mobilehotspot'))]:
                text(title,True);text(description);action(title,command)
            action('Recheck preparation',self.prepare)
        elif page=='details':
            for item in self.details:
                text(('Ready · ' if item['ok'] else 'Optional · ' if item['check'].startswith('Printer') else 'Needs attention · ')+item['check'],True)
                text(item['detail'])
            if self.core:
                text('Data folder: '+self.core.data_path())
            action('Save diagnostic report',self.save_diagnostics)
            action('Recheck preparation',self.prepare)
        else:
            text('One laptop. One shared registration desk.',True)
            text('Phones register delegates and manage payments or release. Use the existing Admin workspace on the laptop for manual ID printing.')
            stats=tk.Frame(self.page_body,bg='#f2f5fa');stats.pack(fill='x',pady=(8,22))
            for i,(title,value) in enumerate([
                ('LOCAL SERVER','Running' if self.result.get('admin_url') else 'Needs attention'),
                ('LAPTOP HOTSPOT','Enabled' if self.result.get('hotspot_ready') else 'Needs setup'),
                ('PRINTER · OPTIONAL','Available' if self.result.get('printer_ready') else 'Connect later')]):
                card=tk.Frame(stats,bg='white',padx=16,pady=18);card.grid(row=0,column=i,padx=(0,12),sticky='nsew');stats.columnconfigure(i,weight=1)
                tk.Label(card,text=title,font=('Segoe UI',8,'bold'),bg='white',fg='#788aa0').pack(anchor='w')
                tk.Label(card,text=value,font=('Segoe UI',15,'bold'),bg='white',fg='#153858').pack(anchor='w',pady=(8,0))
            action('Open Admin — registration, payment, printing & release',self.open_admin)
            action('Connect phones — show Wi-Fi and registration QR codes',self.connections)
            action('Finish first-time setup',self.finish_setup)
            text('Printing stays manual. A missing printer never prevents registration. Uploads and downloads run only when you choose them.')
            if self.core:
                text('Your data stays in: '+self.core.data_path())

    def save_diagnostics(self):
        if self.core:
            path=Path(self.core.data_path('preparation-report.json'))
            path.write_text(json.dumps(dict(checks=self.details,result=self.result),indent=2),encoding='utf-8')
            webbrowser.open(str(path.parent))

    def render_phone_connections(self):
        import tkinter as tk
        from tkinter import ttk
        if not self.result.get('hotspot_ready'):
            tk.Label(self.page_body,text='Enable the laptop hotspot, then recheck preparation to display the phone connection QR codes.',bg='#f2f5fa',fg='#315372',font=('Segoe UI',11),wraplength=660,justify='left').pack(anchor='w',pady=15)
            ttk.Button(self.page_body,text='Recheck preparation',command=self.prepare).pack(anchor='w',pady=10)
            return
        cards=[('1 · Join laptop Wi-Fi',wifi_payload(self.network.get('ssid',''),self.network.get('password','')),self.network.get('ssid','Laptop hotspot')),
               ('2 · Prepare phone',self.result['setup_url'],'Trust the laptop certificate once'),
               ('3 · Open registration',self.result['phone_url'],'Register a Delegate or Admin')]
        pictures=[qr_picture(payload) for _,payload,_ in cards]
        tk.Label(self.page_body,text='Use each phone’s camera to scan these codes in order. The phones connect directly to this laptop.',bg='#f2f5fa',fg='#60748b',font=('Segoe UI',10),wraplength=760,justify='left').pack(anchor='w',pady=(0,20))
        row=tk.Frame(self.page_body,bg='#f2f5fa');row.pack(fill='x')
        for i,(title,payload,description) in enumerate(cards):
            frame=tk.Frame(row,bg='white',padx=10,pady=18);frame.grid(row=0,column=i,padx=(0,10),sticky='nsew');row.columnconfigure(i,weight=1)
            tk.Label(frame,text=title,font=('Segoe UI',11,'bold'),fg='#153556',bg='white').pack(pady=(0,15))
            picture=ImageTk.PhotoImage(pictures[i]);self.qr_images.append(picture)
            tk.Label(frame,image=picture,bg='white').pack()
            tk.Label(frame,text=description,font=('Segoe UI',9),fg='#60748b',bg='white',wraplength=220).pack(pady=(12,0))
        tk.Label(self.page_body,text='Certificate SHA-256: '+self.certificates['fingerprint'],font=('Segoe UI',8),bg='#f2f5fa',fg='#60748b',wraplength=760,justify='left').pack(anchor='w',pady=18)
        ttk.Button(self.page_body,text='Phone certificate instructions',command=lambda:webbrowser.open(self.result['setup_url'])).pack(anchor='w',pady=5)
        ttk.Button(self.page_body,text='Settings & firewall setup',command=self.finish_setup).pack(anchor='w',pady=5)

    def admin_password(self):
        from tkinter import messagebox,simpledialog
        if self.preview:return
        if self.core is None:
            messagebox.showinfo(TITLE,'Wait for storage preparation first.',parent=self.root);return
        first=simpledialog.askstring('Local admin password','Choose exactly six letters, A-Z or a-z. Uppercase and lowercase are different.',show='*',parent=self.root)
        if first is None:return
        second=simpledialog.askstring('Confirm local password','Enter the same local password again.',show='*',parent=self.root)
        if first!=second:
            messagebox.showerror(TITLE,'The passwords did not match.',parent=self.root);return
        try:
            self.core.set_admin_password(first)
            self.prepare()
        except ValueError as exc:
            messagebox.showerror(TITLE,str(exc),parent=self.root)

    def show_details(self):
        self.show_main('details')

    def trust_laptop(self):
        from tkinter import messagebox
        if self.preview:return
        if not self.certificates:return
        result=subprocess.run(['certutil.exe','-user','-addstore','Root',str(self.certificates['root'])],capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
        messagebox.showinfo(TITLE,'Laptop certificate installed. Reopen Admin.' if result.returncode==0 else 'Windows could not install the certificate. Ask your Windows administrator for help.',parent=self.root)

    def configure_firewall(self):
        from tkinter import messagebox
        if self.preview:return
        if not self.result.get('local_address'):
            messagebox.showinfo(TITLE,'Enable the hotspot and Retry preparation first.',parent=self.root)
            return
        program=Path(sys.executable).resolve()
        arguments=subprocess.list2cmdline(['-NoProfile','-ExecutionPolicy','Bypass','-File',str(ROOT/'windows_setup.ps1'),'-Action','Firewall','-HotspotAddress',self.result['local_address'],'-SecurePort',str(self.result['port']),'-ProgramPath',str(program)])
        code=ctypes.windll.shell32.ShellExecuteW(None,'runas','powershell.exe',arguments,None,0)
        if code<=32:
            messagebox.showerror(TITLE,'Windows did not approve firewall setup. You can retry.',parent=self.root)
        else:
            messagebox.showinfo(TITLE,'Approve the Windows firewall setup prompt. When it finishes, click Retry preparation.',parent=self.root)

    def finish_setup(self):
        self.show_main('settings')

    def connections(self):
        self.show_main('phones')

    def restore_backup(self):
        from tkinter import filedialog,messagebox
        if self.preview or self.core is None:return
        if self.preparing:return
        selected=filedialog.askopenfilename(title='Select offline registration backup',filetypes=[('Registration backup','*.zip')],parent=self.root)
        if not selected:return
        try:
            self.core.validate_backup(Path(selected))
            if not messagebox.askyesno('Restore registration backup','Restore this backup on the next application opening? Current local data will be backed up first. Close registration on the phones before restarting.',parent=self.root):return
            import shutil
            pending=Path(self.core.data_path('restore-pending.zip'))
            if Path(selected).resolve()==pending.resolve():
                raise ValueError('This recovery file is already staged.')
            temporary=pending.with_suffix('.'+uuid.uuid4().hex+'.tmp')
            shutil.copyfile(selected,temporary)
            os.replace(temporary,pending)
            messagebox.showinfo(TITLE,'Backup verified and staged. Close and reopen the application to restore.',parent=self.root)
        except Exception as exc:
            messagebox.showerror(TITLE,'Recovery was not staged: '+str(exc),parent=self.root)

    def close(self):
        from tkinter import messagebox
        if self.preparing and not self.preview:
            messagebox.showinfo(TITLE,'Preparation is still running. Wait for the current Windows check to finish before closing.',parent=self.root)
            return
        if self.servers and not messagebox.askyesno('Close registration server?','Connected phones will stop reaching this laptop until you reopen the application. Close now?',parent=self.root):return
        self.closed=True
        # Keep an existing hotspot running; stopping the server must not reset Wi-Fi.
        for server in self.servers.values():
            server.stop()
        if self.lock_handle:
            self.lock_handle.close()
        self.root.destroy()


class DesktopHost:
    """One WebView2 window, a private loopback workspace, and separate phone TLS.

    Desktop authentication is a signed, per-launch cookie. Only this gateway can
    grant the WSGI desktop flag; the phone listeners always serve the plain core.
    No Python bridge is exposed to pages or to registration photos/templates.
    """
    def __init__(self, core, *, testing=False):
        self.core=core
        if os.name=='nt':
            core.app.config.update(NATIVE_PRINT_HANDLER=self.print_job,PRINTER_LIST_HANDLER=lambda:windows_info('Printers'))
        self.testing=testing
        self.window=None
        self.servers={}
        self.network={}
        self.network_interfaces=[]
        self.certificates=None
        self.lock_handle=None
        self.storage_ready=False
        self.guard=threading.RLock()
        self.client_stop=threading.Event()
        self.client_thread=None
        self.connected_devices=dict(available=False,count=None,devices=[],message='Checking connected devices…',checked_at='')
        self.busy=False
        self.attempts=[]
        self.state=dict(progress=0,message='Preparing local storage…',checks=[],error='',
                        server_ready=False,hotspot_ready=False,phone_ready=False,firewall_ready=False,printer_ready=False)
        self.updater=app_updates.AppUpdater(core.data_path(),APP_VERSION)
        self.desktop=self.make_desktop_application()

    def print_job(self, payload, directory):
        """Read the desktop handle on its UI thread for native dialog ownership."""
        native=getattr(self.window,'native',None)
        if native is None:raise ValueError('Reopen the Desktop software before printing.')
        from System import Action
        handles=[]
        native.Invoke(Action(lambda:handles.append(int(native.Handle.ToInt64()))))
        if not handles or not handles[0]:raise ValueError('The Desktop window is no longer available.')
        return windows_print_job(dict(payload,owner_handle=handles[0],owner_pid=os.getpid()),directory)

    def password_revision(self):
        return hashlib.sha256(self.core.load_settings().get('admin_password_hash','').encode()).hexdigest()

    def authenticated(self, cookies):
        serializer=self.desktop.session_interface.get_signing_serializer(self.desktop)
        try:
            data=serializer.loads(cookies.get('iowo_desktop',''),max_age=12*3600)
            return bool(data.get('unlocked') and secrets.compare_digest(data.get('revision',''),self.password_revision()))
        except Exception:
            return False

    def __call__(self, environ, start_response):
        from werkzeug.wrappers import Request, Response
        request=Request(environ)
        # The listener is bound to IPv4 loopback only. Check Host as well to
        # reject DNS rebinding; never trust a forwarded address or desktop header.
        if request.remote_addr!='127.0.0.1' or request.host!=self.host:
            return Response('Laptop workspace only.',status=403)(environ,start_response)
        if request.path.startswith('/_desktop/'):
            return self.desktop(environ,start_response)
        if not self.storage_ready or not self.authenticated(request.cookies):
            return Response('',status=302,headers={'Location':'/_desktop/'})(environ,start_response)
        environ['iowo.desktop']=True
        # Lock within the embedded Admin must lock the outer software as well.
        if request.path=='/event-registration/admin/logout':
            return Response('',status=307,headers={'Location':'/_desktop/lock-workspace'})(environ,start_response)
        return self.core.app(environ,start_response)

    def start(self):
        if not self.testing:
            self.lock_handle=acquire_application_lock(self.core.data_path('application.lock'))
        # Reserve a loopback port before serving. It never receives a firewall rule.
        with socket.socket() as reservation:
            reservation.bind(('127.0.0.1',0))
            port=reservation.getsockname()[1]
        self.host='127.0.0.1:'+str(port)
        self.url='http://'+self.host+'/_desktop/'
        self.desktop_server=start_server(self,'127.0.0.1',port)
        self.core.app.config['REGISTRATION_SETUP_CHECK']=self.registration_ready
        if not self.testing:
            self.client_thread=threading.Thread(target=self.monitor_clients,name='iowo-connected-devices',daemon=True)
            self.client_thread.start()
        return self.url

    def refresh_clients(self):
        """Use hotspot associations, never browser sessions or registration counts."""
        if self.preferred_phone_network()!='laptop-hotspot':
            with self.guard:
                self.connected_devices=dict(available=False,count=None,devices=[],checked_at=self.core.utc_now_iso(),
                    message='Device counts are available for the laptop hotspot. Shared Wi-Fi and phone hotspot devices are managed by their router or phone.')
            return
        info=windows_info('Clients')
        result=dict(available=bool(info.get('ok')),count=None,devices=[],
                    message=info.get('error') or 'Windows device information is unavailable.',
                    checked_at=self.core.utc_now_iso())
        if result['available']:
            import re
            devices=[]
            seen=set()
            for item in info.get('devices',[]):
                if not isinstance(item,dict):continue
                raw_mac=re.sub(r'[^0-9a-fA-F]','',str(item.get('mac',''))).upper()
                mac=':'.join(raw_mac[index:index+2] for index in range(0,12,2)) if len(raw_mac)==12 else ''
                names=item.get('hostnames',[])
                if isinstance(names,str):names=[names]
                hostnames=[];addresses=[]
                for name in names if isinstance(names,list) else []:
                    name=''.join(char for char in str(name) if char.isprintable()).strip()[:120]
                    if not name:continue
                    try:addresses.append(str(ipaddress.ip_address(name)))
                    except ValueError:hostnames.append(name)
                # Hostnames can be shared by several phones; only a hardware
                # address identifies duplicate entries in the same snapshot.
                key=mac
                if key and key in seen:continue
                if key:seen.add(key)
                name=hostnames[0] if hostnames else 'Unnamed device'+(' · '+mac[-5:] if mac else '')
                devices.append(dict(name=name,addresses=sorted(set(addresses)),mac=mac,name_available=bool(hostnames)))
            result.update(count=len(devices),devices=devices,
                          message='Devices connected to this laptop hotspot.' if info.get('hotspot_on') else 'The laptop hotspot is off.')
        with self.guard:self.connected_devices=result

    def monitor_clients(self):
        while not self.client_stop.is_set():
            try:self.refresh_clients()
            except Exception:
                with self.guard:
                    self.connected_devices=dict(available=False,count=None,devices=[],
                        message='Windows could not refresh connected devices. The check will retry.',checked_at=self.core.utc_now_iso())
            self.client_stop.wait(5)

    def registration_ready(self):
        settings=self.core.load_settings()
        setup=settings.get('desktop_setup',{})
        if not (self.storage_ready and settings.get('admin_password_policy')=='six-letters-v1'
                and all(setup.get(name,{}).get('status')=='done' for name in ('storage','password','event'))):return False
        with self.core.app.app_context():
            event=self.core.event_current()
            return bool(event and setup['event'].get('event_key')==event['key'] and settings.get('website_event_key')==event['key'])

    def emit(self, progress, message, check=None, ok=True, detail=''):
        with self.guard:
            self.state.update(progress=progress,message=message)
            if check:
                self.state['checks']=[item for item in self.state['checks'] if item['check']!=check]
                self.state['checks'].append(dict(check=check,ok=ok,detail=detail or message))

    def launch_task(self, operation):
        with self.guard:
            if self.busy or self.updater.snapshot()['status'] in ('preparing_install','installing'):return False
            self.busy=True
            self.state['error']=''
        def work():
            try:
                operation()
            except Exception as exc:
                logging.exception('Desktop preparation action failed')
                with self.guard:self.state['error']=app_updates.network_error_message(exc) if isinstance(exc,app_updates.requests.RequestException) else str(exc)
            finally:
                with self.guard:self.busy=False
        threading.Thread(target=work,name='iowo-desktop-preparation',daemon=True).start()
        return True

    def prepare(self):
        core=self.core
        self.emit(8,'Checking your local data…')
        if not self.storage_ready:apply_pending_restore(core)
        with core.app.app_context():
            core.initialize_storage()
            if core.get_db().execute('PRAGMA quick_check').fetchone()[0]!='ok':
                raise RuntimeError('The local database needs recovery. Your files have been retained.')
            event=core.event_current()
            count=core.get_db().execute("SELECT COUNT(*) FROM event_attendees WHERE complete=1 AND deleted_at='' ").fetchone()[0]
            if event:core.event_background_path(dict(event))
        self.storage_ready=True
        self.state['server_ready']=True
        self.mark_step('storage','done')
        if core.load_settings().get('admin_password_policy')=='six-letters-v1':self.mark_step('password','done')
        self.emit(25,'Local workspace ready','Local data',True,str(count)+' completed registrations preserved.')
        # Prepare only the saved local network. A missing adapter must never
        # prevent laptop use, or trigger website exchange or network switching.
        try:self.prepare_phones()
        except Exception as exc:
            self.emit(95,'Laptop ready; phone setup can be completed later.','Phone connection',False,str(exc))
        self.emit(100,'Checks complete. Continue inside the application.')

    def inspect_networks(self):
        info=windows_info('Networks')
        if not info.get('ok'):raise ValueError(info.get('error') or 'Local networks are unavailable.')
        self.network_interfaces=[item for item in info.get('addresses',[]) if item.get('kind') in ('lan','wifi')
                                 and self.local_phone_address(item.get('IPAddress',''))]
        return self.network_interfaces

    @staticmethod
    def local_phone_address(value):
        try:
            address=ipaddress.ip_address(value)
            return address.version==4 and address.is_private and not (address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast)
        except ValueError:return False

    def preferred_phone_network(self, settings=None):
        settings=self.core.load_settings() if settings is None else settings
        # Upgrade the earlier hotspot default once. Later deliberate choices
        # remain saved, including when the administrator chooses a hotspot.
        if settings.get('phone_network_priority')!='wifi-first-v1':return 'wifi'
        return settings.get('phone_network_mode','wifi')

    def prepare_phones(self, mode=None, address=None):
        core=self.core
        settings=core.load_settings()
        explicit_mode=mode is not None
        mode=mode or self.preferred_phone_network(settings)
        if mode not in ('laptop-hotspot','lan','wifi','phone-hotspot'):raise ValueError('Choose a supported phone connection method.')
        port=int(settings.get('port',5443))
        self.emit(35,'Preparing the phone connection…')
        if mode=='laptop-hotspot':
            network=windows_info('Start',SecurePort=port,ProgramPath=str(Path(sys.executable).resolve()))
        else:
            interfaces=self.inspect_networks()
            kind='lan' if mode=='lan' else 'wifi'
            candidates=[item for item in interfaces if item['kind']==kind]
            selected=address or (settings.get('phone_network_address','') if not explicit_mode and settings.get('phone_network_priority')=='wifi-first-v1' else '')
            chosen=next((item for item in candidates if item['IPAddress']==selected),None) if selected else next(iter(candidates),None)
            if not chosen and not explicit_mode and address is None:
                # DHCP can change the saved address while the app is closed.
                # Reuse the same adapter, without switching Windows networks.
                guid=settings.get('phone_network_adapter','')
                matching=[item for item in candidates if item.get('InterfaceGuid')==guid] if guid else candidates
                if len(matching)==1:chosen=matching[0]
            if not chosen:raise ValueError('Connect Windows to the intended network, check adapters, then select its current laptop address.')
            # Check the existing address-scoped firewall rule without starting a hotspot.
            info=windows_info('Inspect',SecurePort=port,ProgramPath=str(Path(sys.executable).resolve()),HotspotAddress=chosen['IPAddress'])
            wifi=current_wifi_details(chosen.get('InterfaceGuid','')) if kind=='wifi' else {}
            network=dict(ok=True,addresses=[chosen],ssid=wifi.get('ssid') or '',adapter_name=chosen['InterfaceAlias'],
                         firewall_ready=bool(info.get('firewall_ready')),firewall_message=info.get('firewall_message',''),
                         **{key:value for key,value in wifi.items() if key!='ssid'})
        addresses=[item['IPAddress'] for item in network.get('addresses',[]) if self.local_phone_address(item.get('IPAddress',''))]
        with core._settings_lock:
            settings=core.load_settings();settings['phone_network_mode']=mode
            settings['phone_network_priority']='wifi-first-v1'
            settings['phone_network_address']=addresses[0] if addresses and mode!='laptop-hotspot' else ''
            settings['phone_network_adapter']=network.get('addresses',[{}])[0].get('InterfaceGuid','') if addresses and mode!='laptop-hotspot' else ''
            core.save_settings(settings)
        network['mode']=mode
        network['revision']=uuid.uuid4().hex
        if mode=='laptop-hotspot':network['wifi_qr_available']=bool(network.get('ssid') and network.get('password'))
        self.network=network
        self.state.update(hotspot_ready=bool(network.get('ok') and addresses),phone_ready=False,
                          firewall_ready=bool(network.get('firewall_ready')),phone_url='',setup_url='',
                          local_address=addresses[0] if addresses else '',port=port,
                          firewall_message=network.get('firewall_message',''))
        # Stop old IP/certificate listeners before rebinding, including on Retry.
        for server in self.servers.values():server.stop()
        self.servers={}
        if not network.get('ok') or not addresses:
            self.emit(95,'Laptop ready; phone setup can be completed later.','Hotspot',False,
                      network.get('error') or 'Enable Mobile hotspot, then activate this step again.')
            return
        self.emit(55,'Local network is ready','Hotspot',True,mode+' at '+addresses[0])
        self.mark_step('hotspot','done')
        if self.state['firewall_ready']:self.mark_step('firewall','done')
        self.emit(65,'Checking phone access','Phone firewall',self.state['firewall_ready'],
                  self.state['firewall_message'] or ('Windows allows this app and address.' if self.state['firewall_ready'] else
                  'Windows has not verified access for this app and address. Choose Repair phone connections and approve the Windows prompt.'))
        self.certificates=ensure_certificates(core.data_path(),addresses)
        core.app.config['TRUSTED_HOSTS']=['localhost','127.0.0.1',*addresses]
        self.emit(65,'Checking secure phone connections…')
        try:
            for address in addresses:
                self.servers[(address,port)]=start_server(core.app,address,port,self.certificates)
                health=local_health('https://'+address+':'+str(port)+'/healthz',self.certificates['ca'])
                if health.get('application')!='IOWO Offline Registration':
                    raise RuntimeError('The phone registration service did not pass its health check.')
                self.servers[(address,5080)]=start_server(make_setup_application(core),address,5080)
        except Exception as exc:
            for server in self.servers.values():server.stop()
            self.servers={}
            self.emit(95,'Laptop ready; phone server needs attention.','Phone HTTPS',False,str(exc))
            return
        self.state.update(phone_ready=True,phone_url='https://'+addresses[0]+':'+str(port)+'/',
                          setup_url='http://'+addresses[0]+':5080/connect',local_address=addresses[0],port=port)
        self.mark_step('hotspot','done')
        if self.state['firewall_ready']:self.mark_step('firewall','done')
        self.emit(95,'Phone service ready','Phone HTTPS',True,'Verified local HTTPS. No website connection was attempted.')

    def snapshot(self):
        with self.guard:
            result=dict(self.state,busy=self.busy,connected_devices=dict(self.connected_devices))
        result.update(app_version=APP_VERSION,app_update=self.updater.snapshot())
        settings=self.core.load_settings()
        result.update(password_configured=bool(settings.get('admin_password_hash')),
                      password_ready=settings.get('admin_password_policy')=='six-letters-v1',
                      setup=settings.get('desktop_setup',{}),ssid=self.network.get('ssid',''),
                      network_mode=self.preferred_phone_network(settings),network_interfaces=self.network_interfaces,
                      network_revision=self.network.get('revision',''),wifi_qr_available=bool(self.network.get('wifi_qr_available')),
                      adapter_name=self.network.get('adapter_name',''),
                      website_authorized=bool(settings.get('website_token')),
                      website_url=settings.get('website_url',''),website_event_key=settings.get('website_event_key',''),
                      wizard_finished=bool(settings.get('desktop_wizard_finished')),
                      fingerprint=(self.certificates or {}).get('fingerprint',''),
                      data_folder=self.core.data_path())
        if self.storage_ready:
            with self.core.app.app_context():
                event=self.core.event_current()
                result['event']=dict(event) if event else None
                result['website_cached']=bool(event and settings.get('website_event_key')==event['key'])
        return result

    def mark_step(self, step, status):
        with self.core._settings_lock:
            settings=self.core.load_settings()
            setup=settings.setdefault('desktop_setup',{})
            setup[step]=dict(status=status,at=self.core.utc_now_iso())
            if step=='event' and status=='done':
                with self.core.app.app_context():setup[step]['event_key']=self.core.event_current()['key']
            self.core.save_settings(settings)

    def make_desktop_application(self):
        from flask import Flask, abort, jsonify, render_template, request, session, redirect, send_file
        application=Flask('iowo_desktop',template_folder=str(ROOT/'templates'),static_folder=str(ROOT/'static'),static_url_path='/_desktop/assets')
        application.config.update(SECRET_KEY=secrets.token_hex(32),SESSION_COOKIE_NAME='iowo_desktop',
                                  SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Strict',
                                  MAX_CONTENT_LENGTH=16384)

        @application.before_request
        def protect():
            if 'csrf' not in session:session['csrf']=secrets.token_urlsafe(32)
            if request.method=='POST':
                origin=request.headers.get('Origin')
                if origin and origin!=request.host_url.rstrip('/'):abort(403)
                # Workspace Lock arrives from the core, which has its own CSRF.
                if request.path=='/_desktop/lock-workspace':
                    if not self.authenticated(request.cookies):abort(403)
                    serializer=self.core.app.session_interface.get_signing_serializer(self.core.app)
                    try:data=serializer.loads(request.cookies.get('iowo_workspace',''),max_age=12*3600)
                    except Exception:abort(403)
                    if not secrets.compare_digest(request.form.get('csrf_token',''),data.get('event_csrf','')):abort(403)
                elif not secrets.compare_digest(request.headers.get('X-CSRF-Token',''),session['csrf']):abort(403)
            public=request.path in ('/_desktop/','/_desktop/state','/_desktop/login','/_desktop/password','/_desktop/retry') or request.path.startswith('/_desktop/assets/')
            if not public and not self.authenticated(request.cookies):abort(403)

        @application.after_request
        def headers(response):
            response.headers['Cache-Control']='no-store'
            response.headers['X-Content-Type-Options']='nosniff'
            response.headers['Referrer-Policy']='same-origin'
            response.headers['Content-Security-Policy']="default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; frame-src 'self'; frame-ancestors 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'"
            return response

        @application.errorhandler(ValueError)
        def invalid(error):return jsonify(ok=False,error=str(error)),400

        @application.get('/_desktop/')
        def index():
            return render_template('desktop.html',csrf=session['csrf'])

        @application.get('/_desktop/state')
        def state():
            unlocked=self.authenticated(request.cookies)
            result=self.snapshot()
            if not unlocked:
                result={key:result.get(key) for key in ('progress','message','busy','error','server_ready','password_configured')}
            return jsonify(ok=True,unlocked=unlocked,**result)

        def unlock():
            session.clear()
            session.update(unlocked=True,revision=self.password_revision(),csrf=secrets.token_urlsafe(32))
            return jsonify(ok=True,csrf=session['csrf'])

        @application.post('/_desktop/login')
        def login():
            if not self.storage_ready:raise ValueError('Wait for local data preparation to finish.')
            now=time.monotonic()
            with self.guard:
                self.attempts=[value for value in self.attempts if now-value<600]
                if len(self.attempts)>=10:return jsonify(ok=False,error='Too many attempts. Wait ten minutes before retrying.'),429
                self.attempts.append(now)
            if not self.core.event_password_matches((request.get_json() or {}).get('password','')):
                return jsonify(ok=False,error='Incorrect software password.'),403
            with self.guard:self.attempts=[]
            return unlock()

        @application.post('/_desktop/retry')
        def retry():
            if self.storage_ready and not self.authenticated(request.cookies):abort(403)
            if not self.launch_task(self.prepare):raise ValueError('A preparation check is still running.')
            return jsonify(ok=True)

        @application.post('/_desktop/password')
        def password():
            if not self.storage_ready:raise ValueError('Wait for local data preparation to finish.')
            if self.core.load_settings().get('admin_password_hash') and not self.authenticated(request.cookies):abort(403)
            data=request.get_json() or {}
            if data.get('password')!=data.get('confirm'):raise ValueError('The passwords do not match.')
            self.core.set_admin_password(data.get('password',''))
            self.mark_step('password','done')
            return unlock()

        @application.post('/_desktop/website')
        def website_setup():
            data=request.get_json() or {}
            def download():
                self.emit(100,'Signing in and downloading the website active event…')
                with self.core.app.app_context():
                    result=self.core.setup_website_event(data.get('website_url',''),data.get('website_password',''))
                self.emit(100,result['message'])
                self.mark_step('sync','done')
            if not self.launch_task(download):raise ValueError('Wait for the current preparation step to finish.')
            return jsonify(ok=True)

        @application.post('/_desktop/updates/<action>')
        def app_update_action(action):
            # Every network action is an authenticated administrator POST.
            if action=='check':self.updater.check()
            elif action=='download':self.updater.download()
            elif action=='cancel':self.updater.cancel()
            elif action=='install':
                if (request.get_json() or {}).get('confirm')!='yes':raise ValueError('Confirm installation after finishing registration and printing.')
                if self.busy or self.core._active_print_jobs or self.core._transfer_lock.locked():
                    raise ValueError('Finish the current preparation, print dialog or website transfer before installing.')
                if not getattr(sys,'frozen',False):raise ValueError('Install updates from the installed application, rather than a source-code session.')
                self.updater.install(self.start_update_handoff)
            else:abort(404)
            return jsonify(ok=True)

        @application.post('/_desktop/lock')
        @application.post('/_desktop/lock-workspace')
        def lock():
            session.clear()
            if request.path.endswith('lock-workspace'):return redirect('/_desktop/')
            return jsonify(ok=True)

        @application.post('/_desktop/step')
        def step():
            data=request.get_json() or {}
            name=data.get('step');status=data.get('status')
            if name not in ('storage','password','event','hotspot','firewall','phone','backup','printer','sync') or status not in ('done','skipped'):
                raise ValueError('Invalid setup step.')
            snap=self.snapshot()
            required=dict(storage=snap.get('server_ready'),password=snap.get('password_ready'),event=bool(snap.get('website_cached')))
            if name in required and (status=='skipped' or not required[name]):raise ValueError('Complete this required step before continuing.')
            if status=='done' and name in ('hotspot','firewall') and not snap.get(name+'_ready'):
                raise ValueError('Activate and verify this step first, or choose Skip for now.')
            self.mark_step(name,status)
            return jsonify(ok=True)

        @application.post('/_desktop/finish-setup')
        def finish():
            if not self.registration_ready():raise ValueError('Complete Website event setup first.')
            settings=self.core.load_settings();settings['desktop_wizard_finished']=True;self.core.save_settings(settings)
            return jsonify(ok=True)

        @application.post('/_desktop/action/<action>')
        def action(action):
            if action in ('retry','hotspot'):
                if not self.launch_task(self.prepare if action=='retry' else self.prepare_phones):raise ValueError('A preparation check is still running.')
            elif action=='hotspot-settings':
                os.startfile('ms-settings:network-mobilehotspot')
            elif action=='wifi-settings':
                os.startfile('ms-settings:network-wifi')
            elif action=='network-inspect':
                if not self.launch_task(self.inspect_networks):raise ValueError('Wait for the current check to finish.')
            elif action=='firewall':
                if not self.state.get('hotspot_ready'):raise ValueError('Prepare the phone connection first.')
                def repair():
                    self.emit(100,'Approve the Windows prompt to repair phone connections…')
                    info=windows_info('RepairFirewall',SecurePort=self.state['port'],
                        ProgramPath=str(Path(sys.executable).resolve()),HotspotAddress=self.state['local_address'])
                    self.state['firewall_ready']=bool(info.get('ok') and info.get('firewall_ready'))
                    self.state['firewall_message']=info.get('firewall_message','')
                    if not self.state['firewall_ready']:raise ValueError(info.get('error') or 'Windows did not verify phone access. Approve the Windows prompt, then retry.')
                    self.mark_step('firewall','done')
                    self.emit(100,'Phone connections repaired and verified.','Phone firewall',True,
                              'Windows allows the current application and laptop address. No internet is needed for phone registration.')
                if not self.launch_task(repair):raise ValueError('Wait for the current preparation step to finish.')
            elif action=='verify-firewall':
                def verify():
                    info=windows_info('Inspect',SecurePort=int(self.core.load_settings().get('port',5443)),ProgramPath=str(Path(sys.executable).resolve()),HotspotAddress=self.state.get('local_address',''))
                    self.state['firewall_ready']=bool(info.get('firewall_ready'))
                    self.state['firewall_message']=info.get('firewall_message','')
                    if not self.state['firewall_ready']:raise ValueError('The firewall rule is not ready. Configure it, approve the Windows prompt, then verify again.')
                    self.mark_step('firewall','done')
                if not self.launch_task(verify):raise ValueError('Wait for the current check to finish.')
            elif action=='printer':
                def printer():
                    info=windows_info('Printers')
                    available=[p for p in info.get('printers',[]) if 'L1300' in p.get('Name','').upper() and not p.get('WorkOffline')]
                    self.state['printer_ready']=bool(available)
                    if not available:raise ValueError('Epson L1300 is not ready. Connect it later or check its driver. Registration can continue.')
                    self.mark_step('printer','done')
                if not self.launch_task(printer):raise ValueError('Wait for the current check to finish.')
            elif action=='backup':
                with self.core.app.app_context():path=self.core.create_backup()
                self.mark_step('backup','done')
                return jsonify(ok=True,message='Backup created: '+str(path))
            elif action=='backup-folder':
                if self.window is None:raise ValueError('Folder selection is available inside the software.')
                import webview
                chosen=self.window.create_file_dialog(webview.FileDialog.FOLDER)
                if chosen:
                    folder=Path(chosen[0]).resolve()
                    if not folder.is_dir():raise ValueError('Choose an existing backup folder.')
                    settings=self.core.load_settings();settings['backup_directory']=str(folder);self.core.save_settings(settings)
                    return jsonify(ok=True,message='Backup folder selected: '+str(folder))
            elif action=='restore':
                if self.window is None:raise ValueError('Backup selection is available inside the software.')
                import webview, shutil
                chosen=self.window.create_file_dialog(webview.FileDialog.OPEN,file_types=('Registration backup (*.zip)',))
                if chosen:
                    candidate=Path(chosen[0]);self.core.validate_backup(candidate)
                    pending=Path(self.core.data_path('restore-pending.zip'))
                    if candidate.resolve()==pending.resolve():raise ValueError('That recovery file is already staged.')
                    temporary=pending.with_suffix('.'+uuid.uuid4().hex+'.tmp')
                    shutil.copyfile(candidate,temporary);os.replace(temporary,pending)
                    return jsonify(ok=True,message='Backup verified and staged. Close and reopen the application to restore. Current data will be backed up first.')
            else:abort(404)
            return jsonify(ok=True)

        @application.post('/_desktop/network')
        def phone_network():
            data=request.get_json(silent=True) or {}
            mode=data.get('mode');address=data.get('address','')
            if mode not in ('laptop-hotspot','lan','wifi','phone-hotspot'):raise ValueError('Choose a supported phone connection method.')
            if address and not self.local_phone_address(address):raise ValueError('Select a current laptop adapter address.')
            if not self.launch_task(lambda:self.prepare_phones(mode,address)):raise ValueError('Wait for the current check to finish.')
            return jsonify(ok=True)

        @application.get('/_desktop/qr/<kind>')
        def qr(kind):
            if self.busy or not self.state.get('phone_ready'):abort(404)
            # Reject late image requests issued for an earlier connection.
            for argument,current in [('mode',self.network.get('mode','laptop-hotspot')),('address',self.state.get('local_address','')),('revision',self.network.get('revision',''))]:
                if argument in request.args and request.args[argument]!=current:abort(404)
            payload={'wifi':wifi_payload(self.network.get('ssid',''),self.network.get('password',''),self.network.get('wifi_auth','WPA'),self.network.get('wifi_hidden',False)) if self.network.get('wifi_qr_available') else '',
                     'trust':self.state.get('setup_url',''),'registration':self.state.get('phone_url','')}.get(kind)
            if not payload:abort(404)
            buffer=io.BytesIO();qr_picture(payload,240).save(buffer,'PNG');buffer.seek(0)
            return send_file(buffer,mimetype='image/png')
        return application

    def stop(self):
        self.updater.cancel_event.set()
        self.client_stop.set()
        if self.client_thread:self.client_thread.join(timeout=.2)
        for server in self.servers.values():server.stop()
        if hasattr(self,'desktop_server'):self.desktop_server.stop()
        if self.lock_handle:self.lock_handle.close();self.lock_handle=None
        self.core.app.config.pop('REGISTRATION_SETUP_CHECK',None)

    def start_update_handoff(self, installer, release):
        """Back up locally and hand off before closing; no registration data is uploaded."""
        import shutil
        if self.busy or self.core._active_print_jobs or self.core._transfer_lock.locked():
            raise ValueError('A print or transfer started while preparing the update. Finish it, then try again.')
        executable=Path(sys.executable).resolve()
        if executable.name!='IOWO Offline Registration '+APP_VERSION+'.exe':
            raise ValueError('Use the installed Desktop application to install an update.')
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\IOWO Offline Registration') as key:
                installed=winreg.QueryValueEx(key,'InstallDir')[0]
        except OSError:raise ValueError('Install this application using its setup file before using in-app installation.') from None
        if Path(installed).resolve()!=executable.parent:
            raise ValueError('Use your installed Desktop shortcut to install application updates.')
        with self.core.app.app_context():backup=self.core.create_backup()
        app_updates.verify_installer(installer,release)
        directory=Path(self.core.data_path('updates'))/('handoff-'+uuid.uuid4().hex)
        directory.mkdir(parents=True)
        helper=directory/'Start-AppUpdate.ps1'
        shutil.copyfile(ROOT/'Start-AppUpdate.ps1',helper)
        request_path=directory/'request.json'
        request_path.write_text(json.dumps(dict(pid=os.getpid(),current_version=APP_VERSION,version=release['version'],
            install_dir=str(executable.parent),current_exe=str(executable),installer=str(Path(installer).resolve()),
            size=release['size'],sha256=release['sha256'],data_backup=str(backup))),encoding='utf-8')
        subprocess.Popen(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(helper),'-RequestFile',str(request_path)],
            creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if self.window:
            self.window.confirm_close=False
            self.window.destroy()


def run_desktop(args):
    import app as core
    import webview
    host=DesktopHost(core,testing=args.desktop_smoke_test)
    host.capture=args.capture
    host.release_scan_only=args.release_scan_smoke_test
    try:
        url=host.start()
        # Never open a release/share/target=_blank link in an external browser.
        webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER']=False
        webview.settings['ALLOW_DOWNLOADS']=True
        webview.settings['ALLOW_FILE_URLS']=False
        host.window=webview.create_window(TITLE,url,width=1240,height=820,min_size=(900,650),
                                         background_color='#071b35',confirm_close=not args.desktop_smoke_test)
        def started():
            if args.desktop_smoke_test:
                desktop_smoke_test(host,args.report)
            else:
                host.launch_task(host.prepare)
        webview.start(started,gui='edgechromium',private_mode=True,debug=False)
    finally:
        host.stop()


def release_scan_smoke_test(host,action,wait_for):
    """Decode the actual rendered ID through a synthetic camera, never a device."""
    window=host.window
    document="document.getElementById('adminFrame').contentDocument"
    window.evaluate_js('''(()=>{
      const d=document.getElementById('adminFrame').contentDocument,w=d.defaultView;
      const t=w.releaseScanTest={calls:0,cameraCalls:0,streams:[],mode:'denied',reject:false};
      t.fetch=w.fetch;t.media=w.navigator.mediaDevices.getUserMedia;
      w.fetch=function(url,options){
        if(String(url).endsWith('/admin/release/scan')){
          t.calls++;if(t.reject)return Promise.reject(new TypeError('Synthetic connection failure'));
        }
        return t.fetch.call(w,url,options);
      };
      t.canvas=d.createElement('canvas');t.canvas.width=1000;t.canvas.height=1516;
      const image=new w.Image();
      image.onload=()=>{
        t.image=image;const context=t.canvas.getContext('2d');context.drawImage(image,0,0,1000,1516);
        const pixels=context.getImageData(0,0,1000,1516);t.decoded=w.jsQR(pixels.data,1000,1516)?.data;t.ready=true;
      };
      image.onerror=()=>{t.error='Could not load the rendered test ID';};
      image.src='/event-registration/image/11111111111111111111111111111111/id.png';
      t.camera=()=>{
        const context=t.canvas.getContext('2d');context.fillStyle='white';context.fillRect(0,0,1000,1516);
        if(t.mode==='valid')context.drawImage(t.image,0,0,1000,1516);
        const stream=t.canvas.captureStream(5);t.streams.push(stream);
        setTimeout(()=>{if(t.mode==='valid')context.drawImage(t.image,0,0,1000,1516);else context.fillRect(0,0,1000,1516);},80);
        return stream;
      };
      w.navigator.mediaDevices.getUserMedia=()=>{
        t.cameraCalls++;
        if(t.mode==='denied')return Promise.reject(new DOMException('Synthetic denied camera','NotAllowedError'));
        if(t.mode==='pending')return new Promise(resolve=>{t.resolve=resolve;});
        return Promise.resolve(t.camera());
      };
    })()''')
    wait_for(document+'.defaultView.releaseScanTest.ready')
    flags={}
    try:
        action(document+".getElementById('eventScanRelease').click()",document+".getElementById('eventReleaseScanner').open")
        flags['release_scanner_starts_only_on_request']=window.evaluate_js(document+'.defaultView.releaseScanTest.cameraCalls===0')
        action(document+".getElementById('eventReleaseScanStart').click()",document+".getElementById('eventReleaseScanStatus').textContent.includes('permission was denied')")
        flags['release_scanner_denied_camera_does_not_release']=window.evaluate_js(document+'.defaultView.releaseScanTest.calls===0')
        action(document+".defaultView.releaseScanTest.mode='blank';"+document+".getElementById('eventReleaseScanStart').click()",
               '!'+document+".getElementById('eventReleaseScanStop').hidden")
        action(document+".getElementById('eventReleaseScannerClose').click()",
               document+".defaultView.releaseScanTest.streams.every(stream=>stream.getTracks().every(track=>track.readyState==='ended'))")
        flags['release_scanner_closing_stops_camera']=True
        action(document+".getElementById('eventScanRelease').click();"+document+".defaultView.releaseScanTest.mode='pending';"+document+".getElementById('eventReleaseScanStart').click()",
               "typeof "+document+".defaultView.releaseScanTest.resolve==='function'")
        window.evaluate_js(document+".getElementById('eventReleaseScannerClose').click();(()=>{const t="+document+".defaultView.releaseScanTest;t.resolve(t.camera());})()")
        wait_for(document+".defaultView.releaseScanTest.streams.every(stream=>stream.getTracks().every(track=>track.readyState==='ended'))")
        flags['release_scanner_late_permission_releases_camera']=window.evaluate_js(document+'.defaultView.releaseScanTest.calls===0')
        with host.core.app.app_context():
            host.core.get_db().execute("UPDATE event_attendees SET released=0,revision=revision+1 WHERE key=?",('1'*32,))
            host.core.get_db().execute('DELETE FROM offline_raffle_releases WHERE ticket_key=?',('1'*32,))
            host.core.get_db().commit()
        action(document+".getElementById('eventScanRelease').click();"+document+".defaultView.releaseScanTest.mode='valid';"+document+".defaultView.releaseScanTest.reject=true;"+document+".getElementById('eventReleaseScanStart').click()",
               document+".getElementById('eventReleaseScanStatus').textContent.includes('No handover was confirmed')")
        time.sleep(.4)
        with host.core.app.app_context():
            unchanged=host.core.get_db().execute('SELECT released FROM event_attendees WHERE key=?',('1'*32,)).fetchone()[0]==0
        flags['release_scanner_network_failure_never_retries']=unchanged and window.evaluate_js(document+'.defaultView.releaseScanTest.calls===1')
        action(document+".defaultView.releaseScanTest.reject=false;"+document+".getElementById('eventReleaseScanStart').click()",
               document+".getElementById('eventReleaseScanStatus').textContent.includes('Choose ID release')")
        with host.core.app.app_context():
            flags['release_scanner_lookup_does_not_release']=host.core.get_db().execute('SELECT released FROM event_attendees WHERE key=?',('1'*32,)).fetchone()[0]==0
        flags['release_scanner_shows_coupon_quantity']=window.evaluate_js(document+".getElementById('eventReleaseScanQuantity').textContent==='3 raffle coupons'&&!"+document+".getElementById('eventReleaseScanID').disabled&&!"+document+".getElementById('eventReleaseScanCoupon').disabled")
        action(document+".getElementById('eventReleaseScanID').click()",
               document+".getElementById('eventReleaseScanStatus').textContent.includes('handover saved')")
        flags['release_scanner_explicit_id_handover']=window.evaluate_js(document+".getElementById('eventReleaseScanID').disabled&&!"+document+".getElementById('eventReleaseScanCoupon').disabled")
        with host.core.app.app_context():
            revision=host.core.get_db().execute('SELECT revision FROM event_attendees WHERE key=?',('1'*32,)).fetchone()[0]
        action(document+".getElementById('eventReleaseScanCoupon').click()",
               document+".getElementById('eventReleaseScanStatus').textContent.includes('Raffle coupons released: 3')")
        with host.core.app.app_context():
            receipt=host.core.get_db().execute('SELECT quantity FROM offline_raffle_releases WHERE ticket_key=?',('1'*32,)).fetchone()
            flags['release_scanner_separate_coupon_handover']=receipt['quantity']==3 and host.core.get_db().execute('SELECT revision FROM event_attendees WHERE key=?',('1'*32,)).fetchone()[0]==revision
        action(document+".getElementById('eventReleaseScanStart').click()",
               document+".getElementById('eventReleaseScanStatus').textContent.includes('already released')")
        with host.core.app.app_context():
            flags['release_scanner_duplicate_is_idempotent']=host.core.get_db().execute('SELECT revision FROM event_attendees WHERE key=?',('1'*32,)).fetchone()[0]==revision
        flags['release_scanner_repeat_disables_both_handovers']=window.evaluate_js(document+".getElementById('eventReleaseScanID').disabled&&"+document+".getElementById('eventReleaseScanCoupon').disabled")
        flags['release_scanner_one_lookup_per_scan_and_explicit_handovers']=window.evaluate_js(document+'.defaultView.releaseScanTest.calls===5')
        action(document+".getElementById('eventReleaseScannerClose').click()",
               document+".querySelector('[data-key=\"11111111111111111111111111111111\"]').dataset.released==='1'")
        return flags
    except Exception as exc:
        state=window.evaluate_js('''(()=>{const d=document.getElementById('adminFrame').contentDocument,t=d.defaultView.releaseScanTest,v=d.getElementById('eventReleaseVideo');
          return {status:d.getElementById('eventReleaseScanStatus').textContent,calls:t.calls,cameraCalls:t.cameraCalls,
            mode:t.mode,decoded:t.decoded,video:[v.readyState,v.videoWidth,v.videoHeight],
            startDisabled:d.getElementById('eventReleaseScanStart').disabled,tracks:t.streams.map(s=>s.getTracks().map(t=>t.readyState))};})()''')
        raise RuntimeError(str(exc)+' | Scanner state: '+json.dumps(state)) from exc
    finally:
        window.evaluate_js('''(()=>{const d=document.getElementById('adminFrame').contentDocument,w=d.defaultView,t=w.releaseScanTest;
          d.getElementById('eventReleaseScanner').close();w.fetch=t.fetch;w.navigator.mediaDevices.getUserMedia=t.media;
          t.streams.forEach(stream=>stream.getTracks().forEach(track=>track.stop()));delete w.releaseScanTest;})()''')


def contribution_edit_smoke_test(host,document,action,wait_for,prefix):
    """Edit and restore a synthetic church amount while the fee stays locked."""
    assert host.testing
    from decimal import Decimal
    window=host.window
    window.evaluate_js(document+".getElementById('financeChurchTab').click()")
    original=window.evaluate_js(document+".querySelector('#eventFinanceChurchRows input').value")
    key=window.evaluate_js(document+".querySelector('#eventFinanceChurchRows input').dataset.churchKey")
    changed=format(Decimal(original)+Decimal('0.01'),'.2f')
    flags={prefix+'_contributions_editable_without_unlock':window.evaluate_js("(()=>{const d="+document+";return d.getElementById('eventFinanceFee').readOnly&&[...d.querySelectorAll('#eventFinanceChurchRows input')].every(input=>!input.readOnly);})()")}
    for value in (changed,original):
        action("(()=>{const d="+document+",input=d.querySelector('#eventFinanceChurchRows input');input.value="+json.dumps(value)+";input.dispatchEvent(new d.defaultView.Event('input'));d.getElementById('eventFinanceSaveChurches').click();})()",
               document+".getElementById('eventFinanceStatus').textContent.includes('Church contributions saved')&&!"+document+".querySelector('#eventFinanceChurchRows input').readOnly")
        with host.core.app.app_context():
            saved=host.core.get_db().execute('SELECT amount_cents FROM offline_church_contributions WHERE event_key=? AND church_key=?',(host.core.event_current()['key'],key)).fetchone()
            if saved['amount_cents']!=int(Decimal(value)*100):raise RuntimeError('Direct church contribution save was not preserved.')
    flags[prefix+'_contributions_save_without_unlock']=True
    flags[prefix+'_contributions_leave_fee_locked']=window.evaluate_js(document+".getElementById('eventFinanceFee').readOnly")
    window.evaluate_js(document+".getElementById('financeRegistrationTab').click()")
    return flags


def finance_ledger_smoke_test(host,document,action,wait_for,prefix):
    """Exercise finance forms and tabs in the real browser with temporary data."""
    assert host.testing
    window=host.window;flags={}
    def js(script):return '(()=>{const d='+document+';'+script+'})()'
    def check(expression):return window.evaluate_js(js('return '+expression))
    def step(script,condition):action(js(script),js('return '+condition))
    ready="!d.getElementById('eventFinanceRefresh').disabled&&!d.querySelector('[data-finance-entry-form] button[type=submit]').disabled"
    def fill(kind,amount,label):
        return "const f=d.querySelector('[data-finance-entry-form=\""+kind+"\"]');f.elements.label.value="+json.dumps(label)+";f.elements.person.value='Synthetic Person';f.elements.amount.value="+json.dumps(amount)+";f.elements.label.dispatchEvent(new d.defaultView.Event('input',{bubbles:true}));"
    flags[prefix+'_four_finance_tabs']=check("d.querySelectorAll('[data-finance-tab]').length===4&&d.querySelectorAll('[data-finance-section]:not([hidden])').length===1")
    step("d.getElementById('financeChurchTab').click();d.querySelector('.event-finance-add').open=true;const f=d.getElementById('eventFinanceNewChurchForm');f.elements.church.value='Synthetic New Church "+prefix+"';f.elements.area.value='Visiting';f.elements.amount.value='15.75';f.elements.church.dispatchEvent(new d.defaultView.Event('input',{bubbles:true}));f.requestSubmit();",
         "d.getElementById('eventFinanceChurchRows').textContent.includes('Synthetic New Church "+prefix+"')&&"+ready)
    flags[prefix+'_new_church_finance_saved']=True
    step("d.getElementById('financeExpensesTab').click();"+fill('expense','25.50','Synthetic venue '+prefix),
         "d.getElementById('eventFinancePDF').getAttribute('aria-disabled')==='true'")
    flags[prefix+'_unsaved_receipt_blocks_pdf']=True
    step("d.querySelector('[data-finance-entry-form=expense]').requestSubmit();",
         "d.querySelector('[data-finance-entry-rows=expense]').textContent.includes('Synthetic venue "+prefix+"')&&"+ready)
    flags[prefix+'_expense_saved']=True
    step("const rows=d.querySelector('[data-finance-entry-rows=expense]');[...rows.querySelectorAll('tr')].find(row=>row.textContent.includes('Synthetic venue "+prefix+"')).querySelector('[data-entry-action=Edit]').click();",
         "!d.querySelector('[data-finance-entry-form=expense] [data-finance-cancel]').hidden")
    step(fill('expense','30.25','Synthetic venue '+prefix)+"f.requestSubmit();",
         "d.querySelector('[data-finance-entry-rows=expense]').textContent.includes('30.25')&&"+ready)
    flags[prefix+'_expense_edited']=True
    step("d.getElementById('financeOthersTab').click();"+fill('other','80.75','Synthetic donation '+prefix)+"f.requestSubmit();",
         "d.querySelector('[data-finance-entry-rows=other]').textContent.includes('Synthetic donation "+prefix+"')&&"+ready)
    flags[prefix+'_other_receipt_saved']=True
    # Drop one response after the server commits. A manual retry must not duplicate it.
    window.evaluate_js(js("const w=d.defaultView;w.financeOriginalFetch=w.fetch;w.financeSaveCalls=0;w.fetch=async function(url,options){if(String(url).includes('/finance/entries/')&&options?.method==='POST'){w.financeSaveCalls++;const response=await w.financeOriginalFetch.call(w,url,options);throw new w.TypeError('Synthetic response loss');}return w.financeOriginalFetch.call(w,url,options);};"))
    try:
        step(fill('other','5.25','Synthetic retry '+prefix)+"f.requestSubmit();",
             "d.getElementById('eventFinanceStatus').textContent.includes('interrupted')&&"+ready)
        flags[prefix+'_failed_save_keeps_form_and_no_retry']=check("d.querySelector('[data-finance-entry-form=other]').elements.amount.value==='5.25'&&d.defaultView.financeSaveCalls===1")
    finally:
        window.evaluate_js(js('d.defaultView.fetch=d.defaultView.financeOriginalFetch;'))
    step("d.querySelector('[data-finance-entry-form=other]').requestSubmit();",
         "d.getElementById('eventFinanceStatus').textContent.includes('another window')&&"+ready)
    with host.core.app.app_context():
        flags[prefix+'_lost_response_retry_does_not_duplicate']=host.core.get_db().execute(
            'SELECT COUNT(*) FROM offline_finance_entries WHERE label=?',('Synthetic retry '+prefix,)).fetchone()[0]==1
    step("d.getElementById('eventFinanceRefresh').click();","d.getElementById('eventConfirmDialog').open")
    step("d.getElementById('eventConfirmYes').click();","d.getElementById('eventFinancePDF').getAttribute('aria-disabled')==='false'&&"+ready)
    step("d.getElementById('financeExpensesTab').click();const rows=d.querySelector('[data-finance-entry-rows=expense]');[...rows.querySelectorAll('tr')].find(row=>row.textContent.includes('Synthetic venue "+prefix+"')).querySelector('[data-entry-action=Void]').click();",
         "d.getElementById('eventConfirmDialog').open")
    step("d.getElementById('eventConfirmYes').click();",
         "!d.querySelector('[data-finance-entry-rows=expense]').textContent.includes('Synthetic venue "+prefix+"')&&"+ready)
    flags[prefix+'_voided_expense_removed']=True
    window.evaluate_js(js("d.getElementById('financeOthersTab').click()"))
    flags[prefix+'_only_selected_finance_panel_visible']=check("d.querySelectorAll('[data-finance-section]:not([hidden])').length===1&&!d.getElementById('financeOthersPanel').hidden")
    flags[prefix+'_finance_forms_fit_viewport']=check("d.getElementById('financeOthersPanel').getBoundingClientRect().right<=d.defaultView.innerWidth+1&&[...d.querySelectorAll('#financeOthersPanel form input')].every(input=>input.getBoundingClientRect().right<=d.defaultView.innerWidth+1)")
    return flags


def mobile_finance_smoke_test(host,action,wait_for):
    """Exercise the phone template and login on temporary, loopback-only data."""
    assert host.testing
    from System import Action
    core=host.core;window=host.window
    secure=core.app.config['SESSION_COOKIE_SECURE']
    core.app.config['SESSION_COOKIE_SECURE']=False
    server=start_server(core.app,'127.0.0.1',0)
    mobile_url='http://127.0.0.1:'+str(server.socket.getsockname()[1])+'/event-registration?tab=admin'
    def emulation(method,parameters):
        tasks=[]
        window.native.Invoke(Action(lambda:tasks.append(window.native.webview.CoreWebView2.CallDevToolsProtocolMethodAsync(method,json.dumps(parameters)))))
        if not tasks[0].Wait(10000):raise RuntimeError('Mobile viewport emulation timed out.')
    try:
        emulation('Emulation.setDeviceMetricsOverride',dict(width=420,height=820,deviceScaleFactor=1,mobile=True))
        window.load_url(mobile_url)
        wait_for("document.readyState==='complete'&&!!document.querySelector('.event-login form')")
        action("(()=>{const form=document.querySelector('.event-login form');form.querySelector('[name=password]').value='Abcdef';form.requestSubmit();})()",
               "document.readyState==='complete'&&!!document.getElementById('eventFinanceTab')")
        action("document.getElementById('eventFinanceTab').click()",
               "!document.getElementById('eventFinancePanel').hidden&&!document.getElementById('eventFinanceUnlock').disabled")
        flags=dict(mobile_finance_tab=True)
        flags['mobile_finance_has_no_online_verification']=window.evaluate_js("!document.getElementById('eventFinanceVerifyWebsite')&&!document.querySelector('[data-transfer]')")
        flags['mobile_finance_420px_layout']=window.evaluate_js("innerWidth===420&&document.getElementById('eventFinancePanel').getBoundingClientRect().right<=innerWidth+1")
        flags.update(contribution_edit_smoke_test(host,'document',action,wait_for,'mobile'))
        action("document.getElementById('eventFinanceUnlock').click()","document.getElementById('eventFinanceUnlockDialog').open")
        action("document.getElementById('eventFinancePassword').value='SyntheticFinancePass!';document.getElementById('eventFinanceUnlockForm').requestSubmit()",
               "!document.getElementById('eventFinanceFee').readOnly")
        flags['mobile_finance_offline_unlock']=True
        original=window.evaluate_js("document.getElementById('eventFinanceFee').value")
        action("(()=>{const field=document.getElementById('eventFinanceFee');field.value='300.75';field.dispatchEvent(new Event('input'));document.getElementById('eventFinanceFeeForm').requestSubmit();})()",
               "document.getElementById('eventFinanceStatus').textContent.includes('Registration amount saved')&&!document.getElementById('eventFinanceFee').readOnly")
        with core.app.app_context():
            flags['mobile_finance_saves_local_fee']=core.get_db().execute('SELECT fee_cents FROM offline_event_finance WHERE event_key=?',(core.event_current()['key'],)).fetchone()[0]==30075
        action("(()=>{const field=document.getElementById('eventFinanceFee');field.value="+json.dumps(original)+";field.dispatchEvent(new Event('input'));document.getElementById('eventFinanceFeeForm').requestSubmit();})()",
               "document.getElementById('eventFinanceStatus').textContent.includes('Registration amount saved')&&!document.getElementById('eventFinanceFee').readOnly")
        action("document.getElementById('eventFinanceLock').click()","document.getElementById('eventFinanceFee').readOnly&&[...document.querySelectorAll('#eventFinanceChurchRows input')].every(input=>!input.readOnly)")
        flags['mobile_finance_relocks']=True
        flags['mobile_finance_fee_lock_preserves_contributions']=True
        flags.update(finance_ledger_smoke_test(host,'document',action,wait_for,'mobile'))
        return flags
    finally:
        try:
            emulation('Emulation.clearDeviceMetricsOverride',{})
            window.load_url(host.url)
            wait_for("document.readyState==='complete'&&!!document.getElementById('workspace')&&!document.getElementById('workspace').hidden")
        finally:
            core.app.config['SESSION_COOKIE_SECURE']=secure
            server.stop()


def desktop_smoke_test(host,report):
    """Exercise real WebView2 with a simulated website and temporary records."""
    result=dict(ok=False,no_system_network_changes=True,external_browser_calls=0)
    window=host.window
    original_browser=webbrowser.open
    original_setup=host.core.setup_website_event
    original_request=host.core.website_request
    original_inspect=host.inspect_networks
    original_prepare=host.prepare_phones
    original_printers=host.core.app.config.get('PRINTER_LIST_HANDLER')
    original_print=host.core.app.config.get('NATIVE_PRINT_HANDLER')
    test_print_sizes=[]
    update_requests=[]
    manual_requests=[]
    def offline_website(*args,**kwargs):
        manual_requests.append(args)
        raise ValueError('Simulated website unavailable; retry manually.')
    def forbidden(*args,**kwargs):
        result['external_browser_calls']+=1
        raise AssertionError('External browser launch is forbidden')
    def wait_for(script, timeout=25):
        if 'contentDocument' in script:
            # Deferred page scripts must be ready before exercising their controls.
            script="document.getElementById('adminFrame').contentDocument?.readyState==='complete'&&("+script+")"
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            if window.evaluate_js(script):return
            time.sleep(.15)
        raise RuntimeError('Embedded interface check timed out: '+script)
    def action(script,condition):
        window.evaluate_js(script);wait_for(condition)
    def fake_website(address,password):
        if address!='https://website.test' or password!='website-test':raise ValueError('Test website sign-in failed.')
        seed=json.loads((ROOT/'starter-event.json').read_text(encoding='utf-8'))
        event=seed['event']
        host.core.event_asset_write((ROOT/'starter_assets'/event['background']).read_bytes())
        host.core.import_event(event,dict(churches=[]),authoritative=True)
        event_id=host.core.event_current()['id']
        photo=io.BytesIO();Image.new('RGB',(300,400),'#718ca7').save(photo,'PNG')
        filename=host.core.event_asset_write(photo.getvalue())
        for number,printed in [(1,1),(2,0)]:
            host.core.get_db().execute('''INSERT INTO event_attendees
                (key,event_id,number,name,birthday,area,church,address,pastor,photo,created_at,updated_at,complete,printed,physical_printed)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,1,?)''',
                (str(number)*32,event_id,number,'PRINT TEST '+str(number),'1990-01-01','1','Test church','','',filename,
                 host.core.utc_now_iso(),host.core.utc_now_iso(),printed))
        host.core.get_db().execute('UPDATE registration_events SET next_number=3 WHERE id=?',(event_id,))
        host.core.get_db().execute('UPDATE event_attendees SET paid=1 WHERE event_id=? AND number=1',(event_id,))
        host.core.get_db().commit()
        settings=host.core.load_settings();settings.update(website_event_key=event['key'],website_token='1'*64,
            website_admin_password_hash=host.core.generate_password_hash('SyntheticFinancePass!'),
            website_admin_password_origin=settings['website_url'])
        host.core.save_settings(settings)
        host.mark_step('event','done')
        return dict(ok=True,message='Temporary website active event downloaded')
    try:
        with host.core.app.app_context():host.core.initialize_storage()
        host.core.set_admin_password('Abcdef')
        host.storage_ready=True
        host.mark_step('storage','done');host.mark_step('password','done')
        host.state.update(server_ready=True,progress=100,message='Temporary embedded interface test')
        host.core.setup_website_event=fake_website;webbrowser.open=forbidden
        host.core.website_request=offline_website
        host.core.app.config['PRINTER_LIST_HANDLER']=lambda:dict(ok=True,printers=[dict(Name='Test Printer A',Default=True),dict(Name='Test Printer B')])
        def fake_print(payload,directory):
            test_print_sizes.append((payload.get('width_mm'),payload.get('height_mm'),payload.get('paper_width_mm'),payload.get('paper_height_mm'),payload.get('offset_x_mm'),payload.get('offset_y_mm')))
            return dict(ok=True,printer=payload['printer'])
        host.core.app.config['NATIVE_PRINT_HANDLER']=fake_print
        update_bytes=b'MZ'+b'synthetic-update-installer-'*200
        current_version=app_updates.version_tuple(APP_VERSION)
        update_version='.'.join(map(str,(*current_version[:2],current_version[2]+1)))
        class UpdateResponse:
            status_code=200
            headers={}
            def __init__(self,content):self.content=content
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def close(self):pass
            def raise_for_status(self):pass
            def iter_content(self,size):
                for offset in range(0,len(self.content),1024):yield self.content[offset:offset+1024]
        def fake_update_request(url,**kwargs):
            update_requests.append(url)
            if url==app_updates.LATEST_URL:
                return UpdateResponse(json.dumps(dict(tag_name='v'+update_version,draft=False,prerelease=False,
                    body='<b>Test update notes remain plain text</b>',assets=[dict(name=app_updates.UPDATE_ASSET,
                    browser_download_url=app_updates.RELEASES_URL+'/download/v'+update_version+'/'+app_updates.UPDATE_ASSET,
                    size=len(update_bytes),digest='sha256:'+hashlib.sha256(update_bytes).hexdigest())])).encode())
            return UpdateResponse(update_bytes)
        host.updater.request=fake_update_request
        def fake_networks():
            host.network_interfaces=[dict(IPAddress='192.168.1.20',InterfaceAlias='Test Wi-Fi',InterfaceGuid='test-wifi',kind='wifi'),
                                     dict(IPAddress='192.168.50.20',InterfaceAlias='Other Wi-Fi',InterfaceGuid='other-wifi',kind='wifi'),
                                     dict(IPAddress='10.0.0.20',InterfaceAlias='Test Ethernet',kind='lan')]
            return host.network_interfaces
        host.inspect_networks=fake_networks
        failed_modes=set()
        def fake_prepare(mode=None,address=None):
            time.sleep(.3)  # Keep the in-progress screen observable.
            if mode in failed_modes:raise ValueError('Test: no adapter for this connection.')
            class TestServer:
                def stop(self):pass
            names=('windows_info','current_wifi_details','start_server','local_health')
            originals={name:globals()[name] for name in names}
            try:
                globals()['windows_info']=lambda action,**options:dict(ok=True,ssid='Test laptop hotspot',password='test-only-password',addresses=[dict(IPAddress='192.168.137.1')],firewall_ready=True) if action=='Start' else dict(ok=True,firewall_ready=True)
                globals()['current_wifi_details']=lambda guid:dict(ssid='Test phone hotspot' if mode=='phone-hotspot' else 'Test router Wi-Fi',password='test-only-key',wifi_qr_available=True,wifi_auth='WPA',wifi_hidden=False)
                globals()['start_server']=lambda *args,**kwargs:TestServer()
                globals()['local_health']=lambda *args,**kwargs:dict(application='IOWO Offline Registration')
                return original_prepare(mode,address)
            finally:globals().update(originals)
        host.prepare_phones=fake_prepare
        wait_for("!document.getElementById('login').hidden")
        action("document.getElementById('loginPassword').value='Abcdef';document.querySelector('[data-show=loginPassword]').click()","document.getElementById('loginPassword').type==='text'")
        result['show_password_control']=True
        action("document.getElementById('loginForm').requestSubmit()","!document.getElementById('websitePage').hidden")
        result['first_use_website_prompt']=True
        result['password_login']=True
        host.connected_devices=dict(available=True,count=2,checked_at='test',message='Test hotspot devices',devices=[
            dict(name='Registration phone',addresses=['192.168.137.2'],mac='02:00:00:00:00:01'),
            dict(name='Unnamed device · 00:02',addresses=['192.168.137.3'],mac='02:00:00:00:00:02')])
        wait_for("document.getElementById('connectedDevicesCount').textContent==='2 devices connected'")
        action("document.getElementById('connectedDevicesButton').click()","document.getElementById('connectedDevicesDialog').open")
        result['connected_device_list']=window.evaluate_js("document.querySelectorAll('#connectedDevicesList li').length===2 && document.getElementById('connectedDevicesList').textContent.includes('Registration phone')")
        host.connected_devices=dict(available=True,count=0,checked_at='test',message='Test hotspot devices',devices=[])
        wait_for("document.getElementById('connectedDevicesCount').textContent==='0 devices connected' && document.querySelectorAll('#connectedDevicesList li').length===0")
        result['disconnected_device_removed']=True
        window.evaluate_js("document.getElementById('connectedDevicesDialog').close()")
        action("document.getElementById('websiteAddress').value='https://website.test';document.getElementById('websitePassword').value='website-test';document.getElementById('websiteForm').requestSubmit()","!document.getElementById('setupPage').hidden && document.getElementById('stepTitle').textContent==='Connect phones to Wi-Fi'")
        result['all_wifi_first_priority']=window.evaluate_js("document.querySelector('[data-network-mode]').dataset.networkMode==='wifi'") and host.preferred_phone_network()=='wifi'
        result['automatic_active_event_download']=True
        result['completed_steps_disabled']=window.evaluate_js("[...document.querySelectorAll('#stepList button')].slice(0,3).every(button=>button.disabled)")
        action("document.getElementById('stepSkip').click()","document.getElementById('stepTitle').textContent==='Allow phone connections'")
        result['optional_step_skip']=True
        host.state['firewall_ready']=True;host.mark_step('firewall','done')
        wait_for("document.getElementById('stepTitle').textContent==='Prepare & test a phone'")
        result['verified_step_auto_advance']=True
        result['unfinished_steps_enabled']=window.evaluate_js("!document.querySelectorAll('#stepList button')[3].disabled && !document.querySelectorAll('#stepList button')[5].disabled")
        if host.capture:
            host.connected_devices=dict(available=True,count=2,checked_at='test',message='Devices connected to this laptop hotspot.',devices=[
                dict(name='Registration phone',addresses=['192.168.137.2'],mac='02:00:00:00:00:01'),
                dict(name='Payment phone',addresses=['192.168.137.3'],mac='02:00:00:00:00:02')])
            wait_for("document.getElementById('connectedDevicesCount').textContent==='2 devices connected'")
            window.evaluate_js("document.getElementById('connectedDevicesButton').click()")
        if host.capture:
            from System import Action
            from System.IO import MemoryStream
            from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat
            stream=MemoryStream();tasks=[]
            window.native.Invoke(Action(lambda:tasks.append(window.native.webview.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,stream))))
            if not tasks[0].Wait(10000):raise RuntimeError('Embedded preview capture timed out.')
            Path(host.capture).write_bytes(bytes(stream.ToArray()));stream.Dispose()
            window.evaluate_js("document.getElementById('connectedDevicesDialog').close()")
        action("document.querySelector('[data-page=admin]').click()","!!document.getElementById('adminFrame').contentDocument?.querySelector('#eventSettingsButton')")
        result['admin_embedded']=True
        if host.release_scan_only:
            result.update(release_scan_smoke_test(host,action,wait_for))
            result['ok']=all(value for key,value in result.items() if key not in ('ok','external_browser_calls')) and result['external_browser_calls']==0
            return
        action("document.getElementById('adminFrame').contentDocument.getElementById('eventPrintSelectAll').click()",
               "document.getElementById('adminFrame').contentDocument.querySelectorAll('.event-print-select:checked').length===1")
        result['bulk_print_excludes_printed']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;const printed=d.querySelector('[data-printed=\"1\"] .event-print-select');return printed.disabled&&!printed.checked&&d.getElementById('eventPrintSelectAll').checked&&d.getElementById('eventPrintSelectionCount').textContent==='1 ID selected';})()")
        action("document.getElementById('adminFrame').contentDocument.getElementById('eventReleaseSelectAll').click()",
               "document.getElementById('adminFrame').contentDocument.querySelectorAll('.event-release-select:checked').length===1")
        result['bulk_release_requires_paid_physical_print']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return d.querySelector('[data-key=\"22222222222222222222222222222222\"] .event-release-select').disabled&&d.getElementById('eventReleaseSelectionCount').textContent==='1 ID selected for release';})()")
        result.update(window.evaluate_js('''(()=>{
          const frame=document.getElementById('adminFrame'),d=frame.contentDocument,w=d.defaultView;
          const sort=d.getElementById('eventSort'),area=d.getElementById('eventFilterArea'),church=d.getElementById('eventFilterChurch');
          const label=d.getElementById('eventChurchFilterLabel'),search=d.getElementById('eventSearch');
          const second=d.querySelector('[data-key="22222222222222222222222222222222"]');
          const original={church:second.dataset.church,area:second.dataset.area,options:[...area.children],width:frame.style.width};
          const flags={church_filter_initially_hidden:label.hidden&&church.disabled};
          const change=(node,value)=>{node.value=value;node.dispatchEvent(new w.Event('change'));};
          const visible=()=>[...d.querySelectorAll('[data-attendee-row]')].filter(row=>!row.hidden);
          try{
            second.dataset.church='Church <Beta> & Co';second.dataset.area='2';
            area.append(new w.Option('Area 2','2'));change(sort,'church');
            flags.church_filter_beside_area=!label.hidden&&!church.disabled&&label.previousElementSibling.querySelector('select')===area;
            flags.church_filter_options_use_text=[...church.options].some(option=>option.textContent==='Church <Beta> & Co')&&!church.querySelector('beta');
            frame.style.width='420px';
            const churchBox=label.getBoundingClientRect(),areaBox=area.closest('label').getBoundingClientRect(),grid=label.closest('.event-filters');
            flags.church_filter_mobile_beside_area=Math.abs(churchBox.top-areaBox.top)<2&&churchBox.left>areaBox.left&&grid.scrollWidth<=grid.clientWidth;
            frame.style.width=original.width;
            change(church,'Church <Beta> & Co');
            flags.church_filter_limits_list=visible().length===1&&visible()[0]===second;
            flags.church_filter_excludes_hidden_release_selection=d.getElementById('eventReleaseSelected').disabled&&d.getElementById('eventReleaseSelectionCount').textContent==='0 IDs selected for release';
            change(church,original.church);
            flags.church_filter_excludes_hidden_print_selection=d.getElementById('eventPrintSelected').disabled&&d.getElementById('eventPrintSelectionCount').textContent==='0 IDs selected';
            change(church,'Church <Beta> & Co');second.dataset.church='Renamed church';
            search.dispatchEvent(new w.Event('input'));
            flags.church_filter_live_edit_keeps_scope=church.value==='Church <Beta> & Co'&&visible().length===0&&d.getElementById('eventResultCount').textContent==='0';
            second.dataset.church='Church <Beta> & Co';change(area,'2');
            flags.church_filter_options_follow_area=church.value===''&&church.options.length===2&&church.options[1].value==='Church <Beta> & Co';
            change(church,'Church <Beta> & Co');search.value='PRINT TEST 1';search.dispatchEvent(new w.Event('input'));
            flags.church_filter_combines_with_search=visible().length===0;
            search.value='';search.dispatchEvent(new w.Event('input'));change(sort,'name');
            flags.church_filter_sort_change_clears_scope=label.hidden&&church.disabled&&church.value===''&&visible().length===1;
          }finally{
            second.dataset.church=original.church;second.dataset.area=original.area;
            frame.style.width=original.width;area.replaceChildren(...original.options);search.value='';change(area,'');change(sort,'created');
          }
          return flags;
        })()'''))
        action("document.getElementById('adminFrame').contentDocument.getElementById('eventReleaseSelected').click()",
               "document.getElementById('adminFrame').contentDocument.getElementById('eventConfirmDialog').open")
        result['bulk_release_names_confirmed']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument,t=d.getElementById('eventConfirmMessage').textContent;return t.includes('PRINT TEST 1')&&!t.includes('PRINT TEST 2');})()")
        window.evaluate_js("document.getElementById('adminFrame').contentDocument.getElementById('eventConfirmCancel').click()")
        wait_for("!document.getElementById('adminFrame').contentDocument.getElementById('eventReleaseSelected').disabled")
        result['bulk_release_cancel_keeps_status']=window.evaluate_js("[...document.getElementById('adminFrame').contentDocument.querySelectorAll('[data-attendee-row]')].every(row=>row.dataset.released==='0')")
        window.evaluate_js("document.getElementById('adminFrame').contentDocument.getElementById('eventReleaseSelectAll').click()")
        window.evaluate_js("document.getElementById('adminFrame').contentDocument.getElementById('eventPrintSelectAll').click()")
        # Each action view filters by the remaining work as well as its columns.
        for mode,field in [('payment','paid'),('print','printed'),('release','released')]:
            window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument,s=d.getElementById('eventAdminView');s.value='"+mode+"';s.dispatchEvent(new Event('change'));})()")
            result['pending_'+mode+'_filter']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument,rows=[...d.querySelectorAll('[data-attendee-row]')];return rows.every(row=>row.hidden===(row.dataset['"+field+"']==='1'))&&d.querySelectorAll('[data-attendee-row]:not([hidden])').length>0;})()")
        window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument,s=d.getElementById('eventAdminView');s.value='all';s.dispatchEvent(new Event('change'));})()")
        action("document.getElementById('adminFrame').contentDocument.getElementById('eventPrintJobsTab').click()",
               "!document.getElementById('adminFrame').contentDocument.getElementById('eventPrintJobsPanel').hidden")
        result['print_jobs_tab']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument,jobs=d.getElementById('eventPrintJobsTab');return d.querySelector('.event-roster-wrap').hidden&&!d.getElementById('eventPrintResultsDialog')&&jobs.previousElementSibling===d.getElementById('eventPrintSelected')&&jobs.parentElement.classList.contains('event-bulk-print')&&jobs.getClientRects().length>0&&jobs.getAttribute('aria-pressed')==='true';})()")
        window.evaluate_js("document.getElementById('adminFrame').contentDocument.getElementById('eventProcessingTab').click()")
        wait_for("document.getElementById('adminFrame').contentDocument.querySelector('[data-printer-select]').value==='Test Printer A'")
        action("document.getElementById('adminFrame').contentDocument.querySelector('[data-key=\"22222222222222222222222222222222\"] .event-print-link').click()",
               "document.getElementById('adminFrame').contentDocument.querySelectorAll('.event-print-job').length===1 && document.getElementById('adminFrame').contentDocument.getElementById('eventPrintJobsList').textContent.includes('Awaiting physical print confirmation')")
        window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument,s=d.querySelector('[data-printer-select]');s.value='Test Printer B';s.dispatchEvent(new Event('change'));})()")
        action("document.getElementById('adminFrame').contentDocument.querySelector('[data-key=\"22222222222222222222222222222222\"] .event-print-link').click()",
               "(()=>{const d=document.getElementById('adminFrame').contentDocument;return d.querySelectorAll('.event-printer-group').length===2&&d.querySelectorAll('.event-print-job').length===2&&[...d.querySelectorAll('.event-print-job summary')].every(node=>node.textContent.includes('Awaiting physical print confirmation'));})()")
        result['multiple_printer_jobs_nonmodal']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return !d.querySelector('dialog[open]')&&!d.getElementById('eventRefresh').disabled&&d.getElementById('eventPrintJobsList').textContent.includes('Test Printer A')&&d.getElementById('eventPrintJobsList').textContent.includes('Test Printer B');})()")
        window.evaluate_js("document.getElementById('adminFrame').contentDocument.getElementById('eventPrintJobsTab').click()")
        action("(()=>{const d=document.getElementById('adminFrame').contentDocument,j=d.querySelector('.event-print-job'),c=j.querySelector('input');c.click();j.querySelector('button').click();})()",
               "document.getElementById('adminFrame').contentDocument.querySelectorAll('.event-print-job').length===1")
        result['job_physical_confirmation']=True
        result['confirmed_print_job_disappears']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return d.getElementById('eventPrintJobsCount').textContent==='1'&&!d.getElementById('eventPrintJobsList').textContent.includes('Physical prints confirmed');})()")
        result['id_print_size']=bool(test_print_sizes) and all(size[:4]==(93,141,100,148) for size in test_print_sizes)
        result['id_print_position']=bool(test_print_sizes) and all(size[4:]==(-.5,-.5) for size in test_print_sizes)
        result['cancel_print_beside_retry']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument,c=[...d.querySelectorAll('[data-cancel-print]')].find(button=>button.previousElementSibling?.textContent.startsWith('Reprint remaining IDs'));return !!c;})()")
        action("(()=>{const d=document.getElementById('adminFrame').contentDocument,c=[...d.querySelectorAll('[data-cancel-print]')].find(button=>button.previousElementSibling?.textContent.startsWith('Reprint remaining IDs'));c.click();})()",
               "document.getElementById('adminFrame').contentDocument.querySelectorAll('.event-print-job').length===0")
        result['cancel_print_removes_batch']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return d.querySelectorAll('[data-attendee-row]').length===2&&d.getElementById('eventPrintJobsList').textContent.includes('No pending print jobs')&&!d.querySelector('dialog[open]');})()")
        # Exercise a two-ID deliberate reprint using the same authenticated API.
        # Even previously printed attendees need confirmation for this new attempt.
        window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument,s=d.querySelector('.event-shell'),form=new d.defaultView.FormData();for(const [key,value] of Object.entries({event_id:s.dataset.eventId,native:'yes',printer:'Test Printer B',job_key:'33333333333333333333333333333333'}))form.set(key,value);form.append('keys','11111111111111111111111111111111');form.append('keys','22222222222222222222222222222222');d.defaultView.fetch(s.dataset.printPrepareUrl,{method:'POST',credentials:'same-origin',headers:{'X-CSRF-Token':s.dataset.csrf},body:form}).then(response=>response.json()).then(()=>d.getElementById('eventRefreshPrintJobs').click());})()")
        wait_for("(()=>{const d=document.getElementById('adminFrame').contentDocument;return d.querySelectorAll('.event-print-job .event-print-result input').length===2&&d.getElementById('eventPrintJobsList').textContent.includes('Awaiting physical print confirmation');})()")
        result['deliberate_reprint_needs_own_confirmation']=True
        action("(()=>{const d=document.getElementById('adminFrame').contentDocument,j=d.querySelector('.event-print-job');j.querySelector('input[value=\"11111111111111111111111111111111\"]').click();j.querySelector('button').click();})()",
               "document.getElementById('adminFrame').contentDocument.querySelectorAll('.event-print-job .event-print-result input').length===1")
        result['confirmed_print_item_disappears']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument,j=d.querySelector('.event-print-job');return !j.querySelector('input[value=\"11111111111111111111111111111111\"]')&&j.querySelector('input').value==='22222222222222222222222222222222'&&j.querySelector('summary').textContent.includes('1 ID remaining');})()")
        action("(()=>{const d=document.getElementById('adminFrame').contentDocument,j=d.querySelector('.event-print-job');j.querySelector('input').click();j.querySelector('button').click();})()",
               "document.getElementById('adminFrame').contentDocument.querySelectorAll('.event-print-job').length===0")
        result['all_confirmed_print_groups_disappear']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return d.getElementById('eventPrintJobsCount').textContent==='0'&&!d.querySelector('.event-printer-group')&&d.getElementById('eventPrintJobsList').textContent.includes('No pending print jobs');})()")
        with host.core.app.app_context():
            result['hidden_print_confirmations_preserved']=host.core.get_db().execute("SELECT COUNT(*) FROM offline_print_jobs WHERE state='completed'").fetchone()[0]>=2
        window.evaluate_js("document.getElementById('adminFrame').contentDocument.getElementById('eventProcessingTab').click()")
        result['event_controls_removed']=window.evaluate_js("!document.getElementById('adminFrame').contentDocument.querySelector('#eventCreateButton,#eventEditButton,#eventAdminSelect,#eventConfigForm')")
        action("document.getElementById('adminFrame').contentDocument.getElementById('eventSettingsButton').click()","document.getElementById('adminFrame').contentDocument.getElementById('eventSettingsDialog').open")
        result['existing_admin_settings']=True
        result['printer_settings_selection']=window.evaluate_js("[...document.getElementById('adminFrame').contentDocument.querySelectorAll('[data-printer-select]')].every(select=>select.value==='Test Printer B')")
        window.evaluate_js("document.getElementById('adminFrame').contentDocument.getElementById('eventSettingsDialog').close()")
        action("document.getElementById('adminFrame').contentDocument.querySelector('[data-transfer=upload]').click()",
               "!!document.getElementById('adminFrame').contentDocument.querySelector('#websiteTransferDialog[open] #uploadPreview:not([hidden])')")
        result['admin_upload_preview']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return d.querySelectorAll('#uploadRows tr').length===2&&!d.getElementById('confirmUpload').disabled&&d.getElementById('downloadTransfer').hidden;})()") and not manual_requests
        result['admin_transfer_progress']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return !d.getElementById('uploadProgressPanel').hidden&&d.getElementById('uploadProgress').value===100&&d.getElementById('uploadProgressNames').textContent.includes('PRINT TEST 2');})()")
        window.evaluate_js("document.getElementById('adminFrame').contentDocument.getElementById('websiteTransferClose').click()")
        action("document.getElementById('adminFrame').contentDocument.querySelector('[data-transfer=download]').click()",
               "document.getElementById('adminFrame').contentDocument.getElementById('controlStatus').textContent.includes('Simulated website unavailable')")
        result['admin_download_manual_failure']=len(manual_requests)==1 and window.evaluate_js("document.getElementById('adminFrame').contentDocument.getElementById('downloadPreview').hidden")
        result['download_failure_progress']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return !d.getElementById('downloadProgressPanel').hidden&&d.getElementById('downloadProgress').value===0&&d.getElementById('downloadProgressStage').textContent.includes('stopped');})()")
        window.evaluate_js("document.getElementById('adminFrame').contentDocument.getElementById('websiteTransferClose').click()")
        action("document.querySelector('[data-page=phones]').click();document.querySelector('[data-network-mode=wifi]').click()",
               "!document.getElementById('phoneCodes').hidden&&document.getElementById('registrationAddress').textContent==='https://192.168.1.20:5443/'")
        result['wireless_adapter_picker']=True
        result['wifi_profile_qr']=window.evaluate_js("document.getElementById('wifiName').textContent==='Test router Wi-Fi'&&!document.getElementById('wifiCode').hidden&&document.getElementById('wifiCode').src.includes('mode=wifi')&&!document.getElementById('wifiCode').src.includes('192.168.137.1')")
        failed_modes.add('lan')
        window.evaluate_js("document.querySelector('[data-network-mode=lan]').click()")
        result['old_qrs_hidden_during_switch']=window.evaluate_js("document.getElementById('phoneCodes').hidden&&!document.querySelector('[data-qr=registration]').getAttribute('src')")
        wait_for("document.getElementById('networkStatus').textContent.includes('Test: no adapter')")
        result['failed_mode_keeps_old_qrs_hidden']=window.evaluate_js("document.getElementById('phoneCodes').hidden&&document.getElementById('registrationAddress').textContent===''")
        failed_modes.clear()
        action("document.querySelector('[data-network-mode=lan]').click()","!document.getElementById('phoneCodes').hidden&&document.getElementById('registrationAddress').textContent==='https://10.0.0.20:5443/'")
        result['lan_uses_ethernet_address']=window.evaluate_js("document.getElementById('wifiCode').hidden&&document.getElementById('joinNetworkTitle').textContent.includes('router')")
        action("document.querySelector('[data-network-mode=phone-hotspot]').click()","!document.getElementById('phoneCodes').hidden&&document.getElementById('registrationAddress').textContent==='https://192.168.1.20:5443/'")
        result['phone_hotspot_profile_qr']=window.evaluate_js("document.getElementById('wifiName').textContent==='Test phone hotspot'&&!document.getElementById('wifiCode').hidden")
        action("document.getElementById('networkAdapter').value='192.168.50.20';document.getElementById('networkAdapter').dispatchEvent(new Event('change'))","!document.getElementById('phoneCodes').hidden&&document.getElementById('registrationAddress').textContent==='https://192.168.50.20:5443/'")
        result['adapter_change_updates_qrs']=True
        result['network_mode_switching']=True
        action("document.querySelector('[data-network-mode=laptop-hotspot]').click()","!document.getElementById('phoneCodes').hidden&&document.getElementById('registrationAddress').textContent==='https://192.168.137.1:5443/'")
        wait_for("!document.getElementById('phoneCodes').hidden&&document.querySelectorAll('#phoneCodes>article').length===2&&document.querySelector('[data-qr=registration]').naturalWidth>0")
        result['two_step_phone_connection']=window.evaluate_js("!document.querySelector('#phoneCodes [data-qr=trust]')&&!!document.querySelector('details [data-qr=trust]')")
        action("document.querySelector('[data-page=sync]').click()","!!document.getElementById('adminFrame').contentDocument?.querySelector('.control-shell')")
        result['sync_embedded']=True
        result['sync_event_choices_removed']=window.evaluate_js("!document.getElementById('adminFrame').contentDocument.querySelector('#remoteEvent,#linkEventForm,[data-activate-event]')")
        action("document.getElementById('adminFrame').contentDocument.getElementById('uploadForm').requestSubmit()",
               "!document.getElementById('adminFrame').contentDocument.getElementById('uploadPreview').hidden")
        result['settings_transfer_progress']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return !d.getElementById('uploadProgressPanel').hidden&&d.getElementById('uploadProgress').value===100&&d.getElementById('uploadProgressNames').textContent.includes('PRINT TEST 2');})()")
        # Release workflow uses only these synthetic smoke-test attendees.
        with host.core.app.app_context():
            host.core.get_db().execute('UPDATE event_attendees SET paid=1,physical_printed=1,revision=revision+1')
            host.core.get_db().commit()
        action("document.querySelector('[data-page=admin]').click()",
               "!!document.getElementById('adminFrame').contentDocument?.getElementById('eventReleaseSelectAll')")
        action("(()=>{const d=document.getElementById('adminFrame').contentDocument,s=d.getElementById('eventAdminView');s.value='release';s.dispatchEvent(new Event('change'));const q=d.getElementById('eventSearch');q.value='PRINT TEST 1';q.dispatchEvent(new Event('input'));d.getElementById('eventReleaseSelectAll').click();})()",
               "document.getElementById('adminFrame').contentDocument.querySelectorAll('.event-release-select:checked').length===1")
        result['bulk_release_selects_visible_only']=window.evaluate_js("document.getElementById('adminFrame').contentDocument.querySelector('.event-release-select:checked').value==='11111111111111111111111111111111'")
        window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument,q=d.getElementById('eventSearch');q.value='';q.dispatchEvent(new Event('input'));d.getElementById('eventReleaseSelectAll').click();d.getElementById('eventReleaseSelected').click();})()")
        wait_for("document.getElementById('adminFrame').contentDocument.getElementById('eventConfirmDialog').open")
        with host.core.app.app_context():
            host.core.get_db().execute("UPDATE event_attendees SET revision=revision+1 WHERE key=?",('2'*32,))
            host.core.get_db().commit()
        action("document.getElementById('adminFrame').contentDocument.getElementById('eventConfirmYes').click()",
               "document.getElementById('adminFrame').contentDocument.getElementById('eventReleaseBatchStatus').textContent.includes('1 of 2 IDs released.')")
        wait_for("!document.getElementById('adminFrame').contentDocument.getElementById('eventReleaseSelected').disabled")
        result['bulk_release_conflict_keeps_pending']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return d.querySelector('[data-key=\"11111111111111111111111111111111\"]').dataset.released==='1'&&d.querySelector('[data-key=\"22222222222222222222222222222222\"]').dataset.released==='0'&&d.getElementById('eventReleaseBatchStatus').textContent.includes('another window');})()")
        action("document.getElementById('adminFrame').contentDocument.getElementById('eventReleaseSelected').click()",
               "document.getElementById('adminFrame').contentDocument.getElementById('eventConfirmDialog').open")
        action("document.getElementById('adminFrame').contentDocument.getElementById('eventConfirmYes').click()",
               "document.getElementById('adminFrame').contentDocument.getElementById('eventReleaseBatchStatus').textContent==='1 of 1 IDs released.'")
        wait_for("document.getElementById('adminFrame').contentDocument.getElementById('eventCompletedCount').textContent==='2'")
        result['bulk_release_manual_retry_completes']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return [...d.querySelectorAll('.event-release-select')].every(input=>input.disabled&&!input.checked)&&d.getElementById('eventReleaseSelected').disabled;})()")
        result.update(release_scan_smoke_test(host,action,wait_for))
        with host.core.app.app_context():
            host.core.get_db().execute("INSERT INTO sheet_accounts_cache SELECT COALESCE(MAX(sheet_row),0)+1,'Synthetic pastor','2','CONTRIBUTION TEST CHURCH','','Pastor' FROM sheet_accounts_cache")
            host.core.get_db().commit()
        action("document.getElementById('adminFrame').contentDocument.getElementById('eventFinanceTab').click()",
               "document.getElementById('adminFrame').contentDocument.querySelectorAll('#eventFinanceChurchRows input').length===2")
        result['finance_tab_and_readonly_fee']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return !d.getElementById('eventFinancePanel').hidden&&d.querySelector('.event-roster-wrap').hidden&&d.querySelector('.event-bulk-print').hidden&&d.getElementById('eventFinanceFee').readOnly&&d.getElementById('eventFinanceSaveFee').disabled&&d.getElementById('eventFinancePaid').textContent==='2 / 2';})()")
        result.update(contribution_edit_smoke_test(host,"document.getElementById('adminFrame').contentDocument",action,wait_for,'desktop'))
        action("document.getElementById('adminFrame').contentDocument.getElementById('eventFinanceUnlock').click()",
               "document.getElementById('adminFrame').contentDocument.getElementById('eventFinanceUnlockDialog').open")
        action("(()=>{const d=document.getElementById('adminFrame').contentDocument;d.getElementById('eventFinancePassword').value='Wrong synthetic password';d.getElementById('eventFinanceUnlockForm').requestSubmit();})()",
               "document.getElementById('adminFrame').contentDocument.getElementById('eventFinanceUnlockError').textContent.includes('Incorrect website')")
        result['finance_wrong_password_denied']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return d.getElementById('eventFinanceFee').readOnly&&d.getElementById('eventFinancePassword').value==='';})()")
        action("(()=>{const d=document.getElementById('adminFrame').contentDocument;d.getElementById('eventFinancePassword').value='SyntheticFinancePass!';d.getElementById('eventFinanceUnlockForm').requestSubmit();})()",
               "!document.getElementById('adminFrame').contentDocument.getElementById('eventFinanceFee').readOnly")
        result['finance_offline_password_unlock']=not window.evaluate_js("document.getElementById('adminFrame').contentDocument.getElementById('eventFinanceUnlockDialog').open") and len(manual_requests)==1
        action("(()=>{const d=document.getElementById('adminFrame').contentDocument,i=d.getElementById('eventFinanceFee');i.value='300.50';i.dispatchEvent(new Event('input'));d.getElementById('eventFinanceFeeForm').requestSubmit();})()",
               "document.getElementById('adminFrame').contentDocument.getElementById('eventFinanceRegistration').textContent.includes('601.00')")
        result['finance_registration_fee_and_area_totals']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return d.getElementById('eventFinanceFee').value==='300.50'&&d.getElementById('eventFinanceAreaRows').textContent.includes('601.00')&&d.getElementById('eventFinancePaidCount').textContent==='2';})()")
        window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument,inputs=[...d.querySelectorAll('#eventFinanceChurchRows input')];inputs.forEach((input,index)=>{input.value=index?'50.00':'125.25';input.dispatchEvent(new Event('input'));});})()")
        result['finance_church_inputs_total_before_save']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return d.getElementById('eventFinanceEnteredTotal').textContent.includes('175.25')&&d.getElementById('eventFinancePDF').getAttribute('aria-disabled')==='true'&&d.getElementById('eventFinanceContributions').textContent.includes('0.00');})()")
        action("document.getElementById('adminFrame').contentDocument.getElementById('eventFinanceSaveChurches').click()",
               "document.getElementById('adminFrame').contentDocument.getElementById('eventFinanceTotal').textContent.includes('776.25')")
        result['finance_church_save_and_combined_total']=window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;return d.getElementById('eventFinanceContributions').textContent.includes('175.25')&&d.getElementById('eventFinancePDF').getAttribute('aria-disabled')==='false'&&d.getElementById('eventFinanceUnsaved').textContent==='No unsaved church contributions.';})()")
        window.evaluate_js("(()=>{const d=document.getElementById('adminFrame').contentDocument;d.defaultView.fetch(d.getElementById('eventFinancePDF').href,{credentials:'same-origin'}).then(async response=>{const bytes=new Uint8Array(await response.arrayBuffer());d.body.dataset.financePdf=(response.status===200&&response.headers.get('Content-Type').includes('application/pdf')&&bytes.length>1000&&String.fromCharCode(...bytes.slice(0,5))==='%PDF-')?'ok':'failed';});})()")
        wait_for("document.getElementById('adminFrame').contentDocument.body.dataset.financePdf==='ok'")
        result['finance_pdf_download_response']=True
        result.update(finance_ledger_smoke_test(host,"document.getElementById('adminFrame').contentDocument",action,wait_for,'desktop'))
        if host.capture:
            window.evaluate_js("document.getElementById('adminFrame').contentDocument.getElementById('eventFinancePanel').scrollIntoView({block:'start'})")
            time.sleep(.2)
            from System import Action
            from System.IO import MemoryStream
            from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat
            stream=MemoryStream();tasks=[]
            window.native.Invoke(Action(lambda:tasks.append(window.native.webview.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,stream))))
            if not tasks[0].Wait(10000):raise RuntimeError('Finance preview capture timed out.')
            image=Path(host.capture);image.with_name(image.stem+'-finance'+image.suffix).write_bytes(bytes(stream.ToArray()));stream.Dispose()
        action("document.getElementById('adminFrame').contentDocument.getElementById('eventFinanceLock').click()",
               "(()=>{const d=document.getElementById('adminFrame').contentDocument;return d.getElementById('eventFinanceFee').readOnly&&[...d.querySelectorAll('#eventFinanceChurchRows input')].every(input=>!input.readOnly);})()")
        result['finance_fee_lock_keeps_contributions_editable']=window.evaluate_js("[...document.getElementById('adminFrame').contentDocument.querySelectorAll('#eventFinanceChurchRows input')].every(input=>!input.readOnly)")
        action("document.querySelector('[data-page=updates]').click()","!document.getElementById('updatesPage').hidden")
        result['app_updates_manual_only']=not update_requests
        result['app_update_current_version']=window.evaluate_js("document.getElementById('appCurrentVersion').textContent==="+json.dumps(APP_VERSION))
        action("document.getElementById('checkAppUpdates').click()","!document.getElementById('downloadAppUpdate').hidden")
        result['app_update_release_notes_plain_text']=window.evaluate_js("document.getElementById('appUpdateNotesText').textContent==='<b>Test update notes remain plain text</b>'&&!document.querySelector('#appUpdateNotesText b')")
        result['app_update_download_is_separate']=len(update_requests)==1
        action("document.getElementById('downloadAppUpdate').click()","!document.getElementById('installAppUpdate').hidden")
        result['app_update_verified_ready']=len(update_requests)==2 and host.updater.snapshot()['status']=='ready' and window.evaluate_js("document.getElementById('appUpdateProgress').value===100")
        # The synthetic installer is never executed. User-declined install is a no-op.
        window.evaluate_js("window.confirm=()=>false;document.getElementById('installAppUpdate').click()")
        result['app_update_install_declined']=host.updater.snapshot()['status']=='ready' and not list((Path(host.core.data_path())/'updates').glob('handoff-*'))
        remembered_setup=host.core.load_settings()['desktop_setup']
        old_csrf=window.evaluate_js("document.querySelector('meta[name=desktop-csrf]').content")
        window.evaluate_js("document.getElementById('lockSoftware').click()")
        wait_for("document.querySelector('meta[name=desktop-csrf]').content!=="+json.dumps(old_csrf))
        wait_for("!document.getElementById('login').hidden")
        result['software_lock']=True
        action("document.getElementById('loginPassword').value='Abcdef';document.getElementById('loginForm').requestSubmit()","!document.getElementById('workspace').hidden")
        result['setup_progress_remembered']=host.core.load_settings()['desktop_setup']==remembered_setup
        result.update(mobile_finance_smoke_test(host,action,wait_for))
        result['renderer']=str(window.gui.renderer)
        result['ok']=all(value for key,value in result.items() if key not in ('ok','external_browser_calls','renderer')) and result['external_browser_calls']==0
    except Exception as exc:
        import traceback
        result.update(error=str(exc),traceback=traceback.format_exc())
    finally:
        webbrowser.open=original_browser;host.core.setup_website_event=original_setup
        host.core.website_request=original_request;host.inspect_networks=original_inspect
        host.core.app.config['PRINTER_LIST_HANDLER']=original_printers
        host.core.app.config['NATIVE_PRINT_HANDLER']=original_print
        host.prepare_phones=original_prepare
        Path(report).write_text(json.dumps(result,indent=2),encoding='utf-8');window.destroy()


def self_test(report):
    """Exercise the bundled app and local TLS without touching real data/network settings."""
    with tempfile.TemporaryDirectory(prefix='iowo-self-test-') as directory:
        os.environ['IOWO_DATA_DIR']=directory
        os.environ['IOWO_SEED_DISABLED']='1'
        import app as core
        with core.app.app_context():
            core.initialize_storage()
        certificates=ensure_certificates(directory,[])
        with socket.socket() as listener:
            listener.bind(('127.0.0.1',0))
            port=listener.getsockname()[1]
        server=start_server(core.app,'127.0.0.1',port,certificates)
        try:
            result=local_health('https://localhost:'+str(port)+'/healthz',certificates['ca'])
            client=core.app.test_client()
            result['welcome_status']=client.get('/').status_code
            result['admin_status']=client.get('/event-registration?tab=admin').status_code
            result['tls_verified']=True
            result['wifi_qr_size']=list(qr_picture(wifi_payload('IOWO test hotspot','test-only-password')).size)
            result['registration_qr_size']=list(qr_picture('https://192.168.137.1:5443/').size)
            image=core.event_render_id(dict(id_design='ready_made',start_date='2026-12-20',kind='District Convention',theme=core.EVENT_HARVEST_THEME,scripture=core.EVENT_HARVEST_SCRIPTURE),
                dict(name='PACKAGED ID TEST',area='1',church='Test Church',key='a'*32),background=b'')
            with Image.open(io.BytesIO(image)) as rendered:
                result['printable_id_size']=list(rendered.size)
            if os.name=='nt':
                import tkinter as tk
                root=tk.Tk()
                root.withdraw()
                window=PreparationWindow(root,preview=True)
                window.network=dict(ssid='IOWO test hotspot',password='test-only-password')
                window.result=dict(hotspot_ready=True,phone_url='https://192.168.137.1:5443/',
                                   setup_url='http://192.168.137.1:5080/connect')
                window.certificates=certificates
                try:
                    window.connections()
                    for widget in root.winfo_children():
                        if isinstance(widget,tk.Toplevel):widget.withdraw()
                    root.update_idletasks()
                    result['connection_qr_widgets']=len(window.qr_images)
                    if result['connection_qr_widgets']!=3:
                        raise RuntimeError('The connection window did not render all three QR codes.')
                    result['connections_inside_main_window']=(window.dashboard_visible and window.current_page=='phones'
                        and not any(isinstance(widget,tk.Toplevel) for widget in root.winfo_children()))
                    if not result['connections_inside_main_window']:
                        raise RuntimeError('Phone connections must render inside the main application.')
                finally:
                    window.close()
            result['printer_optional_startup']=not setup_items(dict(hotspot_ready=True,password_ready=True,
                event_ready=True,firewall_ready=True,printer_ready=False))
            result['no_system_network_changes']=True
            Path(report).write_text(json.dumps(result,indent=2),encoding='utf-8')
            if result['welcome_status']!=200 or result['admin_status']!=200:
                raise RuntimeError('Bundled interface self-test failed.')
        finally:
            server.stop()


def main():
    parser=argparse.ArgumentParser(description=TITLE)
    parser.add_argument('--preview',action='store_true')
    parser.add_argument('--preview-dashboard',choices=['home','phones','settings','details'])
    parser.add_argument('--capture')
    parser.add_argument('--self-test',action='store_true')
    parser.add_argument('--desktop-smoke-test',action='store_true',help='Test the actual embedded window with temporary data only.')
    parser.add_argument('--release-scan-smoke-test',action='store_true',help='Test release scanning with temporary records and a synthetic camera only.')
    parser.add_argument('--report',default='self-test.json')
    parser.add_argument('--version-report',help=argparse.SUPPRESS)
    args=parser.parse_args()
    args.desktop_smoke_test=args.desktop_smoke_test or args.release_scan_smoke_test
    if args.version_report:
        Path(args.version_report).write_text(json.dumps(dict(version=APP_VERSION)),encoding='utf-8')
        return
    smoke_directory=None
    if args.desktop_smoke_test:
        smoke_directory=tempfile.TemporaryDirectory(prefix='iowo-desktop-smoke-')
        os.environ['IOWO_DATA_DIR']=smoke_directory.name
        os.environ['IOWO_SEED_DISABLED']='1'
    args.preview=args.preview or bool(args.preview_dashboard)
    if args.self_test:
        try:
            self_test(args.report)
        except Exception as exc:
            import traceback
            Path(args.report).write_text(json.dumps(dict(ok=False,error=str(exc),traceback=traceback.format_exc()),indent=2),encoding='utf-8')
            raise SystemExit(1)
        return
    if not args.preview:
        from logging.handlers import RotatingFileHandler
        data_dir=Path(os.environ.get('IOWO_DATA_DIR') or Path(os.environ.get('LOCALAPPDATA',Path.home()))/'IOWO District4 Offline')
        data_dir.mkdir(parents=True,exist_ok=True)
        logging.basicConfig(level=logging.INFO,handlers=[RotatingFileHandler(data_dir/'application.log',maxBytes=2*1024*1024,backupCount=2,encoding='utf-8')],format='%(asctime)s %(levelname)s %(message)s')
    if os.name=='nt':
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except (AttributeError,OSError):
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except (AttributeError,OSError):
                pass
    if not args.preview:
        try:
            run_desktop(args)
        except Exception as exc:
            logging.exception('Embedded workspace could not open')
            if args.desktop_smoke_test:
                Path(args.report).write_text(json.dumps(dict(ok=False,error=str(exc))),encoding='utf-8')
                raise SystemExit(1)
            ctypes.windll.user32.MessageBoxW(None,startup_error_message(exc,data_dir/'application.log'),TITLE,0x10)
        finally:
            if smoke_directory:
                logging.shutdown()
                smoke_directory.cleanup()
        if args.desktop_smoke_test and not json.loads(Path(args.report).read_text(encoding='utf-8')).get('ok'):
            raise SystemExit(1)
        return
    import tkinter as tk
    root=tk.Tk()
    def callback_error(kind,value,trace):
        from tkinter import messagebox
        logging.error('Interface action failed',exc_info=(kind,value,trace))
        messagebox.showerror(TITLE,'This action could not finish. Your data is retained. '+str(value),parent=root)
    root.report_callback_exception=callback_error
    window=PreparationWindow(root,args.preview,args.capture)
    if args.preview_dashboard:
        def demo_dashboard():
            window.network=dict(ssid='IOWO Registration Hotspot',password='preview-only-password')
            window.result=dict(ready=False,hotspot_ready=True,password_ready=True,event_ready=True,
                firewall_ready=False,printer_ready=False,admin_url='https://localhost:5443/event-registration?tab=admin',
                phone_url='https://192.168.137.1:5443/',setup_url='http://192.168.137.1:5080/connect',
                local_address='192.168.137.1',port=5443)
            window.certificates=dict(fingerprint='0'*64)
            window.summary.set(preparation_summary(window.result))
            window.address.set('Design preview · No system or network changes')
            window.show_main(args.preview_dashboard)
        root.after(2200,demo_dashboard)
    root.mainloop()


if __name__=='__main__':
    main()
