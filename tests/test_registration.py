"""Offline, website API and recovery checks; no production data or cloud calls."""
import hashlib
import io
import json
import os
import re
import socket
import time
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from flask import Flask, g
from PIL import Image
import requests

BOOT = tempfile.TemporaryDirectory(prefix='iowo-tests-bootstrap-')
os.environ['IOWO_DATA_DIR'] = BOOT.name
os.environ['IOWO_SEED_DISABLED'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app as core
import launcher
import registration_sync as exchange

EVENT='a'*32
PHOTO=None
buffer=io.BytesIO()
Image.new('RGB',(400,400),'#c9aa88').save(buffer,'PNG')
PHOTO=buffer.getvalue()


class RegistrationFixture(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory(prefix='iowo-test-')
        self.addCleanup(self.directory.cleanup)
        self.root=Path(self.directory.name)
        core.app.config.update(DATA_DIR=str(self.root),DATABASE=str(self.root/'registration.db'),
                               TESTING=True,SECRET_KEY='test-session-only',SESSION_COOKIE_SECURE=False)
        core.set_admin_password('Abcdef')
        settings=core.load_settings();settings['website_event_key']=EVENT;core.save_settings(settings)
        with core.app.app_context():
            core.initialize_storage()
            self.photo=core.event_asset_write(PHOTO)
            self.background=core.event_asset_write((core.APP_ROOT/'static/event/harvest-convention-2026-template.png').read_bytes())
            db=core.get_db()
            db.execute('''INSERT INTO registration_events
                (key,name,kind,start_date,end_date,theme,scripture,background,id_design,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                (EVENT,'District Convention 2026','District Convention','2026-12-20','2026-12-23',
                 core.EVENT_HARVEST_THEME,core.EVENT_HARVEST_SCRIPTURE,self.background,'ready_made',core.utc_now_iso(),core.utc_now_iso()))
            db.execute("INSERT INTO sheet_accounts_cache VALUES (1,'Pastor Test','1','Test Church','Test Address','Pastor')")
            db.commit()
            self.event_id=core.event_current()['id']
            self.church=next(item['key'] for item in core.event_directory()[0] if item['church_id']=='Test Church')
        self.client=core.app.test_client()

    def csrf(self,client=None,admin=False):
        client=client or self.client
        with client.session_transaction() as state:
            state['event_csrf']='csrf-test'
            if admin:
                state['event_admin_until']=core.time.time()+3600
        return {'X-CSRF-Token':'csrf-test'}

    def create_person(self,key=None,**changes):
        key=key or uuid.uuid4().hex
        with core.app.app_context():
            db=core.get_db()
            number=db.execute('SELECT next_number FROM registration_events WHERE id=?',(self.event_id,)).fetchone()[0]
            person=dict(key=key,event_id=self.event_id,number=number,name='Test Delegate',birthday='1990-01-01',
                        contact='',area='1',church='Test Church',address='Test Address',pastor='Pastor Test',
                        new_church=0,created_at=core.utc_now_iso(),updated_at=core.utc_now_iso(),photo=self.photo,
                        complete=1,paid=0,printed=0,physical_printed=0,released=0)
            person.update(changes)
            db.execute('UPDATE registration_events SET next_number=next_number+1 WHERE id=?',(self.event_id,))
            db.execute('INSERT INTO event_attendees('+','.join(person)+') VALUES ('+','.join('?' for _ in person)+')',tuple(person.values()))
            db.commit()
            return core.local_document(db.execute('SELECT * FROM event_attendees WHERE key=?',(key,)).fetchone())

    def db_person(self,key):
        with core.app.app_context():
            return dict(core.get_db().execute('SELECT * FROM event_attendees WHERE key=?',(key,)).fetchone())

    def registration(self,name='New Delegate',client=None):
        client=client or self.client
        self.assertEqual(client.get('/event-registration').status_code,200)
        with client.session_transaction() as state:
            token=state['event_csrf'];key=state['event_form_key']
        response=client.post('/event-registration/details',data=dict(csrf_token=token,event_id=self.event_id,
            event_key=EVENT,form_key=key,name=name,birthday='1990-01-01',contact='',area='1',church_key=self.church))
        self.assertEqual(response.status_code,200,response.data)
        return key,token

class RegistrationTests(RegistrationFixture):
    def test_six_phones_save_details_photos_and_confirm_over_offline_https(self):
        with tempfile.TemporaryDirectory() as directory:
            certificates=launcher.ensure_certificates(directory,[])
            server=launcher.start_server(core.app,'127.0.0.1',0,certificates)
            self.addCleanup(server.stop)
            base='https://127.0.0.1:'+str(server.socket.getsockname()[1])
            def register(index):
                with requests.Session() as phone:
                    phone.trust_env=False
                    phone.verify=str(certificates['ca'])
                    page=phone.get(base+'/event-registration',timeout=10)
                    self.assertEqual(page.status_code,200)
                    csrf=re.search(r'name="csrf_token" value="([^"]+)"',page.text).group(1)
                    key=re.search(r'name="form_key" value="([^"]+)"',page.text).group(1)
                    details=phone.post(base+'/event-registration/details',data=dict(csrf_token=csrf,event_id=self.event_id,
                        event_key=EVENT,form_key=key,name='Offline phone '+str(index),birthday='1990-01-01',
                        contact='',area='1',church_key=self.church),timeout=20)
                    self.assertEqual(details.status_code,200,details.text)
                    photo=phone.post(base+'/event-registration/photo/'+key,data=dict(csrf_token=csrf,camera_capture='1'),
                        files={'photo':('capture.png',PHOTO,'image/png')},timeout=20)
                    self.assertEqual(photo.status_code,200,photo.text)
                    review=phone.get(base+photo.json()['redirect'],timeout=20)
                    self.assertEqual(review.status_code,200,review.text)
                    revision=re.search(r'name="revision" value="(\d+)"',review.text).group(1)
                    for _ in range(2):
                        confirmed=phone.post(base+'/event-registration/review/'+key,
                            data=dict(csrf_token=csrf,revision=revision),timeout=20)
                        self.assertEqual(confirmed.status_code,200,confirmed.text)
                    return key
            try:
                with patch('app.website_request',side_effect=AssertionError('Phone registration must stay offline')):
                    with ThreadPoolExecutor(max_workers=6) as pool:keys=list(pool.map(register,range(6)))
                people=[self.db_person(key) for key in keys]
                self.assertEqual(sorted(person['number'] for person in people),list(range(1,7)))
                self.assertTrue(all(person['complete'] and person['photo'] for person in people))
            finally:server.stop()

    def test_fresh_install_waits_for_website_instead_of_creating_a_seed_event(self):
        with tempfile.TemporaryDirectory() as directory,patch.dict(core.app.config,DATA_DIR=directory,DATABASE=str(Path(directory)/'fresh.db')):
            with core.app.app_context():
                core.initialize_storage()
                self.assertIsNone(core.event_current())

    def test_no_internet_calls_on_startup_pages_or_registration(self):
        with patch('requests.request',side_effect=AssertionError('Unexpected online synchronization')):
            with core.app.app_context():core.initialize_storage()
            self.assertEqual(self.client.get('/').status_code,200)
            self.assertEqual(self.client.get('/event-registration?tab=admin').status_code,200)
            key,token=self.registration()
            photo=self.client.post('/event-registration/photo/'+key,data={'csrf_token':token,'camera_capture':'1','photo':(io.BytesIO(PHOTO),'capture.png')})
            self.assertEqual(photo.status_code,200,photo.data)
            person=self.db_person(key)
            confirmed=self.client.post('/event-registration/review/'+key,data=dict(csrf_token=token,revision=person['revision']))
            self.assertEqual(confirmed.status_code,200,confirmed.data)

    def test_phone_save_errors_preserve_http_status_and_explain_expired_form(self):
        response=self.client.post('/event-registration/details',data=dict(csrf_token='expired'))
        self.assertEqual(response.status_code,400)
        self.assertFalse(response.json['ok'])
        self.assertIn('Reload Event Registration',response.json['error'])
        response=self.client.post('/event-registration/photo/'+'f'*32,data=dict(csrf_token=self.csrf()['X-CSRF-Token']))
        self.assertEqual(response.status_code,403)
        self.assertFalse(response.json['ok'])

    def test_draft_review_and_confirmation_are_owned_numbered_and_idempotent(self):
        key,token=self.registration()
        self.assertIsNone(self.db_person(key)['number'])
        self.assertFalse(self.db_person(key)['complete'])
        other=core.app.test_client()
        self.assertEqual(other.get('/event-registration/photo/'+key).status_code,403)
        response=self.client.post('/event-registration/photo/'+key,data={'csrf_token':token,'camera_capture':'1','photo':(io.BytesIO(PHOTO),'camera.png')})
        self.assertEqual(response.status_code,200,response.data)
        review=self.client.get('/event-registration/image/'+key+'/review.png')
        self.assertEqual(review.status_code,200)
        with Image.open(io.BytesIO(review.data)) as image:self.assertEqual(image.size,(600,900))
        self.assertEqual(self.client.get('/event-registration/image/'+key+'/id.png').status_code,403)
        self.assertEqual(self.client.get('/event-registration/ticket/'+key).status_code,404)
        before=self.db_person(key)
        self.assertEqual(self.client.post('/event-registration/review/'+key,data=dict(csrf_token=token,revision=before['revision']-1)).status_code,400)
        for _ in range(2):
            response=self.client.post('/event-registration/review/'+key,data=dict(csrf_token=token,revision=before['revision']))
            self.assertEqual(response.status_code,200,response.data)
        person=self.db_person(key)
        self.assertEqual(person['number'],1)
        self.assertEqual(person['created_at'],before['created_at'])
        self.assertEqual(self.client.get('/event-registration/ticket/'+key).status_code,200)

    def test_simultaneous_confirmation_has_unique_numbers(self):
        people=[self.create_person(name='Concurrent '+str(index),complete=0,number=None) for index in range(10)]
        def confirm(person):
            client=core.app.test_client()
            headers=self.csrf(client)
            with client.session_transaction() as state:state['event_registration_key']=person['key']
            return client.post('/event-registration/review/'+person['key'],headers=headers,data={'revision':1}).status_code
        with ThreadPoolExecutor(max_workers=6) as pool:
            statuses=list(pool.map(confirm,people))
        self.assertEqual(statuses,[200]*10)
        with core.app.app_context():
            numbers=[row[0] for row in core.get_db().execute('SELECT number FROM event_attendees WHERE complete=1')]
        self.assertEqual(len(set(numbers)),10)

    def test_payment_physical_print_and_release_keep_existing_rules(self):
        person=self.create_person()
        headers=self.csrf(admin=True)
        url='/event-registration/admin/status/'+person['key']
        self.assertEqual(self.client.post(url,headers=headers,data=dict(field='released',value='1',revision=1,confirm='yes')).status_code,400)
        self.assertEqual(self.client.get('/event-registration/image/'+person['key']+'/id.png?download=1').status_code,200)
        self.assertEqual(self.db_person(person['key'])['physical_printed'],0)
        response=self.client.post(url,headers=headers,data=dict(field='paid',value='1',revision=1))
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(self.client.post(url,headers=headers,data=dict(field='physical_printed',value='1',revision=2)).status_code,400)
        self.assertEqual(self.client.post(url,headers=headers,data=dict(field='physical_printed',value='1',revision=2,physical_confirmed='yes')).status_code,200)
        self.assertEqual(self.client.post(url,headers=headers,data=dict(field='released',value='1',revision=3,confirm='yes')).status_code,200)
        self.assertEqual(self.client.post(url,headers=headers,data=dict(field='paid',value='0',revision=4,confirm='yes')).status_code,400)
        self.assertEqual(self.client.post(url,headers=headers,data=dict(field='released',value='0',revision=1,confirm='yes')).status_code,409)

    def test_admin_pages_print_document_and_mobile_controls_render(self):
        person=self.create_person()
        headers=self.csrf(admin=True)
        for path in ['/event-registration?tab=admin','/event-registration/print/'+person['key'],
                     '/event-registration/release/'+person['key'],'/offline/sync']:
            response=self.client.get(path)
            self.assertEqual(response.status_code,200,(path,response.data[:300]))
        response=self.client.post('/event-registration/admin/print/prepare',headers=headers,data=dict(event_id=self.event_id,keys=[person['key']]))
        self.assertEqual(response.status_code,200,response.data)
        self.assertIn('size:100mm 148mm;margin:3.0mm 4.0mm 4.0mm 3.0mm',response.json['html'])
        self.assertIn('width:93mm;height:141mm',response.json['html'])
        self.assertEqual((response.json['width_mm'],response.json['height_mm']),(93,141))
        self.assertEqual((response.json['paper_width_mm'],response.json['paper_height_mm']),(100,148))
        self.assertEqual((response.json['offset_x_mm'],response.json['offset_y_mm']),(-.5,-.5))
        image=self.client.get('/event-registration/image/'+person['key']+'/id.png')
        with Image.open(io.BytesIO(image.data)) as printed:
            dpi_x,dpi_y=printed.info['dpi']
            self.assertAlmostEqual(printed.width/dpi_x*25.4,93,delta=.01)
            self.assertAlmostEqual(printed.height/dpi_y*25.4,141,delta=.01)
        self.assertEqual(self.db_person(person['key'])['physical_printed'],0)

    def test_csrf_local_only_controls_and_public_data_boundaries(self):
        person=self.create_person(contact='private-phone')
        self.assertEqual(self.client.post('/offline/sync/events').status_code,403)
        headers=self.csrf(admin=True)
        self.assertEqual(self.client.post('/offline/sync/events',headers=headers,environ_base={'REMOTE_ADDR':'192.168.137.9'}).status_code,403)
        self.assertEqual(self.client.post('/event-registration/admin/status/'+person['key'],headers={**headers,'Origin':'https://evil.example'},data={}).status_code,403)
        progress=self.client.get('/event-registration/progress?list=1')
        body=json.dumps(progress.json)
        self.assertNotIn('private-phone',body)
        self.assertNotIn(person['key'],body)
        self.assertEqual(core.app.test_client().get('/event-registration/image/'+person['key']+'/photo.png').status_code,403)
        thumbnail=self.client.get('/event-registration/thumbnail/'+str(self.event_id)+'/1.jpg')
        with Image.open(io.BytesIO(thumbnail.data)) as image:self.assertEqual(image.size,(80,96))

    def test_duplicate_review_and_cancel_never_consume_numbers(self):
        self.create_person(name='Existing Delegate')
        self.client.get('/event-registration')
        with self.client.session_transaction() as state:token,key=state['event_csrf'],state['event_form_key']
        data=dict(csrf_token=token,event_id=self.event_id,event_key=EVENT,form_key=key,name='Existing Delegate',birthday='1990-01-01',area='1',church_key=self.church)
        rejected=self.client.post('/event-registration/details',data=data)
        self.assertEqual(rejected.status_code,409)
        self.assertEqual(rejected.json['code'],'POSSIBLE_DUPLICATE')
        self.assertEqual(self.client.post('/event-registration/details',data={**data,'duplicate_confirm':'yes'}).status_code,200)
        cancelled=self.client.post('/event-registration/cancel/'+key,data=dict(csrf_token=token,confirm='yes'))
        self.assertEqual(cancelled.status_code,200)
        with core.app.app_context():self.assertEqual(core.event_current()['next_number'],2)

    def test_backup_contains_database_and_photos_and_rejects_tampering(self):
        person=self.create_person()
        with core.app.app_context():
            backup=core.create_backup()
            manifest=core.validate_backup(backup)
            self.assertIn(self.photo,manifest['images'])
        with zipfile.ZipFile(backup) as archive:
            self.assertNotIn('settings.json',archive.namelist())
            database=archive.read('registration.db')
        candidate=self.root/'tampered.zip'
        with zipfile.ZipFile(candidate,'w') as archive:
            archive.writestr('registration.db',database)
            archive.writestr('manifest.json',json.dumps(manifest))
            archive.writestr('event_assets/'+self.photo,b'wrong')
            archive.writestr('../outside.txt','no')
        with self.assertRaises(ValueError):core.validate_backup(candidate)

    def test_restore_preserves_source_images_and_sync_identity(self):
        person=self.create_person(paid=1)
        with core.app.app_context():backup=core.create_backup()
        pending=self.root/'restore-pending.zip'
        pending.write_bytes(backup.read_bytes())
        with core.app.app_context():
            core.get_db().execute("UPDATE event_attendees SET name='Changed after backup'")
            core.get_db().commit()
        self.assertTrue(launcher.apply_pending_restore(core))
        self.assertEqual(self.db_person(person['key'])['name'],'Test Delegate')
        self.assertTrue((self.root/'event_assets'/self.photo).is_file())
        self.assertFalse(pending.exists())


class ReleaseScanTests(RegistrationFixture):
    url='/event-registration/admin/release/scan'

    def scan(self,key,client=None,**changes):
        client=client or self.client
        payload=dict(ticket='https://iowod4tool.coresite.pro/event-registration/ticket/'+key,event_key=EVENT,approve='yes')
        payload.update(changes)
        return client.post(self.url,headers=self.csrf(client,admin=True),data=payload,
                           environ_overrides={'REMOTE_ADDR':'192.168.137.12'})

    def test_phone_scan_releases_original_ticket_and_updates_live_roster_and_sync_data(self):
        person=self.create_person(paid=1,physical_printed=1,printed=1)
        before=self.db_person(person['key'])
        headers=self.csrf(admin=True)
        progress=self.client.get('/event-registration/progress?admin=1&list=1').json
        with patch.object(core,'website_request',side_effect=AssertionError('No website exchange on scan')):
            response=self.scan(person['key'])
        self.assertEqual(response.status_code,200,response.text)
        self.assertFalse(response.json['already_released'])
        self.assertEqual(response.json['attendee']['released'],1)
        after=self.db_person(person['key'])
        self.assertEqual(after['revision'],before['revision']+1)
        for field in ('key','created_at','number','photo','paid','physical_printed'):
            self.assertEqual(after[field],before[field],field)
        refreshed=self.client.get('/event-registration/progress?admin=1&list=1&cursor='+progress['cursor']).json
        self.assertTrue(refreshed['changed'])
        self.assertEqual(refreshed['attendees'][0]['released'],1)
        with core.app.app_context():
            self.assertEqual(core.local_document(after)['released'],1)
            record=core.get_db().execute("SELECT ticket_key FROM offline_activity WHERE action='event_release_scan'").fetchone()
            self.assertEqual(record['ticket_key'],person['key'])

    def test_scan_requires_admin_csrf_same_origin_and_explicit_handover_approval(self):
        person=self.create_person(paid=1,physical_printed=1)
        payload=dict(ticket='https://iowod4tool.coresite.pro/event-registration/ticket/'+person['key'],event_key=EVENT,approve='yes')
        anonymous=core.app.test_client()
        self.assertEqual(anonymous.post(self.url,data=payload,headers=self.csrf(anonymous)).status_code,403)
        headers=self.csrf(admin=True)
        self.assertEqual(self.client.post(self.url,data=payload).status_code,400)
        self.assertEqual(self.client.post(self.url,data=payload,headers={**headers,'Origin':'https://evil.test'}).status_code,403)
        self.assertEqual(self.scan(person['key'],approve='').status_code,400)
        with self.client.session_transaction() as state:state['event_admin_until']=time.time()-1
        self.assertEqual(self.client.post(self.url,data=payload,headers=headers).status_code,403)
        self.assertEqual(self.db_person(person['key'])['released'],0)

    def test_unpaid_and_unprinted_ids_are_never_released_or_marked_printed(self):
        for paid,printed in ((0,0),(0,1),(1,0)):
            with self.subTest(paid=paid,printed=printed):
                person=self.create_person(paid=paid,physical_printed=printed,printed=1)
                before=self.db_person(person['key'])
                response=self.scan(person['key'])
                self.assertEqual(response.status_code,400,response.text)
                self.assertIn('payment and physical',response.json['error'])
                self.assertEqual(self.db_person(person['key']),before)

    def test_repeat_scan_after_lost_response_is_idempotent(self):
        person=self.create_person(paid=1,physical_printed=1)
        self.assertEqual(self.scan(person['key']).status_code,200)
        after=self.db_person(person['key'])
        response=self.scan(person['key'])
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.json['already_released'])
        self.assertEqual(self.db_person(person['key']),after)

    def test_concurrent_workers_release_once(self):
        person=self.create_person(paid=1,physical_printed=1)
        clients=[core.app.test_client() for _ in range(6)]
        for client in clients:self.csrf(client,admin=True)
        with ThreadPoolExecutor(max_workers=6) as workers:
            responses=list(workers.map(lambda client:self.scan(person['key'],client),clients))
        self.assertEqual([response.status_code for response in responses],[200]*6)
        self.assertEqual(sum(not response.json['already_released'] for response in responses),1)
        self.assertEqual(self.db_person(person['key'])['revision'],2)

    def test_stale_event_deleted_draft_missing_and_other_event_tickets_are_rejected(self):
        ready=self.create_person(paid=1,physical_printed=1)
        self.assertEqual(self.scan(ready['key'],event_key='b'*32).status_code,409)
        draft=self.create_person(complete=0,paid=1,physical_printed=1)
        deleted=self.create_person(deleted_at=core.utc_now_iso(),paid=1,physical_printed=1)
        with core.app.app_context():
            db=core.get_db()
            db.execute('''INSERT INTO registration_events
                (key,name,kind,start_date,end_date,theme,scripture,background,active,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,0,?,?)''',('b'*32,'Previous event','District Convention','2025-01-01','2025-01-02','','','',core.utc_now_iso(),core.utc_now_iso()))
            previous_id=db.execute("SELECT id FROM registration_events WHERE key=?",('b'*32,)).fetchone()[0]
            db.commit()
        previous=self.create_person(event_id=previous_id,paid=1,physical_printed=1)
        for person in (draft,deleted,previous,dict(key='f'*32)):
            with self.subTest(key=person['key']):
                self.assertEqual(self.scan(person['key']).status_code,404)
        self.assertEqual(self.db_person(ready['key'])['released'],0)

    def test_invalid_qrs_cannot_navigate_fetch_or_change_status(self):
        person=self.create_person(paid=1,physical_printed=1)
        valid='https://iowod4tool.coresite.pro/event-registration/ticket/'+person['key']
        for ticket in ('',person['key'],'javascript:alert(1)',valid.replace('ticket/','release/'),
                       valid.replace('iowod4tool.coresite.pro','evil.test'),valid+'?auto=1',valid+'#scan',
                       valid.replace('https://','https://worker@'),'x'*2049,'https://[broken'):
            with self.subTest(ticket=ticket[:90]):
                self.assertEqual(self.scan(person['key'],ticket=ticket).status_code,400)
        self.assertEqual(self.db_person(person['key'])['released'],0)

    def test_local_ticket_url_works_and_stale_manual_edits_conflict_after_scan(self):
        person=self.create_person(paid=1,physical_printed=1)
        response=self.scan(person['key'],ticket='http://localhost/event-registration/ticket/'+person['key'])
        self.assertEqual(response.status_code,200,response.text)
        status_url='/event-registration/admin/status/'+person['key']
        self.assertEqual(self.client.post(status_url,headers=self.csrf(admin=True),
            data=dict(field='released',value=0,confirm='yes',revision=1)).status_code,409)
        self.assertEqual(self.db_person(person['key'])['released'],1)

    def test_scanner_is_available_to_signed_in_mobile_workers_and_reader_is_local(self):
        self.csrf(admin=True)
        page=self.client.get('/event-registration?tab=admin')
        for control in ('eventScanRelease','eventReleaseScanner','eventReleaseVideo','eventReleaseScanStart'):
            self.assertIn('id="'+control+'"',page.text)
        self.assertIn('/static/vendor/jsqr-1.4.0.js',page.text)
        self.assertNotIn('cdn.jsdelivr',page.text)
        self.assertNotIn('id="eventScanRelease"',core.app.test_client().get('/event-registration?tab=admin').text)
        with self.client.get('/static/vendor/jsqr-1.4.0.js') as reader:
            self.assertEqual(reader.status_code,200)


class RaffleCouponTests(RegistrationFixture):
    url=ReleaseScanTests.url
    scan=ReleaseScanTests.scan

    def give(self,person,client=None,**changes):
        current=self.db_person(person['key'])
        payload=dict(action='coupon',revision=current['revision'],quantity=core.raffle_coupon_quantity(current['number']))
        payload.update(changes)
        return self.scan(person['key'],client,**payload)

    def test_coupon_tiers_include_all_confirmed_boundaries(self):
        for number,quantity in ((1,3),(100,3),(101,2),(199,2),(200,2),(299,2),(300,2),(301,1),(1000,1)):
            with self.subTest(number=number):
                person=self.create_person(number=number,paid=1,physical_printed=1)
                lookup=self.scan(person['key'],action='lookup',approve='')
                self.assertEqual(lookup.status_code,200,lookup.text)
                self.assertEqual(lookup.json['coupons']['quantity'],quantity)
                self.assertFalse(lookup.json['coupons']['released'])
                self.assertEqual(self.db_person(person['key'])['released'],0)
        for invalid in (None,0,-1,'100'):
            self.assertIsNone(core.raffle_coupon_quantity(invalid))

    def test_id_and_coupon_handovers_are_independent_and_preserve_ticket_identity(self):
        person=self.create_person(paid=1,physical_printed=1)
        before=self.db_person(person['key'])
        with patch.object(core,'website_request',side_effect=AssertionError('Coupon release must stay local')):
            coupon=self.give(person)
            self.assertEqual(coupon.status_code,200,coupon.text)
            self.assertFalse(coupon.json['already_released'])
            self.assertEqual(coupon.json['coupons']['quantity'],3)
            self.assertTrue(coupon.json['coupons']['released'])
            self.assertEqual(self.db_person(person['key']),before)
            released=self.scan(person['key'])
            self.assertEqual(released.json['attendee']['released'],1)
            self.assertTrue(released.json['coupons']['released'])
        second=self.create_person(number=200,paid=1,physical_printed=1)
        self.assertFalse(self.scan(second['key']).json['coupons']['released'])
        after_id=self.db_person(second['key'])
        self.assertEqual(self.give(second).json['coupons']['quantity'],2)
        self.assertEqual(self.db_person(second['key']),after_id)

    def test_repeated_and_concurrent_coupon_claims_issue_only_once(self):
        person=self.create_person(paid=1,physical_printed=1)
        clients=[core.app.test_client() for _ in range(6)]
        for client in clients:self.csrf(client,admin=True)
        with ThreadPoolExecutor(max_workers=6) as workers:
            results=list(workers.map(lambda client:self.give(person,client),clients))
        self.assertEqual([r.status_code for r in results],[200]*6)
        self.assertEqual(sum(not r.json['already_released'] for r in results),1)
        with core.app.app_context():
            receipt=dict(core.get_db().execute('SELECT * FROM offline_raffle_releases').fetchone())
            self.assertEqual(receipt['quantity'],3)
            self.assertEqual(receipt['ticket_key'],person['key'])
            self.assertEqual(receipt['event_key'],EVENT)
            self.assertEqual(core.get_db().execute("SELECT COUNT(*) FROM offline_activity WHERE action='raffle_coupon_release'").fetchone()[0],1)
        self.assertTrue(self.give(person,quantity=999,revision=0).json['already_released'])

    def test_coupon_quantity_and_stale_preview_cannot_override_server_rules(self):
        person=self.create_person(paid=1,physical_printed=1)
        self.assertEqual(self.give(person,quantity=999).status_code,409)
        self.assertEqual(self.scan(person['key'],action='coupon',quantity=3).status_code,400)
        self.assertEqual(self.give(person,approve='').status_code,400)
        self.scan(person['key'])
        self.assertEqual(self.give(person,revision=1).status_code,409)
        with core.app.app_context():
            core.get_db().execute('UPDATE event_attendees SET number=301,revision=revision+1 WHERE key=?',(person['key'],))
            core.get_db().commit()
        self.assertEqual(self.give(person,quantity=3).status_code,409)
        self.assertEqual(self.give(person).json['coupons']['quantity'],1)
        with core.app.app_context():
            core.get_db().execute('UPDATE event_attendees SET number=5,revision=revision+1 WHERE key=?',(person['key'],))
            core.get_db().commit()
        repeated=self.scan(person['key'],action='lookup')
        self.assertEqual(repeated.json['coupons']['quantity'],1)
        self.assertEqual(repeated.json['coupons']['attendee_number'],301)

    def test_coupon_issuance_requires_eligible_attendee_admin_csrf_and_active_event(self):
        for paid,printed in ((0,0),(0,1),(1,0)):
            person=self.create_person(paid=paid,physical_printed=printed)
            before=self.db_person(person['key'])
            self.assertEqual(self.give(person).status_code,400)
            self.assertEqual(self.db_person(person['key']),before)
        person=self.create_person(paid=1,physical_printed=1)
        self.assertEqual(self.give(person,event_key='b'*32).status_code,409)
        payload=dict(action='coupon',ticket='https://iowod4tool.coresite.pro/event-registration/ticket/'+person['key'],event_key=EVENT,approve='yes',quantity=3,revision=1)
        self.assertEqual(core.app.test_client().post(self.url,data=payload).status_code,403)
        self.csrf(admin=True)
        self.assertEqual(self.client.post(self.url,data=payload).status_code,400)
        with core.app.app_context():
            self.assertEqual(core.get_db().execute('SELECT COUNT(*) FROM offline_raffle_releases').fetchone()[0],0)

    def test_coupon_receipt_survives_backup_restore_and_prevents_reissue(self):
        person=self.create_person(paid=1,physical_printed=1)
        self.assertEqual(self.give(person).status_code,200)
        with core.app.app_context():
            backup=core.create_backup()
            core.get_db().execute('DELETE FROM offline_raffle_releases')
            core.get_db().commit()
        pending=Path(core.data_path('restore-pending.zip'))
        pending.write_bytes(backup.read_bytes())
        self.assertTrue(launcher.apply_pending_restore(core))
        repeated=self.give(person)
        self.assertEqual(repeated.status_code,200,repeated.text)
        self.assertTrue(repeated.json['already_released'])
        self.assertEqual(repeated.json['coupons']['quantity'],3)
        self.assertEqual(self.db_person(person['key'])['released'],0)

    def test_website_record_updates_keep_the_local_coupon_receipt(self):
        person=self.create_person(paid=1,physical_printed=1)
        self.assertEqual(self.give(person).status_code,200)
        before=self.db_person(person['key'])
        with core.app.app_context():
            record=core.local_document(before)
            record['name']='Name updated by website'
            core.write_local(record,self.event_id)
            core.get_db().commit()
        after=self.db_person(person['key'])
        self.assertEqual(after['key'],before['key'])
        self.assertEqual(after['created_at'],before['created_at'])
        self.assertTrue(self.give(person).json['already_released'])
        self.assertEqual(self.db_person(person['key'])['released'],0)

    def test_upgrade_adds_coupon_storage_without_changing_existing_registrations(self):
        person=self.create_person(paid=1,physical_printed=1)
        before=self.db_person(person['key'])
        with core.app.app_context():
            core.get_db().execute('DROP TABLE offline_raffle_releases')
            core.get_db().commit()
            core.initialize_storage()
        self.assertEqual(self.db_person(person['key']),before)
        self.assertEqual(self.give(person).status_code,200)


class FinanceTests(RegistrationFixture):
    password='SyntheticFinancePass!'
    base='/event-registration/admin/finance'

    def setUp(self):
        super().setUp()
        self.headers=self.csrf(admin=True)
        settings=core.load_settings()
        settings.update(website_admin_password_hash=core.generate_password_hash(self.password),
                        website_admin_password_origin=settings['website_url'])
        core.save_settings(settings)

    def summary(self):
        response=self.client.get(self.base)
        self.assertEqual(response.status_code,200,response.data)
        return response.json

    def unlock(self,client=None):
        client=client or self.client
        headers=self.csrf(client,admin=True)
        response=client.post(self.base+'/unlock',headers=headers,data=dict(event_key=EVENT,password=self.password))
        self.assertEqual(response.status_code,200,response.data)
        return client,headers

    def fee(self,amount='250.50',revision=0):
        return self.client.post(self.base+'/fee',headers=self.headers,data=dict(event_key=EVENT,amount=amount,revision=revision))

    def contributions(self,changes):
        return self.client.post(self.base+'/contributions',headers=self.headers,data=dict(event_key=EVENT,changes=json.dumps(changes)))

    def entry(self,key=None,**values):
        payload=dict(event_key=EVENT,kind='expense',entry_date='2026-12-22',label='Venue rental',
                     person='Synthetic Recipient',amount='100.25',revision=0)
        payload.update(values)
        return self.client.post(self.base+'/entries/'+(key or uuid.uuid4().hex),headers=self.headers,data=payload)

    def new_church(self,**values):
        payload=dict(event_key=EVENT,area='Visiting',church='Synthetic Visiting Church',amount='150.75')
        payload.update(values)
        return self.client.post(self.base+'/churches',headers=self.headers,data=payload)

    def test_new_church_finance_only_duplicate_protection_and_directory_refresh(self):
        with patch.object(core,'website_request',side_effect=AssertionError('Finance stays offline')):
            response=self.new_church();self.assertEqual(response.status_code,201,response.text)
            church=next(row for row in self.summary()['churches'] if row['key']==response.json['key'])
            self.assertEqual((church['amount_cents'],church['revision']),(15075,1))
            self.assertEqual(self.new_church(church='  SYNTHETIC   Visiting Church ',area='visiting').status_code,409)
            self.assertEqual(self.summary()['contributions_received_cents'],15075)
            self.assertEqual(self.new_church(church='Test Church',area='1').status_code,409)
            self.assertEqual(self.new_church(church='  ').status_code,400)
            self.assertEqual(self.new_church(church='Area Overseer').status_code,400)
            with core.app.app_context():
                db=core.get_db()
                self.assertEqual(db.execute('SELECT COUNT(*) FROM sheet_accounts_cache').fetchone()[0],1)
                db.execute("INSERT INTO sheet_accounts_cache VALUES (2,'Test Pastor','Visiting','Synthetic Visiting Church','','Pastor')")
                db.commit()
            self.assertEqual(len(self.summary()['churches']),2)
            self.assertEqual(self.contributions([dict(key=church['key'],amount='160.50',revision=1)]).status_code,200)
            self.assertEqual(self.summary()['contributions_received_cents'],16050)

    def test_ledger_totals_edits_voids_and_unknown_fee(self):
        self.create_person(paid=1)
        key=uuid.uuid4().hex
        with patch.object(core,'website_request',side_effect=AssertionError('No online finance exchange')):
            self.assertEqual(self.new_church().status_code,201)
            self.assertEqual(self.entry(key).status_code,200)
            self.assertEqual(self.entry(kind='other',label='Offering',person='Anonymous',amount='200.50').status_code,200)
            data=self.summary()
            self.assertEqual((data['expenses_cents'],data['other_received_cents']),(10025,20050))
            self.assertIsNone(data['total_received_cents']);self.assertIsNone(data['balance_cents'])
            self.unlock();self.assertEqual(self.fee('250.25').status_code,200)
            data=self.summary()
            self.assertEqual((data['total_received_cents'],data['balance_cents']),(60150,50125))
            self.assertEqual(self.entry(key,revision=1,amount='700').status_code,200)
            self.assertEqual(self.summary()['balance_cents'],-9850)
            self.assertEqual(self.entry(key,revision=2,action='void').status_code,200)
            data=self.summary();self.assertEqual(data['expenses_cents'],0);self.assertEqual(data['balance_cents'],60150)
            self.assertEqual(len(data['entries']),1)
            self.assertEqual(self.entry(key,revision=3).status_code,409)
            with core.app.app_context():
                saved=core.get_db().execute('SELECT * FROM offline_finance_entries WHERE key=?',(key,)).fetchone()
                self.assertTrue(saved['voided_at']);self.assertEqual(saved['revision'],3)
                self.assertEqual(core.get_db().execute("SELECT COUNT(*) FROM offline_activity WHERE action='finance_entry_void'").fetchone()[0],1)

    def test_ledger_retries_conflicts_validation_and_event_isolation(self):
        key=uuid.uuid4().hex
        self.assertEqual(self.entry(key).status_code,200)
        self.assertEqual(self.entry(key).status_code,409)
        self.assertEqual(self.entry(key,revision=1,label='Corrected expense').status_code,200)
        self.assertEqual(self.entry(key,revision=1,amount='999').status_code,409)
        self.assertEqual(self.entry(key,revision=2,kind='other').status_code,400)
        for changes in [dict(amount=value) for value in ['0','-1','1.001','NaN','1e3','9999999999','']]+[
                dict(label=' '),dict(person=''),dict(person='x'*201),dict(label='x'*201),
                dict(entry_date='2026-02-30'),dict(kind='invalid'),dict(action='delete'),dict(revision='invalid')]:
            self.assertIn(self.entry(**changes).status_code,[400,409],changes)
        self.assertEqual(self.entry(key,revision=2,event_key='f'*32).status_code,409)
        self.assertEqual(self.new_church(event_key='f'*32).status_code,409)
        self.assertEqual(len(self.summary()['entries']),1)
        self.assertEqual(self.summary()['expenses_cents'],10025)
        with core.app.app_context():
            core.get_db().execute("UPDATE offline_finance_entries SET event_key=? WHERE key=?",('f'*32,key));core.get_db().commit()
        self.assertEqual(self.entry(key,revision=2).status_code,409)
        self.assertEqual(self.summary()['entries'],[])

    def test_new_finance_writes_require_admin_csrf_origin_and_keep_registration_unchanged(self):
        person=self.create_person(paid=1);before=self.db_person(person['key'])
        for path,values in [('/churches',dict(area='1',church='New Church',amount='5')),
                            ('/entries/'+uuid.uuid4().hex,dict(kind='expense',amount='5',label='Test',person='Test',entry_date='2026-12-22',revision=0))]:
            payload=dict(event_key=EVENT,**values)
            self.assertEqual(core.app.test_client().post(self.base+path,data=payload).status_code,403)
            self.assertEqual(self.client.post(self.base+path,data=payload).status_code,400)
            self.assertEqual(self.client.post(self.base+path,data=payload,headers={**self.headers,'Origin':'https://evil.test'}).status_code,403)
            self.assertEqual(self.client.post(self.base+path,data=payload,headers=self.headers,environ_overrides={'REMOTE_ADDR':'192.168.137.20'}).status_code,200 if path.startswith('/entries') else 201)
        self.assertEqual(self.db_person(person['key']),before)

    def test_concurrent_ledger_saves_and_new_church_additions_never_duplicate(self):
        clients=[core.app.test_client() for _ in range(2)]
        pairs=[(client,self.csrf(client,admin=True)) for client in clients];key=uuid.uuid4().hex
        def entry_save(pair):
            client,headers=pair
            return client.post(self.base+'/entries/'+key,headers=headers,data=dict(event_key=EVENT,kind='other',
                entry_date='2026-12-22',label='Donation',person='Synthetic Donor',amount='20.25',revision=0)).status_code
        def church_save(pair):
            client,headers=pair
            return client.post(self.base+'/churches',headers=headers,data=dict(event_key=EVENT,area='2',church='New Church',amount='10')).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(entry_save,pairs)),[200,409])
            self.assertEqual(sorted(pool.map(church_save,pairs)),[201,409])
        self.assertEqual(self.summary()['other_received_cents'],2025)
        self.assertEqual(self.summary()['contributions_received_cents'],1000)

    def test_detailed_pdf_summary_first_page_and_ledger_backup(self):
        self.create_person(name='Synthetic Paid Delegate',paid=1)
        self.create_person(name='Synthetic Unpaid Delegate')
        self.create_person(name='Excluded Deleted Delegate',paid=1,deleted_at=core.utc_now_iso())
        with core.app.app_context():
            db=core.get_db()
            db.execute("INSERT INTO sheet_accounts_cache VALUES (2,'Synthetic Pastor','2','Noncontributing Directory Church','','Pastor')")
            db.commit()
        self.assertEqual(self.new_church(church='Noncontributing Added Church',amount='0').status_code,201)
        self.unlock();self.assertEqual(self.fee('250.25').status_code,200)
        self.new_church();self.entry(label='Room hire',person='Synthetic Payee',amount='100.25')
        self.entry(kind='other',label='Special offering',person='Synthetic Donor',amount='200.50')
        key=uuid.uuid4().hex;self.entry(key,label='Voided entry');self.entry(key,revision=1,action='void')
        with patch('reportlab.rl_config.pageCompression',0):report=self.client.get(self.base+'/report.pdf')
        self.assertEqual(report.status_code,200)
        for value in [b'Synthetic Paid Delegate',b'Synthetic Unpaid Delegate',b'Synthetic Visiting Church',
                      b'Room hire',b'Synthetic Payee',b'Special offering',b'Synthetic Donor',b'PHP 601.50',b'PHP 501.25']:
            self.assertIn(value,report.data)
        self.assertNotIn(b'Excluded Deleted Delegate',report.data);self.assertNotIn(b'Voided entry',report.data)
        self.assertNotIn(b'Noncontributing Directory Church',report.data)
        self.assertNotIn(b'Noncontributing Added Church',report.data)
        self.assertTrue({'Noncontributing Directory Church','Noncontributing Added Church'}.issubset(
            {row['church'] for row in self.summary()['churches']}))
        pages=re.findall(rb'\nstream\r?\n(.*?)endstream',report.data,re.S)
        first=next(page for page in pages if b'Financial summary' in page)
        self.assertIn(b'TOTAL MONEY RECEIVED',first);self.assertIn(b'MONEY REMAINING',first)
        self.assertIn(b'PHP 501.25',first);self.assertNotIn(b'Registered delegates',first)
        with core.app.app_context():backup=core.create_backup()
        with zipfile.ZipFile(backup) as archive:
            snapshot=self.root/'ledger-backup.db';snapshot.write_bytes(archive.read('registration.db'))
        with closing(sqlite3.connect(snapshot)) as saved:
            self.assertEqual(saved.execute('SELECT COUNT(*) FROM offline_finance_entries').fetchone()[0],3)
            self.assertTrue(saved.execute('SELECT voided_at FROM offline_finance_entries WHERE key=?',(key,)).fetchone()[0])

    def test_pdf_large_schedules_long_escaped_text_and_empty_records(self):
        with patch('reportlab.rl_config.pageCompression',0):empty=self.client.get(self.base+'/report.pdf')
        self.assertIn(b'INCOMPLETE TOTALS',empty.data)
        self.assertIn(b'No transactions recorded',empty.data)
        self.assertIn(b'No church contributions recorded',empty.data)
        self.unlock();self.fee('10')
        for index in range(85):self.create_person(name='Synthetic Delegate '+str(index),paid=index%2,church='Church '+str(index))
        for index in range(30):
            self.entry(kind='other' if index%2 else 'expense',label=('Venue & supplies <special> '+str(index)+' ')*5,
                person='Long Recipient Name '*8)
        with patch('reportlab.rl_config.pageCompression',0):report=self.client.get(self.base+'/report.pdf')
        self.assertEqual(report.status_code,200)
        self.assertGreater(len(re.findall(rb'/Type /Page\b',report.data)),8)
        self.assertIn(b'Venue & supplies <special>',report.data)

    def test_all_paid_count_even_before_print_release_and_exclude_deleted_or_drafts(self):
        paid=self.create_person(paid=1,area='1')
        self.create_person(paid=1,physical_printed=1,released=1,area='2')
        self.create_person(area='1')
        self.create_person(paid=1,complete=0,area='3')
        self.create_person(paid=1,deleted_at=core.utc_now_iso(),area='4')
        before=self.db_person(paid['key'])
        with patch('app.website_request',side_effect=AssertionError('No automatic online request')):
            self.unlock();self.assertEqual(self.fee().status_code,200)
            data=self.summary()
        self.assertEqual((data['registered'],data['paid'],data['registration_received_cents']),(3,2,50100))
        self.assertEqual([(row['area'],row['paid'],row['received_cents']) for row in data['areas']],[('1',1,25050),('2',1,25050)])
        self.assertEqual(self.db_person(paid['key']),before)
        self.assertNotIn(self.password,json.dumps(data))
        self.assertNotIn('website_admin_password_hash',json.dumps(data))

    def test_money_requires_password_csrf_admin_and_relocks(self):
        self.assertEqual(core.app.test_client().get(self.base).status_code,403)
        self.assertEqual(self.client.get(self.base,environ_overrides={'REMOTE_ADDR':'192.168.1.10'}).status_code,200)
        self.assertEqual(self.fee().status_code,403)
        wrong=self.client.post(self.base+'/unlock',headers=self.headers,data=dict(event_key=EVENT,password='Wrong synthetic password'))
        self.assertEqual(wrong.status_code,403)
        self.assertEqual(self.client.post(self.base+'/unlock',data=dict(event_key=EVENT,password=self.password)).status_code,400)
        self.unlock();self.assertEqual(self.fee().status_code,200)
        self.assertEqual(self.client.post(self.base+'/lock',headers=self.headers,data=dict(event_key=EVENT)).status_code,200)
        self.assertEqual(self.fee('300',1).status_code,403)
        self.unlock()
        with self.client.session_transaction() as state:state['finance_until']=0
        self.assertEqual(self.fee('300',1).status_code,403)
        self.assertEqual(self.fee('300',1).json['code'],'FINANCE_LOCKED')

    def test_remote_finance_can_unlock_save_and_export_without_website_exchange(self):
        remote=core.app.test_client();headers=self.csrf(remote,admin=True)
        address={'REMOTE_ADDR':'192.168.137.20'}
        self.create_person(paid=1)
        def post(path,**values):
            return remote.post(self.base+'/'+path,headers=headers,data=dict(event_key=EVENT,**values),environ_overrides=address)
        with patch.object(core,'website_request',side_effect=AssertionError('Mobile Finance must stay local')):
            self.assertEqual(post('fee',amount='100',revision=0).status_code,403)
            self.assertEqual(post('unlock',password=self.password).status_code,200)
            self.assertEqual(post('fee',amount='250.50',revision=0).status_code,200)
            summary=remote.get(self.base,environ_overrides=address).json
            self.assertEqual(summary['registration_received_cents'],25050)
            church=summary['churches'][0]
            self.assertEqual(post('contributions',changes=json.dumps([dict(key=church['key'],amount='50',revision=0)])).status_code,200)
            with remote.get(self.base+'/report.pdf',environ_overrides=address) as pdf:
                self.assertEqual(pdf.status_code,200)
                self.assertTrue(pdf.data.startswith(b'%PDF'))
            self.assertEqual(post('lock').status_code,200)
            self.assertEqual(post('fee',amount='300',revision=1).status_code,403)
        page=remote.get('/event-registration?tab=admin',environ_overrides=address)
        self.assertIn('id="eventFinanceTab"',page.text)
        self.assertIn('id="eventFinancePanel"',page.text)
        self.assertNotIn('id="eventFinanceVerifyWebsite"',page.text)

    def test_remote_finance_cannot_verify_online_or_transfer_website_records(self):
        remote={'REMOTE_ADDR':'192.168.137.20'}
        with patch.object(core,'website_request') as website:
            response=self.client.post(self.base+'/unlock',headers=self.headers,
                data=dict(event_key=EVENT,password=self.password,verify_website='yes'),environ_overrides=remote)
            self.assertEqual(response.status_code,403)
            self.assertEqual(self.client.post('/offline/sync/download/prepare',headers=self.headers,environ_overrides=remote).status_code,403)
            website.assert_not_called()

    def test_church_contributions_editable_for_admin_without_finance_unlock_or_website_password(self):
        settings=core.load_settings();settings.pop('website_admin_password_hash',None);settings.pop('website_admin_password_origin',None);core.save_settings(settings)
        with patch.object(core,'website_request',side_effect=AssertionError('Contribution editing must stay offline')):
            for revision,(address,amount) in enumerate((('127.0.0.1','100.25'),('192.168.137.20','200.50'),('192.168.137.21','300.75'))):
                client=core.app.test_client();headers=self.csrf(client,admin=True)
                summary=client.get(self.base,environ_overrides={'REMOTE_ADDR':address}).json
                self.assertFalse(summary['unlocked'])
                church=summary['churches'][0]
                response=client.post(self.base+'/contributions',headers=headers,
                    data=dict(event_key=EVENT,changes=json.dumps([dict(key=church['key'],amount=amount,revision=revision)])),
                    environ_overrides={'REMOTE_ADDR':address})
                self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(self.summary()['contributions_received_cents'],30075)
            self.assertEqual(self.fee().status_code,403)

    def test_direct_church_edits_still_require_admin_csrf_origin_and_current_event(self):
        church=self.summary()['churches'][0]
        payload=dict(event_key=EVENT,changes=json.dumps([dict(key=church['key'],amount='50',revision=0)]))
        self.assertEqual(core.app.test_client().post(self.base+'/contributions',data=payload).status_code,403)
        self.assertEqual(self.client.post(self.base+'/contributions',data=payload).status_code,400)
        self.assertEqual(self.client.post(self.base+'/contributions',data=payload,headers={**self.headers,'Origin':'https://evil.test'}).status_code,403)
        self.assertEqual(self.client.post(self.base+'/contributions',data={**payload,'event_key':'f'*32},headers=self.headers).status_code,409)
        self.assertEqual(self.summary()['contributions_received_cents'],0)

    def test_first_password_verification_is_explicit_and_cached_only_as_hash(self):
        settings=core.load_settings();settings.pop('website_admin_password_hash');core.save_settings(settings)
        with patch('app.website_request') as network:
            response=self.client.post(self.base+'/unlock',headers=self.headers,data=dict(event_key=EVENT,password=self.password))
            self.assertEqual(response.status_code,403);network.assert_not_called()
            network.return_value=Mock(ok=True,json=Mock(return_value=dict(ok=True,access_token='b'*64)))
            response=self.client.post(self.base+'/unlock',headers=self.headers,data=dict(event_key=EVENT,password=self.password,verify_website='yes'))
            self.assertEqual(response.status_code,200,response.data)
            self.assertEqual(network.call_count,1)
            self.assertEqual(network.call_args.args,('POST','/enroll'))
        settings=core.load_settings()
        self.assertNotEqual(settings['website_admin_password_hash'],self.password)
        self.assertTrue(core.check_password_hash(settings['website_admin_password_hash'],self.password))
        self.assertNotIn(self.password,(self.root/'settings.json').read_text())
        self.assertEqual(self.fee().status_code,200)

    def test_amount_validation_revisions_and_event_scope(self):
        self.unlock()
        for amount in ['-1','1.001','NaN','Infinity','1e3','9999999999','']:
            self.assertEqual(self.fee(amount).status_code,400,amount)
        self.assertEqual(self.fee('0').status_code,200)
        self.assertEqual(self.fee('200',0).status_code,409)
        self.assertEqual(self.fee('200',1).status_code,200)
        response=self.client.post(self.base+'/fee',headers=self.headers,data=dict(event_key='f'*32,amount='400',revision=2))
        self.assertEqual(response.status_code,409)
        self.assertEqual(self.summary()['fee_cents'],20000)

    def test_contributions_include_all_directory_churches_deduplicate_and_total_exactly(self):
        self.create_person(church='New church',area='2')
        with core.app.app_context():
            core.get_db().execute("INSERT INTO sheet_accounts_cache VALUES (2,'Other pastor','1','Test Church','Other address','Pastor')")
            core.get_db().commit()
        self.unlock();data=self.summary()
        self.assertEqual(len(data['churches']),2)
        changes=[dict(key=row['key'],amount=amount,revision=0) for row,amount in zip(data['churches'],['125.25','20.50'])]
        self.assertEqual(self.contributions(changes).status_code,200)
        self.assertEqual(self.summary()['contributions_received_cents'],14575)
        self.create_person(paid=1);self.assertEqual(self.fee('100').status_code,200)
        self.assertEqual(self.summary()['total_received_cents'],24575)
        with core.app.app_context():
            core.get_db().execute('DELETE FROM sheet_accounts_cache')
            core.get_db().commit()
        self.assertEqual(self.summary()['contributions_received_cents'],14575)
        self.assertEqual(len(self.summary()['churches']),2)

    def test_contribution_batch_conflict_or_invalid_amount_changes_nothing(self):
        self.create_person(church='Another church',area='2');self.unlock()
        one,two=self.summary()['churches']
        self.assertEqual(self.contributions([dict(key=one['key'],amount='50',revision=0)]).status_code,200)
        changes=[dict(key=two['key'],amount='200',revision=0),dict(key=one['key'],amount='70',revision=0)]
        self.assertEqual(self.contributions(changes).status_code,409)
        self.assertEqual(self.summary()['contributions_received_cents'],5000)
        changes[1].update(revision=1,amount='-1')
        self.assertEqual(self.contributions(changes).status_code,400)
        self.assertEqual(self.summary()['contributions_received_cents'],5000)
        self.assertEqual(self.contributions([dict(key='f'*64,amount='100',revision=0)]).status_code,400)

    def test_concurrent_fee_edits_never_overwrite_each_other(self):
        clients=[self.unlock(core.app.test_client()) for _ in range(2)]
        def save(pair):
            client,headers=pair
            return client.post(self.base+'/fee',headers=headers,data=dict(event_key=EVENT,amount='125',revision=0)).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:statuses=list(pool.map(save,clients))
        self.assertEqual(sorted(statuses),[200,409])
        self.assertEqual(self.summary()['fee_revision'],1)

    def test_pdf_uses_saved_finances_and_backup_preserves_them(self):
        self.create_person(paid=1);self.unlock();self.assertEqual(self.fee('250.25').status_code,200)
        church=self.summary()['churches'][0]
        self.assertEqual(self.contributions([dict(key=church['key'],amount='100.50',revision=0)]).status_code,200)
        with patch('reportlab.rl_config.pageCompression',0):report=self.client.get(self.base+'/report.pdf')
        self.assertEqual(report.status_code,200,report.data[:100])
        self.assertEqual(report.mimetype,'application/pdf')
        self.assertTrue(report.data.startswith(b'%PDF-'))
        self.assertIn(b'PHP 350.75',report.data)
        self.assertIn(b'Test Church',report.data)
        self.assertIn('attachment',report.headers['Content-Disposition'])
        self.assertEqual(core.app.test_client().get(self.base+'/report.pdf').status_code,403)
        with core.app.app_context():backup=core.create_backup()
        with zipfile.ZipFile(backup) as archive:
            snapshot=self.root/'finance-backup.db';snapshot.write_bytes(archive.read('registration.db'))
        with closing(sqlite3.connect(snapshot)) as saved:
            self.assertEqual(saved.execute('SELECT fee_cents FROM offline_event_finance').fetchone()[0],25025)
            self.assertEqual(saved.execute('SELECT amount_cents FROM offline_church_contributions').fetchone()[0],10050)


class PrintJobsTests(RegistrationFixture):
    def setUp(self):
        super().setUp()
        self.headers=self.csrf(admin=True)
        self.submissions=[]
        def print_job(payload,directory):
            self.submissions.append(payload)
            self.assertEqual((payload['width_mm'],payload['height_mm']),(93,141))
            self.assertEqual((payload['paper_width_mm'],payload['paper_height_mm']),(100,148))
            self.assertEqual((payload['offset_x_mm'],payload['offset_y_mm']),(-.5,-.5))
            for path in payload['images']:
                self.assertTrue(Path(path).is_relative_to(self.root))
                with Image.open(path) as picture:
                    self.assertEqual(picture.format,'PNG')
                    self.assertGreater(picture.width,0)
            return dict(ok=True,printer=payload['printer'])
        self.config=patch.dict(core.app.config,NATIVE_PRINT_HANDLER=print_job,
            PRINTER_LIST_HANDLER=lambda:dict(ok=True,printers=[dict(Name='Printer A',Default=True),dict(Name='Printer B')]))
        self.config.start();self.addCleanup(self.config.stop)

    def start_job(self,people,printer='Printer A',key=None,parent=''):
        key=key or uuid.uuid4().hex
        response=self.client.post('/event-registration/admin/print/prepare',headers=self.headers,
            data=dict(event_id=self.event_id,keys=[person['key'] for person in people],native='yes',printer=printer,job_key=key,parent_key=parent))
        self.assertEqual(response.status_code,200,response.data)
        deadline=time.monotonic()+10
        while key in core._active_print_jobs and time.monotonic()<deadline:time.sleep(.02)
        self.assertNotIn(key,core._active_print_jobs)
        return key

    def jobs(self):
        response=self.client.get('/event-registration/admin/print/jobs?event_id='+str(self.event_id),headers=self.headers)
        self.assertEqual(response.status_code,200,response.data)
        return response.json['jobs']

    def test_multiple_printers_keep_separate_batches_and_physical_confirmation(self):
        first=self.create_person(name='First ID');second=self.create_person(name='Second ID')
        job_a=self.start_job([first,second]);job_b=self.start_job([second],printer='Printer B')
        self.assertEqual({job['printer'] for job in self.jobs()},{'Printer A','Printer B'})
        self.assertTrue(all(job['state']=='awaiting_confirmation' for job in self.jobs()))
        self.assertFalse(self.db_person(first['key'])['physical_printed'])
        # Payment may change while the batch is printing; unchanged ID details can still be confirmed.
        self.client.post('/event-registration/admin/status/'+first['key'],headers=self.headers,data=dict(field='paid',value=1,revision=1))
        response=self.client.post('/event-registration/admin/print/jobs/'+job_a+'/confirm',headers=self.headers,
            data=dict(keys=[first['key']],physical_confirmed='yes'))
        self.assertEqual(response.status_code,200,response.data)
        self.assertTrue(self.db_person(first['key'])['physical_printed'])
        self.assertFalse(self.db_person(first['key'])['released'])
        self.assertFalse(self.db_person(second['key'])['physical_printed'])
        self.assertFalse(next(job for job in self.jobs() if job['key']==job_b)['items'][0]['confirmed'])
        self.assertEqual(self.db_person(first['key'])['created_at'],first['created_at'])
        # A deliberate retry is a new job with its own checklist.
        retry=self.start_job([second],printer='Printer B',parent=job_a)
        self.assertEqual(next(job for job in self.jobs() if job['key']==retry)['parent_key'],job_a)
        self.assertEqual(len(self.submissions),3)

    def test_cancel_failure_and_interrupted_jobs_never_confirm_or_resubmit(self):
        person=self.create_person()
        with patch.dict(core.app.config,NATIVE_PRINT_HANDLER=lambda *args:dict(ok=True,cancelled=True,printer='Changed printer')):
            cancelled=self.start_job([person])
        self.assertEqual(self.jobs()[0]['state'],'cancelled')
        self.assertEqual(self.jobs()[0]['printer'],'Changed printer')
        with patch.dict(core.app.config,NATIVE_PRINT_HANDLER=lambda *args:dict(ok=False,error='Simulated driver failure')):
            failed=self.start_job([person])
        self.assertFalse(self.db_person(person['key'])['physical_printed'])
        with core.app.app_context():
            core.get_db().execute("UPDATE offline_print_jobs SET state='preparing' WHERE key=?",(failed,));core.get_db().commit()
        history=self.jobs();self.assertEqual(next(job for job in history if job['key']==failed)['state'],'interrupted')
        self.assertEqual(self.submissions,[])
        self.assertEqual(self.client.post('/event-registration/admin/print/jobs/'+cancelled+'/confirm',headers=self.headers,
            data=dict(keys=[person['key']],physical_confirmed='yes')).status_code,409)
        # Interrupted/partially submitted jobs can still be confirmed after inspecting the paper.
        self.assertEqual(self.client.post('/event-registration/admin/print/jobs/'+failed+'/confirm',headers=self.headers,
            data=dict(keys=[person['key']],physical_confirmed='yes')).status_code,200)

    def test_duplicate_request_is_idempotent_and_reprinted_ids_need_new_confirmation(self):
        person=self.create_person(physical_printed=1,printed=1)
        key=self.start_job([person]);self.start_job([person],key=key)
        self.assertEqual(len(self.submissions),1)
        self.assertFalse(self.jobs()[0]['items'][0]['confirmed'])
        response=self.client.post('/event-registration/admin/print/jobs/'+key+'/confirm',headers=self.headers,
            data=dict(keys=[person['key']],physical_confirmed='yes'))
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(self.jobs()[0]['state'],'completed')

    def test_printed_details_changes_are_reviewed_and_controls_are_laptop_only(self):
        person=self.create_person();key=self.start_job([person])
        with core.app.app_context():
            core.get_db().execute('UPDATE event_attendees SET name=? WHERE key=?',('Changed Name',person['key']));core.get_db().commit()
        response=self.client.post('/event-registration/admin/print/jobs/'+key+'/confirm',headers=self.headers,
            data=dict(keys=[person['key']],physical_confirmed='yes'))
        self.assertEqual(len(response.json['errors']),1)
        self.assertFalse(self.db_person(person['key'])['physical_printed'])
        for path in ['/event-registration/admin/printers','/event-registration/admin/print/jobs?event_id='+str(self.event_id)]:
            self.assertEqual(self.client.get(path,headers=self.headers,environ_base={'REMOTE_ADDR':'192.168.137.2'}).status_code,403)
            self.assertEqual(core.app.test_client().get(path,headers=self.headers).status_code,403)
        self.assertEqual(self.client.post('/event-registration/admin/print/jobs/'+key+'/confirm',headers=self.headers,
            data=dict(keys=[person['key']])).status_code,400)

    def test_cancel_removes_entire_batch_and_keeps_records_confirmations_and_other_jobs(self):
        first=self.create_person(name='Confirmed ID',paid=1)
        second=self.create_person(name='Unprinted ID')
        key=self.start_job([first,second])
        other=self.start_job([second],printer='Printer B')
        self.client.post('/event-registration/admin/print/jobs/'+key+'/confirm',headers=self.headers,
            data=dict(keys=[first['key']],physical_confirmed='yes'))
        saved=[self.db_person(person['key']) for person in (first,second)]
        url='/event-registration/admin/print/jobs/'+key+'/cancel'
        response=self.client.post(url,headers=self.headers,data=dict(confirm='yes'))
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual([job['key'] for job in self.jobs()],[other])
        with core.app.app_context():
            self.assertIsNone(core.get_db().execute('SELECT * FROM offline_print_jobs WHERE key=?',(key,)).fetchone())
        self.assertEqual([self.db_person(person['key']) for person in (first,second)],saved)
        self.assertEqual(self.client.post(url,headers=self.headers,data=dict(confirm='yes')).status_code,200)
        self.assertEqual(len(self.submissions),2)

    def test_cancel_requires_laptop_admin_csrf_and_waits_for_open_printer_dialog(self):
        person=self.create_person();key=self.start_job([person])
        url='/event-registration/admin/print/jobs/'+key+'/cancel'
        self.assertEqual(self.client.post(url,headers=self.headers).status_code,400)
        self.assertEqual(self.client.post(url,data=dict(confirm='yes')).status_code,400)
        self.assertEqual(core.app.test_client().post(url,headers=self.headers,data=dict(confirm='yes')).status_code,403)
        self.assertEqual(self.client.post(url,headers=self.headers,data=dict(confirm='yes'),environ_base={'REMOTE_ADDR':'192.168.137.2'}).status_code,403)
        core._active_print_jobs.add(key)
        try:
            self.assertEqual(self.client.post(url,headers=self.headers,data=dict(confirm='yes')).status_code,409)
            self.assertEqual(len(self.jobs()),1)
        finally:core._active_print_jobs.discard(key)
        self.assertEqual(self.client.post(url,headers=self.headers,data=dict(confirm='yes')).status_code,200)
        self.assertEqual(self.jobs(),[])






class WebsiteExchangeTests(RegistrationFixture):
    def setUp(self):
        super().setUp()
        self.cloud=Flask('website-test')
        self.cloud.config.update(TESTING=True)
        self.cloud_root=self.root/'cloud'
        self.cloud_root.mkdir()
        (self.cloud_root/'assets').mkdir()
        with core.app.app_context(),closing(sqlite3.connect(self.cloud_root/'website.db')) as target:
            core.get_db().backup(target)
        for filename in [self.photo,self.background]:
            (self.cloud_root/'assets'/filename).write_bytes((self.root/'event_assets'/filename).read_bytes())
        def cloud_db():
            if '_cloud' not in g:
                g._cloud=sqlite3.connect(self.cloud_root/'website.db',timeout=10)
                g._cloud.row_factory=sqlite3.Row
            return g._cloud
        self.cloud_db=cloud_db
        @self.cloud.teardown_appcontext
        def close_cloud(error):
            db=g.pop('_cloud',None)
            if db:db.close()
        def asset_path(filename):
            if not exchange.ASSET.fullmatch(filename):raise ValueError('Invalid asset')
            return self.cloud_root/'assets'/filename
        def asset_write(body):
            name=hashlib.sha256(body).hexdigest()+'.png'
            asset_path(name).write_bytes(body)
            return name
        def queue_deletion(person):
            db=cloud_db()
            db.execute('INSERT INTO event_deletion_queue VALUES (?,?,?,?)',(person['key'],person['event_id'],json.dumps(person),''))
            db.execute('DELETE FROM event_attendees WHERE key=?',(person['key'],))
        exchange.register_registration_sync(self.cloud,get_db=cloud_db,ensure_events=lambda:None,
            asset_path=asset_path,asset_write=asset_write,check_password=lambda value:value=='website-password',
            rate_limit=lambda *args:None,directory=lambda:([dict(key='church',area='1',church_id='Test Church',address='Test Address',pastor='Pastor Test')],['1']),
            queue_deletion=queue_deletion,record_lock=lambda key:nullcontext())
        self.website=self.cloud.test_client()
        laptop=core.load_settings()['laptop_id']
        enrolled=self.website.post(exchange.PREFIX+'/enroll',json=dict(laptop_id=laptop,label='Test laptop',admin_password='website-password'))
        self.assertEqual(enrolled.status_code,200,enrolled.data)
        self.auth={'X-IOWO-Laptop-ID':laptop,'Authorization':'Bearer '+enrolled.json['access_token']}
        settings=core.load_settings()
        settings.update(website_url='https://website.test',website_token=enrolled.json['access_token'])
        core.save_settings(settings)
        self.calls=[]
        def transport(method,url,**kwargs):
            self.calls.append((method,url))
            path=url.removeprefix('https://website.test')
            headers=kwargs.get('headers',{})
            response=self.website.open(path,method=method,headers=headers,json=kwargs.get('json'),data=kwargs.get('data'))
            result=requests.Response()
            result.status_code=response.status_code
            result._content=response.data
            result.headers.update(response.headers)
            return result
        self.transport=transport

    def website_document(self,key):
        with self.cloud.app_context():
            row=self.cloud_db().execute('SELECT * FROM event_attendees WHERE key=?',(key,)).fetchone()
            return exchange.serialize(self.cloud_db(),row) if row else None

    def upload_body(self,record,base=None,operation=None):
        return dict(record=record,base=base,operation_id=operation or uuid.uuid4().hex)

    def test_api_authentication_upload_receipts_and_repeated_requests(self):
        person=self.create_person(paid=1)
        path=exchange.PREFIX+'/events/'+EVENT+'/records'
        body=self.upload_body(person)
        self.assertEqual(self.website.post(path,json=body).status_code,401)
        first=self.website.post(path,headers=self.auth,json=body)
        self.assertEqual(first.status_code,200,first.data)
        second=self.website.post(path,headers=self.auth,json=body)
        self.assertEqual(second.json,first.json)
        self.assertEqual(first.json['record']['key'],person['key'])
        self.assertEqual(first.json['record']['created_at'],person['created_at'])
        changed=dict(body,record=dict(person,name='Changed without new operation'))
        self.assertEqual(self.website.post(path,headers=self.auth,json=changed).status_code,409)
        with self.cloud.app_context():self.assertEqual(self.cloud_db().execute('SELECT COUNT(*) FROM event_attendees').fetchone()[0],1)

    def test_manual_upload_preview_acknowledgement_and_download_are_idempotent(self):
        person=self.create_person(paid=1)
        headers=self.csrf(admin=True)
        with patch('app.requests.request',side_effect=self.transport):
            preview=self.client.post('/offline/sync/upload/prepare',headers=headers,data=dict(event_id=self.event_id))
            self.assertEqual(preview.status_code,200,preview.data)
            self.assertEqual(self.calls,[])
            run=self.client.post('/offline/sync/upload/run',headers=headers,data=dict(batch=preview.json['batch'],confirm='yes'))
            self.assertEqual(run.status_code,200,run.data)
            self.assertEqual(run.json['acknowledged'],1,run.json)
            self.assertEqual(self.website_document(person['key'])['created_at'],person['created_at'])
            with core.app.app_context():self.assertEqual(core.pending_records(self.event_id),[])
            prepared=self.client.post('/offline/sync/download/prepare',headers=headers,data=dict(event_key=EVENT))
            self.assertEqual(prepared.status_code,200,prepared.data)
            applied=self.client.post('/offline/sync/download/apply',headers=headers,data=dict(batch=prepared.json['batch'],confirm='yes'))
            self.assertEqual(applied.status_code,200,applied.data)
            self.assertEqual(applied.json['unchanged'],1)
        self.assertEqual(self.db_person(person['key'])['key'],person['key'])

    def test_transfer_progress_reports_real_counts_names_and_local_polling_only(self):
        first=self.create_person(name='Progress Alice');second=self.create_person(name='Progress Bob')
        headers=self.csrf(admin=True);token=uuid.uuid4().hex
        observer=core.app.test_client();observer_headers=self.csrf(observer,admin=True)
        observations=[]
        def transport(method,url,**kwargs):
            if url.endswith('/records'):
                progress=observer.get('/offline/sync/progress/'+token,headers=observer_headers)
                self.assertEqual(progress.status_code,200,progress.data);observations.append(progress.json)
            return self.transport(method,url,**kwargs)
        with patch('app.requests.request',side_effect=transport):
            preview=self.client.post('/offline/sync/upload/prepare',headers=headers,data=dict(event_id=self.event_id))
            result=self.client.post('/offline/sync/upload/run',headers=headers,
                data=dict(batch=preview.json['batch'],confirm='yes',progress_token=token))
            self.assertEqual(result.json['acknowledged'],2,result.json)
            self.assertEqual([item['completed'] for item in observations],[0,1])
            self.assertEqual({item['current_name'] for item in observations},{first['name'],second['name']})
            count=len(self.calls)
            final=self.client.get('/offline/sync/progress/'+token,headers=headers).json
            self.assertEqual(len(self.calls),count)
            self.assertEqual((final['completed'],final['total'],final['done']),(2,2,True))
            self.assertEqual([entry['outcome'] for entry in final['recent']],['Acknowledged by website']*2)
            download_token=uuid.uuid4().hex
            downloaded=self.client.post('/offline/sync/download/prepare',headers=headers,data=dict(progress_token=download_token))
            self.assertEqual(downloaded.status_code,200,downloaded.data)
            progress=self.client.get('/offline/sync/progress/'+download_token,headers=headers).json
            self.assertEqual((progress['completed'],progress['total']),(2,2))
            self.assertEqual({item['name'] for item in progress['recent']},{first['name'],second['name']})
        self.assertEqual(self.client.get('/offline/sync/progress/'+token,headers=headers,environ_base={'REMOTE_ADDR':'192.168.137.2'}).status_code,403)
        with observer.session_transaction() as state:state['event_csrf']='different-session'
        self.assertEqual(observer.get('/offline/sync/progress/'+token,headers={'X-CSRF-Token':'different-session'}).status_code,404)

    def test_transfer_failure_does_not_invent_completed_progress(self):
        self.create_person(name='Failed upload')
        headers=self.csrf(admin=True);token=uuid.uuid4().hex
        with patch('app.requests.request',side_effect=requests.Timeout('Temporary failure')):
            result=self.client.post('/offline/sync/download/prepare',headers=headers,data=dict(progress_token=token))
            self.assertEqual(result.status_code,503)
        progress=self.client.get('/offline/sync/progress/'+token,headers=headers).json
        self.assertTrue(progress['failed']);self.assertTrue(progress['done'])
        self.assertEqual(progress['completed'],0);self.assertIsNone(progress['total'])

    def test_manual_download_distinguishes_network_failures_without_exposing_details(self):
        headers=self.csrf(admin=True)
        for error,expected in [(requests.exceptions.SSLError('private diagnostic'),'certificate'),
                (requests.Timeout('private diagnostic'),'timed out'),
                (requests.ConnectionError('private diagnostic'),'internet access')]:
            with patch('app.requests.request',side_effect=error) as network:
                result=self.client.post('/offline/sync/download/prepare',headers=headers)
                self.assertEqual(result.status_code,503)
                self.assertIn(expected,result.json['error'])
                self.assertNotIn('private diagnostic',result.json['error'])
                self.assertEqual(network.call_count,1)

    def test_lost_upload_acknowledgement_retries_without_duplicate_registration(self):
        person=self.create_person()
        headers=self.csrf(admin=True)
        lost=[True]
        def interrupted(method,url,**kwargs):
            result=self.transport(method,url,**kwargs)
            if url.endswith('/records') and lost[0]:
                lost[0]=False
                raise requests.Timeout('Simulated acknowledgement loss')
            return result
        with patch('app.requests.request',side_effect=interrupted):
            for attempt in range(2):
                preview=self.client.post('/offline/sync/upload/prepare',headers=headers,data=dict(event_id=self.event_id))
                result=self.client.post('/offline/sync/upload/run',headers=headers,data=dict(batch=preview.json['batch'],confirm='yes'))
                self.assertEqual(result.status_code,200,result.data)
                self.assertEqual(result.json['failed'],1 if attempt==0 else 0,result.json)
        with self.cloud.app_context():self.assertEqual(self.cloud_db().execute('SELECT COUNT(*) FROM event_attendees').fetchone()[0],1)
        with core.app.app_context():self.assertEqual(core.pending_records(self.event_id),[])

    def test_independent_edits_merge_but_same_field_conflicts_are_not_overwritten(self):
        person=self.create_person()
        path=exchange.PREFIX+'/events/'+EVENT+'/records'
        base=self.website.post(path,headers=self.auth,json=self.upload_body(person)).json['record']
        with self.cloud.app_context():
            self.cloud_db().execute("UPDATE event_attendees SET contact='website contact',revision=revision+1 WHERE key=?",(person['key'],))
            self.cloud_db().commit()
        updated=self.website.post(path,headers=self.auth,json=self.upload_body(dict(person,paid=1),base))
        self.assertEqual(updated.status_code,200,updated.data)
        self.assertEqual(updated.json['record']['contact'],'website contact')
        self.assertEqual(updated.json['record']['paid'],1)
        conflict=self.website.post(path,headers=self.auth,json=self.upload_body(dict(person,contact='different laptop contact'),base))
        self.assertEqual(conflict.status_code,409,conflict.data)
        self.assertIn('contact',conflict.json['fields'])
        self.assertEqual(self.website_document(person['key'])['contact'],'website contact')

    def test_deleted_ticket_tombstone_prevents_resurrection(self):
        person=self.create_person()
        path=exchange.PREFIX+'/events/'+EVENT+'/records'
        base=self.website.post(path,headers=self.auth,json=self.upload_body(person)).json['record']
        deleted=self.website.post(path,headers=self.auth,json=self.upload_body(dict(person,deleted_at=core.utc_now_iso()),base))
        self.assertEqual(deleted.status_code,200,deleted.data)
        self.assertIsNone(self.website_document(person['key']))
        resurrected=self.website.post(path,headers=self.auth,json=self.upload_body(person))
        self.assertEqual(resurrected.status_code,409,resurrected.data)
        self.assertIn('remote_deleted',resurrected.json['fields'])

    def test_source_image_checksum_and_revocation(self):
        path=exchange.PREFIX+'/assets/'+self.photo
        self.assertEqual(self.website.post(path,headers=self.auth,data=b'wrong').status_code,400)
        self.assertEqual(self.website.post(path,headers=self.auth,data=PHOTO).status_code,200)
        revoked=self.website.post(exchange.PREFIX+'/revoke',json=dict(laptop_id=self.auth['X-IOWO-Laptop-ID'],admin_password='website-password'))
        self.assertEqual(revoked.status_code,200)
        self.assertEqual(self.website.get(exchange.PREFIX+'/events',headers=self.auth).status_code,401)

    def test_download_preserves_legacy_release_without_inventing_physical_print(self):
        person=self.create_person(paid=1)
        headers=self.csrf(admin=True)
        with patch('app.requests.request',side_effect=self.transport):
            preview=self.client.post('/offline/sync/upload/prepare',headers=headers,data=dict(event_id=self.event_id))
            uploaded=self.client.post('/offline/sync/upload/run',headers=headers,data=dict(batch=preview.json['batch'],confirm='yes'))
            self.assertEqual(uploaded.json['acknowledged'],1)
            with self.cloud.app_context():
                self.cloud_db().execute('UPDATE event_attendees SET printed=1,released=1,physical_printed=0,revision=revision+1 WHERE key=?',(person['key'],))
                self.cloud_db().commit()
            preview=self.client.post('/offline/sync/download/prepare',headers=headers,data=dict(event_key=EVENT))
            self.assertEqual(preview.status_code,200,preview.data)
            applied=self.client.post('/offline/sync/download/apply',headers=headers,data=dict(batch=preview.json['batch'],confirm='yes'))
            self.assertEqual(applied.status_code,200,applied.data)
            self.assertEqual(applied.json['conflicting'],0)
        local=self.db_person(person['key'])
        self.assertEqual(local['released'],1)
        self.assertEqual(local['physical_printed'],0)

    def test_download_keeps_unsynchronized_local_edits_and_merges_independent_remote_change(self):
        person=self.create_person()
        headers=self.csrf(admin=True)
        with patch('app.requests.request',side_effect=self.transport):
            preview=self.client.post('/offline/sync/upload/prepare',headers=headers,data=dict(event_id=self.event_id))
            self.client.post('/offline/sync/upload/run',headers=headers,data=dict(batch=preview.json['batch'],confirm='yes'))
            with core.app.app_context():
                core.get_db().execute("UPDATE event_attendees SET contact='unsent local contact',revision=revision+1 WHERE key=?",(person['key'],))
                core.get_db().commit()
            with self.cloud.app_context():
                self.cloud_db().execute('UPDATE event_attendees SET paid=1,revision=revision+1 WHERE key=?',(person['key'],))
                self.cloud_db().commit()
            preview=self.client.post('/offline/sync/download/prepare',headers=headers,data=dict(event_key=EVENT))
            applied=self.client.post('/offline/sync/download/apply',headers=headers,data=dict(batch=preview.json['batch'],confirm='yes'))
            self.assertEqual(applied.status_code,200,applied.data)
            self.assertEqual(applied.json['conflicting'],0)
        local=self.db_person(person['key'])
        self.assertEqual(local['contact'],'unsent local contact')
        self.assertEqual(local['paid'],1)
        with core.app.app_context():self.assertEqual(len(core.pending_records(self.event_id)),1)

    def test_first_connection_downloads_active_event_without_an_event_choice(self):
        settings=core.load_settings();settings.pop('website_event_key',None);core.save_settings(settings)
        headers=self.csrf(admin=True)
        with patch('app.requests.request',side_effect=self.transport):
            result=self.client.post('/offline/sync/connect',headers=headers,data=dict(website_url='https://website.test',website_password='website-password'))
        self.assertEqual(result.status_code,200,result.data)
        self.assertIn('/enroll',self.calls[0][1])
        self.assertTrue(any('/snapshot' in url for method,url in self.calls))
        self.assertEqual(core.load_settings()['website_event_key'],EVENT)
        self.assertNotIn('website-password',Path(core.data_path('settings.json')).read_text())
        with patch('app.requests.request',side_effect=AssertionError('Startup must use its cached event')):
            self.assertEqual(self.client.get('/event-registration?tab=admin').status_code,200)

    def test_native_setup_can_download_without_a_browser_request_context(self):
        with patch('app.requests.request',side_effect=self.transport),core.app.app_context():
            result=core.setup_website_event('https://website.test','website-password')
            self.assertTrue(result['ok'])
            self.assertEqual(core.event_current()['key'],EVENT)

    def test_website_active_event_replaces_seed_without_reassigning_old_registrations(self):
        person=self.create_person(paid=1)
        old_key='d'*32
        with core.app.app_context():
            core.get_db().execute('UPDATE registration_events SET key=? WHERE id=?',(old_key,self.event_id));core.get_db().commit()
        headers=self.csrf(admin=True)
        with patch('app.requests.request',side_effect=self.transport):
            result=self.client.post('/offline/sync/connect',headers=headers,data=dict(website_url='https://website.test',website_password='website-password'))
        self.assertEqual(result.status_code,200,result.data)
        saved=self.db_person(person['key'])
        self.assertEqual(saved['created_at'],person['created_at'])
        self.assertEqual(saved['event_id'],self.event_id)
        with core.app.app_context():
            self.assertEqual(core.event_current()['key'],EVENT)
            self.assertNotEqual(core.event_current()['id'],self.event_id)
            self.assertEqual(core.get_db().execute('SELECT key FROM registration_events WHERE id=?',(self.event_id,)).fetchone()[0],old_key)
        self.assertEqual(self.client.post('/offline/sync/link-event',headers=headers,data=dict(event_id=self.event_id,event_key=EVENT,confirm='LINK')).status_code,403)

    def test_no_active_website_event_blocks_first_setup_without_overwriting_local_data(self):
        person=self.create_person()
        with self.cloud.app_context():
            self.cloud_db().execute('UPDATE registration_events SET active=0');self.cloud_db().commit()
        headers=self.csrf(admin=True)
        with patch('app.requests.request',side_effect=self.transport):
            result=self.client.post('/offline/sync/connect',headers=headers,data=dict(website_url='https://website.test',website_password='website-password'))
        self.assertEqual(result.status_code,400)
        self.assertIn('exactly one active',result.json['error'])
        self.assertEqual(self.db_person(person['key'])['created_at'],person['created_at'])

    def test_local_event_editing_selection_and_query_overrides_are_disabled(self):
        headers=self.csrf(admin=True)
        for route in ['/event-registration/admin/event/save','/event-registration/admin/event/preview',f'/event-registration/admin/event/{self.event_id}/delete',f'/offline/events/{self.event_id}/activate','/offline/sync/link-event']:
            self.assertEqual(self.client.post(route,headers=headers).status_code,403)
        page=self.client.get('/event-registration?tab=admin&event=9999')
        self.assertIn('District Convention 2026',page.text)
        for control in ['eventAdminSelect','eventCreateButton','eventEditButton','eventConfigForm']:
            self.assertNotIn('id="'+control+'"',page.text)
        page=self.client.get('/offline/sync')
        for control in ['remoteEvent','linkEventForm','data-activate-event']:
            self.assertNotIn(control,page.text)


@unittest.skipUnless(os.name=='nt','Windows application byte-range locking')
class ApplicationLockTests(unittest.TestCase):
    def test_empty_and_existing_locks_exclude_other_processes_and_allow_reopening(self):
        script='''
import sys
import launcher
try:
    handle=launcher.acquire_application_lock(sys.argv[1])
except RuntimeError as exc:
    print(str(exc))
    sys.exit(23)
else:
    handle.close()
'''
        with tempfile.TemporaryDirectory(prefix='iowo-lock-test-') as directory:
            path=Path(directory)/'application.lock'
            for content in (b'',b'0'):
                with self.subTest(content=content):
                    path.write_bytes(content)
                    handle=launcher.acquire_application_lock(path)
                    try:
                        child=subprocess.run([sys.executable,'-c',script,str(path)],
                            cwd=core.APP_ROOT,capture_output=True,text=True,timeout=30,
                            creationflags=subprocess.CREATE_NO_WINDOW)
                        self.assertEqual(child.returncode,23,child.stderr)
                        self.assertIn('already running',child.stdout)
                        self.assertNotIn('Permission denied',child.stdout)
                    finally:
                        handle.close()
                    with launcher.acquire_application_lock(path):
                        pass
                    self.assertEqual(path.read_bytes(),content)

    def test_abrupt_process_exit_releases_lock_without_deleting_file(self):
        with tempfile.TemporaryDirectory(prefix='iowo-lock-test-') as directory:
            path=Path(directory)/'application.lock'
            child=subprocess.run([sys.executable,'-c',
                'import os,sys,launcher; handle=launcher.acquire_application_lock(sys.argv[1]); os._exit(0)',str(path)],
                cwd=core.APP_ROOT,capture_output=True,text=True,timeout=30,
                creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(child.returncode,0,child.stderr)
            with launcher.acquire_application_lock(path):
                pass
            self.assertTrue(path.exists())

    def test_lock_held_by_previous_versions_is_respected_before_starting_server(self):
        import msvcrt
        script='''
import os,sys
os.environ['IOWO_DATA_DIR']=sys.argv[1]
import app,launcher
host=launcher.DesktopHost(app)
try:
    host.start()
except RuntimeError as exc:
    print(str(exc))
    sys.exit(23)
finally:
    host.stop()
'''
        with tempfile.TemporaryDirectory(prefix='iowo-lock-test-') as directory:
            path=Path(directory)/'application.lock'
            path.write_bytes(b'0')
            with path.open('r+b') as legacy_handle:
                msvcrt.locking(legacy_handle.fileno(),msvcrt.LK_NBLCK,1)
                child=subprocess.run([sys.executable,'-c',script,directory],
                    cwd=core.APP_ROOT,capture_output=True,text=True,timeout=30,
                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(child.returncode,23,child.stderr)
            self.assertIn('already running',child.stdout)
            self.assertNotIn('Permission denied',child.stdout)

    def test_access_denial_is_not_reported_as_another_running_instance(self):
        with tempfile.TemporaryDirectory(prefix='iowo-lock-test-') as directory:
            with self.assertRaises(PermissionError) as raised:
                launcher.acquire_application_lock(directory)
            message=launcher.startup_error_message(raised.exception,Path(directory)/'application.log')
            self.assertIn('Windows denied access',message)
            self.assertIn(directory,message)
            self.assertNotIn('already running',message)
            self.assertNotIn('WebView2',message)

    def test_unexpected_lock_errors_close_handle_and_keep_original_cause(self):
        import errno
        import msvcrt
        handle=Mock()
        error=OSError(errno.EIO,'Synthetic I/O failure')
        with patch('builtins.open',return_value=handle),patch.object(msvcrt,'locking',side_effect=error):
            with self.assertRaises(OSError) as raised:
                launcher.acquire_application_lock('unused.lock')
        self.assertIs(raised.exception,error)
        handle.close.assert_called_once()


class DesktopTests(RegistrationFixture):
    def setUp(self):
        super().setUp()
        from werkzeug.test import Client
        from werkzeug.wrappers import Response
        class LoopbackClient(Client):
            def open(self,*args,**kwargs):
                overrides=kwargs.setdefault('environ_overrides',{})
                overrides.setdefault('REMOTE_ADDR','127.0.0.1')
                return super().open(*args,**kwargs)
        self.host=launcher.DesktopHost(core,testing=True)
        self.host.host='127.0.0.1:9090'
        self.host.storage_ready=True
        self.host.state.update(server_ready=True,progress=100)
        self.desktop=LoopbackClient(self.host,Response)
        self.base='http://127.0.0.1:9090'
        page=self.desktop.get('/_desktop/',base_url=self.base)
        self.assertEqual(page.status_code,200,page.text)
        self.token=re.search(r'name="desktop-csrf" content="([^"]+)"',page.text).group(1)
        self.addCleanup(self.host.stop)

    def desktop_post(self,path,data=None,**kwargs):
        response=self.desktop.post('/_desktop/'+path,base_url=self.base,json=data or {},
                                   headers={'X-CSRF-Token':self.token},**kwargs)
        if response.is_json and response.json.get('csrf'):self.token=response.json['csrf']
        return response

    def unlock(self):
        response=self.desktop_post('login',dict(password='Abcdef'))
        self.assertEqual(response.status_code,200,response.text)

    def test_workspace_requires_password_and_phone_cannot_spoof_desktop_access(self):
        self.assertEqual(self.desktop.get('/event-registration?tab=admin',base_url=self.base).status_code,302)
        self.assertEqual(self.desktop_post('login',dict(password='Wrong')).status_code,403)
        self.unlock()
        page=self.desktop.get('/event-registration?tab=admin',base_url=self.base)
        self.assertEqual(page.status_code,200)
        self.assertIn('id="eventSettingsButton"',page.text)
        self.assertIn('iowo_workspace=',page.headers.get('Set-Cookie',''))
        self.assertNotIn('; Secure',page.headers.get('Set-Cookie',''))
        phone=self.client.get('/event-registration?tab=admin',headers={'X-IOWO-Desktop':'true'})
        self.assertNotIn('id="eventSettingsButton"',phone.text)
        self.assertEqual(self.desktop.get('/_desktop/state',base_url='http://evil.example:9090').status_code,403)
        self.assertEqual(self.desktop.get('/_desktop/state',base_url=self.base,environ_overrides={'REMOTE_ADDR':'192.168.137.2'}).status_code,403)

    def test_app_update_controls_are_manual_authenticated_and_laptop_only(self):
        with patch.object(self.host.updater,'check') as check,patch.object(self.host.updater,'download') as download:
            self.assertEqual(self.desktop_post('updates/check').status_code,403)
            self.unlock()
            for _ in range(3):
                state=self.desktop.get('/_desktop/state',base_url=self.base)
                self.assertEqual(state.json['app_version'],launcher.APP_VERSION)
            self.assertIn('id="checkAppUpdates"',self.desktop.get('/_desktop/',base_url=self.base).text)
            check.assert_not_called();download.assert_not_called()
            self.assertEqual(self.desktop.post('/_desktop/updates/check',base_url=self.base,json={}).status_code,403)
            self.assertEqual(self.desktop_post('updates/check',environ_overrides={'REMOTE_ADDR':'192.168.137.2'}).status_code,403)
            self.assertEqual(self.desktop_post('updates/check').status_code,200);check.assert_called_once()
            self.assertEqual(self.desktop_post('updates/download').status_code,200);download.assert_called_once()

    def test_app_install_requires_confirmation_and_finishing_prints_and_transfers(self):
        self.unlock()
        with patch.object(self.host.updater,'install') as install,patch('launcher.sys.frozen',True,create=True):
            self.assertEqual(self.desktop_post('updates/install').status_code,400)
            self.host.busy=True
            self.assertEqual(self.desktop_post('updates/install',dict(confirm='yes')).status_code,400)
            self.host.busy=False
            core._active_print_jobs.add('temporary-update-guard')
            try:self.assertEqual(self.desktop_post('updates/install',dict(confirm='yes')).status_code,400)
            finally:core._active_print_jobs.discard('temporary-update-guard')
            with core._transfer_lock:
                self.assertEqual(self.desktop_post('updates/install',dict(confirm='yes')).status_code,400)
            install.assert_not_called()
            self.assertEqual(self.desktop_post('updates/install',dict(confirm='yes')).status_code,200)
            install.assert_called_once()

    def test_connected_devices_use_hotspot_associations_and_protect_names(self):
        settings=core.load_settings();settings.update(phone_network_mode='laptop-hotspot',phone_network_priority='wifi-first-v1');core.save_settings(settings)
        info=dict(ok=True,hotspot_on=True,devices=[
            dict(mac='02-00-00-00-00-01',hostnames=['192.168.137.2','Registration phone']),
            dict(mac='02:00:00:00:00:01',hostnames=['Registration phone']),
            dict(mac='02:00:00:00:00:02',hostnames=['192.168.137.3'])])
        with patch('launcher.windows_info',return_value=info) as inspect,patch('requests.request',side_effect=AssertionError('Device monitoring must stay local')):
            self.host.refresh_clients()
        inspect.assert_called_once_with('Clients')
        self.assertNotIn('connected_devices',self.desktop.get('/_desktop/state',base_url=self.base).json)
        self.unlock()
        status=self.desktop.get('/_desktop/state',base_url=self.base).json['connected_devices']
        self.assertEqual(status['count'],2)
        self.assertEqual(status['devices'][0]['name'],'Registration phone')
        self.assertEqual(status['devices'][1]['addresses'],['192.168.137.3'])
        self.assertTrue(status['devices'][1]['name'].startswith('Unnamed device'))
        with patch('launcher.windows_info',return_value=dict(ok=True,hotspot_on=True,devices=[])):
            self.host.refresh_clients()
        self.assertEqual(self.host.connected_devices['count'],0)
        self.assertEqual(self.host.connected_devices['devices'],[])

    def test_device_check_failure_is_unavailable_instead_of_a_false_zero(self):
        settings=core.load_settings();settings.update(phone_network_mode='laptop-hotspot',phone_network_priority='wifi-first-v1');core.save_settings(settings)
        self.host.connected_devices=dict(available=True,count=1,devices=[dict(name='Old device')])
        with patch('launcher.windows_info',return_value=dict(ok=False,error='Test device check timeout')):
            self.host.refresh_clients()
        self.assertFalse(self.host.connected_devices['available'])
        self.assertIsNone(self.host.connected_devices['count'])
        self.assertEqual(self.host.connected_devices['devices'],[])

    def test_password_change_uses_six_letters_and_invalidates_old_phone_sessions(self):
        self.unlock()
        self.assertEqual(self.desktop_post('password',dict(password='abc12!',confirm='abc12!')).status_code,400)
        self.assertEqual(self.desktop_post('password',dict(password='abcdefg',confirm='abcdefg')).status_code,400)
        self.assertEqual(self.desktop_post('password',dict(password='Ghijkl',confirm='ghijkl')).status_code,400)
        self.assertEqual(self.desktop_post('password',dict(password='Ghijkl',confirm='Ghijkl')).status_code,200)
        self.assertTrue(core.event_password_matches('Ghijkl'))
        self.assertFalse(core.event_password_matches('Abcdef'))
        self.assertNotIn('Ghijkl',Path(core.data_path('settings.json')).read_text())
        self.assertTrue(self.desktop.get('/_desktop/state',base_url=self.base).json['unlocked'])

    def test_required_steps_cannot_be_skipped_optional_choices_are_preserved(self):
        self.unlock()
        for step in ('storage','password','event'):
            self.assertEqual(self.desktop_post('step',dict(step=step,status='skipped')).status_code,400)
            self.assertEqual(self.desktop_post('step',dict(step=step,status='done')).status_code,200)
        self.assertTrue(self.host.registration_ready())
        self.assertEqual(self.desktop_post('step',dict(step='hotspot',status='done')).status_code,400)
        self.assertEqual(self.desktop_post('step',dict(step='hotspot',status='skipped')).status_code,200)
        self.assertEqual(core.load_settings()['desktop_setup']['hotspot']['status'],'skipped')
        self.assertEqual(self.desktop_post('lock').status_code,200)
        self.assertEqual(self.desktop.get('/offline/sync',base_url=self.base).status_code,302)

    def test_setup_requires_csrf_and_never_performs_website_exchange(self):
        self.unlock()
        with patch('requests.request',side_effect=AssertionError('Unrequested website exchange')):
            self.assertEqual(self.desktop.post('/_desktop/step',base_url=self.base,json=dict(step='printer',status='skipped')).status_code,403)
            self.assertEqual(self.desktop.get('/_desktop/state',base_url=self.base).status_code,200)
            self.assertEqual(self.desktop_post('step',dict(step='printer',status='skipped')).status_code,200)

    def test_existing_password_cannot_be_overwritten_without_unlocking(self):
        self.assertEqual(self.desktop_post('password',dict(password='Ghijkl',confirm='Ghijkl')).status_code,403)
        self.assertTrue(core.event_password_matches('Abcdef'))
        settings=core.load_settings();settings['admin_password_hash']='';settings.pop('admin_password_policy',None);core.save_settings(settings)
        self.assertEqual(self.desktop_post('password',dict(password='Ghijkl',confirm='Ghijkl')).status_code,200)
        self.assertTrue(self.desktop.get('/_desktop/state',base_url=self.base).json['unlocked'])

    def test_selected_backup_destination_contains_restorable_records(self):
        self.create_person()
        folder=self.root/'external-backup';folder.mkdir()
        settings=core.load_settings();settings['backup_directory']=str(folder);core.save_settings(settings)
        self.unlock()
        result=self.desktop_post('action/backup')
        self.assertEqual(result.status_code,200,result.text)
        backups=list(folder.glob('*.zip'))
        self.assertEqual(len(backups),1)
        core.validate_backup(backups[0])

    def test_failed_hotspot_does_not_prevent_laptop_startup(self):
        settings=core.load_settings();settings.update(phone_network_mode='laptop-hotspot',phone_network_priority='wifi-first-v1');core.save_settings(settings)
        with patch('launcher.windows_info',return_value=dict(ok=False,error='Hotspot unavailable',addresses=[])),patch('requests.request',side_effect=AssertionError('Unexpected website connection')):
            self.host.prepare()
        self.assertTrue(self.host.state['server_ready'])
        self.assertFalse(self.host.state['hotspot_ready'])
        self.assertEqual(self.host.state['progress'],100)
        self.assertEqual(self.host.servers,{})

    def test_all_wifi_is_initial_priority_and_later_deliberate_choices_are_saved(self):
        settings=core.load_settings();settings.update(phone_network_mode='laptop-hotspot',phone_network_address='192.168.137.1');core.save_settings(settings)
        actions=[]
        def inspect(action,**options):
            actions.append(action)
            if action=='Networks':return dict(ok=True,addresses=[dict(IPAddress='192.168.1.20',InterfaceAlias='Wi-Fi',kind='wifi')])
            if action=='Start':return dict(ok=True,ssid='Test laptop hotspot',password='test-key',addresses=[dict(IPAddress='192.168.137.1')])
            return dict(ok=True,firewall_ready=True)
        with patch('launcher.windows_info',side_effect=inspect),patch('launcher.current_wifi_details',return_value={}),patch('launcher.start_server',side_effect=lambda *args:Mock()),patch('launcher.local_health',return_value=dict(application='IOWO Offline Registration')),patch('requests.request',side_effect=AssertionError('Startup must stay local')):
            self.assertEqual(self.host.snapshot()['network_mode'],'wifi')
            self.host.prepare()
            self.assertNotIn('Start',actions)
            self.assertEqual(self.host.state['phone_url'],'https://192.168.1.20:5443/')
            self.assertEqual(core.load_settings()['phone_network_mode'],'wifi')
            self.host.prepare_phones('laptop-hotspot')
            self.assertEqual(self.host.preferred_phone_network(),'laptop-hotspot')
            self.host.prepare_phones()
            self.assertEqual(actions[-1],'Start')

    def test_shared_network_modes_bind_only_selected_adapter_without_starting_hotspot(self):
        interfaces=[dict(IPAddress='192.168.1.20',InterfaceAlias='Wi-Fi',kind='wifi'),
                    dict(IPAddress='10.0.0.20',InterfaceAlias='Ethernet',kind='lan'),
                    dict(IPAddress='127.0.0.1',InterfaceAlias='Invalid',kind='wifi')]
        def inspect(action,**options):
            if action=='Networks':return dict(ok=True,addresses=interfaces)
            self.assertEqual(action,'Inspect')
            self.assertIn(options['HotspotAddress'],['192.168.1.20','10.0.0.20'])
            return dict(ok=True,firewall_ready=True)
        with patch('launcher.windows_info',side_effect=inspect),patch('launcher.start_server',side_effect=lambda *args:Mock()) as server,patch('launcher.local_health',return_value=dict(application='IOWO Offline Registration')),patch('requests.request',side_effect=AssertionError('Local networking must not contact website')):
            for mode,address in [('wifi','192.168.1.20'),('phone-hotspot','192.168.1.20'),('lan','10.0.0.20')]:
                previous=list(self.host.servers.values())
                self.host.prepare_phones(mode,address)
                for old in previous:old.stop.assert_called_once()
                self.assertTrue(self.host.state['phone_ready'])
                self.assertEqual(self.host.state['phone_url'],'https://'+address+':5443/')
                self.assertEqual(core.load_settings()['phone_network_mode'],mode)
                self.assertEqual({call.args[1] for call in server.call_args_list[-2:]},{address})
                self.assertNotIn('127.0.0.1',[item['IPAddress'] for item in self.host.network_interfaces])
            self.unlock()
            self.assertEqual(self.desktop.get('/_desktop/qr/wifi',base_url=self.base).status_code,404)
            self.assertEqual(self.desktop.get('/_desktop/qr/registration',base_url=self.base).status_code,200)
            self.host.refresh_clients()
            self.assertFalse(self.host.connected_devices['available'])
            self.assertIsNone(self.host.connected_devices['count'])

    def test_wifi_qr_uses_selected_connected_profile_and_rejects_old_images(self):
        self.unlock()
        details=dict(ssid='Router Wi-Fi',password='temporary-test-key',wifi_qr_available=True,wifi_auth='WPA',wifi_hidden=False)
        interfaces=[dict(IPAddress='192.168.1.20',InterfaceAlias='Wi-Fi',InterfaceGuid='test-guid',kind='wifi')]
        def inspect(action,**options):
            return dict(ok=True,addresses=interfaces) if action=='Networks' else dict(ok=True,firewall_ready=True)
        with patch('launcher.windows_info',side_effect=inspect),patch('launcher.current_wifi_details',return_value=details) as profile,patch('launcher.start_server',side_effect=lambda *args:Mock()),patch('launcher.local_health',return_value=dict(application='IOWO Offline Registration')):
            # Mode clicks omit an address and select a freshly detected matching adapter.
            self.host.prepare_phones('wifi')
            profile.assert_called_with('test-guid')
            self.assertEqual(self.host.snapshot()['ssid'],'Router Wi-Fi')
            old_revision=self.host.network['revision']
            with patch('launcher.qr_picture',return_value=Image.new('RGB',(240,240))) as qr:
                response=self.desktop.get('/_desktop/qr/wifi?mode=wifi&address=192.168.1.20&revision='+old_revision,base_url=self.base)
                self.assertEqual(response.status_code,200)
                self.assertIn('S:Router Wi-Fi;',qr.call_args.args[0])
                self.assertIn('P:temporary-test-key;',qr.call_args.args[0])
            self.assertNotIn('temporary-test-key',self.desktop.get('/_desktop/state',base_url=self.base).text)
            self.assertNotIn('temporary-test-key',Path(core.data_path('settings.json')).read_text())
            self.host.prepare_phones('phone-hotspot')
            self.assertEqual(self.desktop.get('/_desktop/qr/registration?revision='+old_revision,base_url=self.base).status_code,404)
            self.assertEqual(self.desktop.get('/_desktop/qr/registration?mode=wifi',base_url=self.base).status_code,404)
            self.host.busy=True
            self.assertEqual(self.desktop.get('/_desktop/qr/wifi',base_url=self.base).status_code,404)
            self.host.busy=False
        self.assertEqual(self.desktop_post('lock').status_code,200)
        self.assertEqual(self.desktop.get('/_desktop/qr/wifi',base_url=self.base).status_code,403)

    def test_missing_or_wrong_adapter_preserves_running_connection_and_laptop_startup(self):
        old=Mock();self.host.servers={'existing':old}
        with patch('launcher.windows_info',return_value=dict(ok=True,addresses=[dict(IPAddress='192.168.1.20',kind='wifi')])):
            for mode,address in [('wifi','192.168.1.99'),('lan','192.168.1.20')]:
                with self.assertRaises(ValueError):self.host.prepare_phones(mode,address)
            old.stop.assert_not_called()
            self.assertNotIn('phone_network_mode',core.load_settings())
            settings=core.load_settings();settings.update(phone_network_mode='wifi',phone_network_address='192.168.1.99',phone_network_priority='wifi-first-v1');core.save_settings(settings)
            self.host.prepare()
            self.assertEqual(self.host.state['progress'],100)
            self.assertTrue(self.host.state['server_ready'])

    def test_saved_wifi_adapter_recovers_changed_dhcp_address_offline(self):
        settings=core.load_settings();settings.update(phone_network_mode='wifi',phone_network_priority='wifi-first-v1',
            phone_network_address='192.168.1.99',phone_network_adapter='saved-adapter');core.save_settings(settings)
        interfaces=[dict(IPAddress='192.168.1.20',InterfaceAlias='Wi-Fi',InterfaceGuid='saved-adapter',kind='wifi'),
                    dict(IPAddress='10.0.0.5',InterfaceAlias='Other Wi-Fi',InterfaceGuid='other-adapter',kind='wifi')]
        def inspect(action,**options):
            return dict(ok=True,addresses=interfaces) if action=='Networks' else dict(ok=True,firewall_ready=False,firewall_message='Repair required')
        with patch('launcher.windows_info',side_effect=inspect),patch('launcher.current_wifi_details',return_value={}),\
                patch('launcher.start_server',side_effect=lambda *args:Mock()),\
                patch('launcher.local_health',return_value=dict(application='IOWO Offline Registration')),\
                patch('requests.request',side_effect=AssertionError('Local DHCP recovery must stay offline')):
            self.host.prepare_phones()
        self.assertEqual(self.host.state['phone_url'],'https://192.168.1.20:5443/')
        self.assertEqual(core.load_settings()['phone_network_address'],'192.168.1.20')
        self.assertEqual(core.load_settings()['phone_network_adapter'],'saved-adapter')
        self.assertFalse(self.host.state['firewall_ready'])
        self.assertTrue(any(check['check']=='Phone firewall' and not check['ok'] for check in self.host.state['checks']))

    def test_firewall_repair_is_explicit_authenticated_and_verifies_before_completion(self):
        self.host.state.update(hotspot_ready=True,local_address='192.168.1.20',port=5443,firewall_ready=False)
        with patch('launcher.windows_info',return_value=dict(ok=True,firewall_ready=True)) as helper:
            self.assertEqual(self.desktop_post('action/firewall').status_code,403)
            helper.assert_not_called()
            self.unlock()
            self.assertEqual(self.desktop_post('action/firewall').status_code,200)
            deadline=time.monotonic()+5
            while self.host.busy and time.monotonic()<deadline:time.sleep(.01)
            self.assertFalse(self.host.busy)
            self.assertTrue(self.host.state['firewall_ready'])
            self.assertEqual(core.load_settings()['desktop_setup']['firewall']['status'],'done')
            helper.assert_called_once_with('RepairFirewall',SecurePort=5443,
                ProgramPath=str(Path(sys.executable).resolve()),HotspotAddress='192.168.1.20')
        with patch('launcher.windows_info',return_value=dict(ok=False,firewall_ready=False,error='Repair cancelled')):
            self.assertEqual(self.desktop_post('action/firewall').status_code,200)
            deadline=time.monotonic()+5
            while self.host.busy and time.monotonic()<deadline:time.sleep(.01)
            self.assertFalse(self.host.state['firewall_ready'])
            self.assertEqual(self.host.state['error'],'Repair cancelled')

    def test_admin_transfer_buttons_are_desktop_only_and_page_loads_do_not_transfer(self):
        with patch('requests.request',side_effect=AssertionError('Pages and previews must not exchange online')):
            self.unlock()
            page=self.desktop.get('/event-registration?tab=admin',base_url=self.base)
            self.assertIn('data-transfer="download"',page.text)
            self.assertIn('data-transfer="upload"',page.text)
            self.assertIn('id="confirmUpload"',page.text)
            self.assertIn('id="confirmDownload"',page.text)
            self.csrf(admin=True)
            phone=self.client.get('/event-registration?tab=admin',environ_overrides={'REMOTE_ADDR':'192.168.1.22'})
            self.assertNotIn('data-transfer=',phone.text)
            self.assertNotIn('id="websiteTransferDialog"',phone.text)
        self.assertEqual(self.desktop_post('network',dict(mode='invalid')).status_code,400)
        self.assertEqual(self.desktop_post('network',dict(mode='wifi',address='127.0.0.1')).status_code,400)
        self.assertEqual(self.desktop.post('/_desktop/network',base_url=self.base,json=dict(mode='wifi',address='192.168.1.20')).status_code,403)

    def test_registration_waits_for_required_setup_and_reconfirms_a_changed_event(self):
        core.app.config['REGISTRATION_SETUP_CHECK']=self.host.registration_ready
        self.assertEqual(self.client.post('/event-registration/details').status_code,409)
        self.unlock()
        for step in ('storage','password','event'):
            self.assertEqual(self.desktop_post('step',dict(step=step,status='done')).status_code,200)
        self.assertTrue(self.host.registration_ready())
        with core.app.app_context():
            core.get_db().execute('UPDATE registration_events SET key=? WHERE id=?',('d'*32,self.event_id))
            core.get_db().commit()
        self.assertFalse(self.host.registration_ready())

    def test_failed_phone_tls_keeps_hotspot_address_available_for_firewall_setup(self):
        network=dict(ok=True,addresses=[dict(IPAddress='192.168.137.1')],firewall_ready=False)
        with patch('launcher.windows_info',return_value=network),patch('launcher.start_server',side_effect=OSError('Test listener failure')):
            self.host.prepare_phones('laptop-hotspot')
        self.assertTrue(self.host.state['hotspot_ready'])
        self.assertFalse(self.host.state['phone_ready'])
        self.assertEqual(self.host.state['local_address'],'192.168.137.1')
        self.assertEqual(self.host.servers,{})


class NativePrintingTests(unittest.TestCase):
    @unittest.skipUnless(os.name=='nt','Windows native printer bridge')
    def test_native_cancel_preserves_owner_request_and_submits_only_once(self):
        payload=dict(printer='Test printer',owner_handle=1234,owner_pid=4321,title='Synthetic delegate José',images=[])
        with tempfile.TemporaryDirectory() as directory,patch('launcher.subprocess.Popen') as spawn,\
                patch.object(launcher.ctypes.windll.user32,'AllowSetForegroundWindow',return_value=True) as allow:
            process=spawn.return_value.__enter__.return_value
            process.pid=2468
            process.communicate.return_value=(json.dumps(dict(ok=True,cancelled=True,printer='Test printer')),'')
            result=launcher.windows_print_job(payload,directory)
            self.assertTrue(result['ok']);self.assertTrue(result['cancelled'])
            self.assertEqual(json.loads((Path(directory)/'request.json').read_text(encoding='utf-8')),payload)
            self.assertEqual(spawn.call_count,1)
            process.communicate.assert_called_once_with()
            allow.assert_called_once_with(2468)

    @unittest.skipUnless(os.name=='nt','Windows native printer bridge')
    def test_unreadable_native_response_never_retries_or_claims_success(self):
        with tempfile.TemporaryDirectory() as directory,patch('launcher.subprocess.Popen') as spawn,\
                patch.object(launcher.ctypes.windll.user32,'AllowSetForegroundWindow',return_value=False):
            process=spawn.return_value.__enter__.return_value
            process.pid=2468
            process.communicate.return_value=('invalid helper response','')
            result=launcher.windows_print_job(dict(printer='Synthetic printer',images=[]),directory)
            self.assertFalse(result['ok'])
            self.assertIn('Check the printer',result['error'])
            self.assertEqual(spawn.call_count,1)


class CertificateTests(unittest.TestCase):
    def test_wifi_profile_sharing_requires_personal_plaintext_or_open_network(self):
        def document(authentication='WPA2PSK',encryption='AES',protected='false',password='test-only-password'):
            return f'''<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1"><SSIDConfig><SSID><name>Test router</name></SSID><nonBroadcast>true</nonBroadcast></SSIDConfig><MSM><security><authEncryption><authentication>{authentication}</authentication><encryption>{encryption}</encryption></authEncryption><sharedKey><protected>{protected}</protected><keyMaterial>{password}</keyMaterial></sharedKey></security></MSM></WLANProfile>'''
        personal=launcher.wifi_profile_details(document())
        self.assertTrue(personal['wifi_qr_available'])
        self.assertTrue(personal['wifi_hidden'])
        for profile in [document(protected='true'),document(authentication='WPA2'),document(password='')]:
            details=launcher.wifi_profile_details(profile)
            self.assertFalse(details['wifi_qr_available'])
            self.assertEqual(details['password'],'')
        opened=launcher.wifi_profile_details(document(authentication='open',encryption='none',password=''))
        self.assertTrue(opened['wifi_qr_available'])
        self.assertEqual(opened['wifi_auth'],'nopass')

    def test_idle_tcp_connection_does_not_block_other_tls_handshakes(self):
        with tempfile.TemporaryDirectory() as directory:
            certificates=launcher.ensure_certificates(directory,[])
            server=launcher.start_server(core.app,'127.0.0.1',0,certificates)
            port=server.socket.getsockname()[1]
            idle=socket.create_connection(('127.0.0.1',port))
            try:
                time.sleep(.15)
                started=time.monotonic()
                result=launcher.local_health('https://127.0.0.1:'+str(port)+'/healthz',certificates['ca'])
                self.assertTrue(result['ok'])
                self.assertLess(time.monotonic()-started,2.5)
            finally:
                idle.close();server.stop()
    def test_completed_checks_identify_password_and_firewall_actions(self):
        result=dict(hotspot_ready=True,password_ready=False,event_ready=True,firewall_ready=False)
        message=launcher.preparation_summary(result)
        self.assertIn('Admin password',message)
        self.assertIn('Windows Firewall',message)
        self.assertNotIn('enable the laptop hotspot',message)
        self.assertNotIn('94',message)
        self.assertEqual(launcher.setup_items(dict(hotspot_ready=True,password_ready=True,event_ready=True,firewall_ready=True)),[])
        # An absent/offline printer is never an unfinished startup requirement.
        ready_without_printer=dict(hotspot_ready=True,password_ready=True,event_ready=True,firewall_ready=True,printer_ready=False)
        self.assertEqual(launcher.setup_items(ready_without_printer),[])
        self.assertTrue(launcher.preparation_summary(ready_without_printer).startswith('Ready.'))

    def test_printer_timeout_is_nonfatal(self):
        with patch('launcher.os.name','nt'),patch('launcher.subprocess.run',side_effect=__import__('subprocess').TimeoutExpired('printer check',8)):
            result=launcher.windows_info('Printers')
        self.assertFalse(result['ok'])
        self.assertIn('later',result['error'])

    def test_wifi_and_registration_qr_render_at_requested_size(self):
        payload=launcher.wifi_payload('IOWO; hotspot','test:password')
        self.assertIn('IOWO\\; hotspot',payload)
        self.assertIn('test\\:password',payload)
        for value in [payload,'https://192.168.137.1:5443/']:
            picture=launcher.qr_picture(value)
            self.assertEqual(picture.size,(220,220))
            self.assertGreater(len(picture.getcolors()),1)

    def test_ca_is_stable_and_server_certificate_tracks_detected_address(self):
        from cryptography import x509
        with tempfile.TemporaryDirectory() as directory:
            first=launcher.ensure_certificates(directory,['192.168.137.1'])
            root=first['ca'].read_bytes()
            first_leaf=first['certificate'].read_bytes()
            second=launcher.ensure_certificates(directory,['192.168.137.1'])
            self.assertEqual(second['certificate'].read_bytes(),first_leaf)
            third=launcher.ensure_certificates(directory,['192.168.50.1'])
            self.assertEqual(third['ca'].read_bytes(),root)
            certificate=x509.load_pem_x509_certificate(third['certificate'].read_bytes())
            addresses=certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            self.assertIn('192.168.50.1',[str(value) for value in addresses.get_values_for_type(x509.IPAddress)])


if __name__=='__main__':
    unittest.main()
