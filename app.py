"""IOWO District 4 offline registration: one laptop database, many phone browsers.

The event functions below are adapted from website commit 5b60033. No AI,
Google Sheets, Drive, meal scanner, or automatic online synchronization runs here.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import ipaddress
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from functools import wraps
from pathlib import Path
from urllib.parse import urlsplit

import requests
from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   render_template_string, request, send_file, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.exceptions import HTTPException
from flask.sessions import SecureCookieSessionInterface

import registration_sync as exchange
from app_updates import network_error_message

APP_ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
DEFAULT_DATA = Path(os.environ.get('IOWO_DATA_DIR') or
                    Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'IOWO District4 Offline')
PH_TZ = timezone(timedelta(hours=8))
CCM_BASE_URL = 'https://iowod4tool.coresite.pro/ccm'
EVENT_TYPES = ('District Convention', 'Youth Convention')
EVENT_PRINT_WIDTH_MM, EVENT_PRINT_HEIGHT_MM = 93, 141
EVENT_PAPER_WIDTH_MM, EVENT_PAPER_HEIGHT_MM = 100, 148
EVENT_PRINT_OFFSET_X_MM, EVENT_PRINT_OFFSET_Y_MM = -0.5, -0.5
EVENT_HARVEST_THEME = 'The Urgent Call For The Great Harvest'
EVENT_HARVEST_SCRIPTURE = 'Matt. 9:35–38'
EVENT_HARVEST_TEMPLATE = 'event/harvest-convention-2026-template.png'
EVENT_REGISTRATION_OPENS_AT = datetime(2000, 1, 1, tzinfo=timezone.utc)
EVENT_REGISTRATION_POSTER = 'event/general-convention-registration-opening.jpg'
_settings_lock = threading.RLock()
_initialize_lock = threading.Lock()
_transfer_lock = threading.Lock()
_record_locks = {}
_record_locks_guard = threading.Lock()
_print_dialog_lock = threading.Lock()
_active_print_jobs = set()
_transfer_progress = {}
_progress_lock = threading.Lock()


class CCMStorageError(RuntimeError):
    pass


def data_path(name=''):
    root = Path(app.config.get('DATA_DIR', DEFAULT_DATA)) if 'app' in globals() else DEFAULT_DATA
    root.mkdir(parents=True, exist_ok=True)
    return str(root / name)


def save_settings(settings):
    with _settings_lock:
        path = Path(data_path('settings.json'))
        temporary = path.with_suffix('.'+uuid.uuid4().hex+'.tmp')
        temporary.write_text(json.dumps(settings, indent=2), encoding='utf-8')
        os.replace(temporary, path)


def load_settings():
    with _settings_lock:
        path = Path(data_path('settings.json'))
        if not path.exists():
            settings = dict(secret_key=secrets.token_hex(32), laptop_id=uuid.uuid4().hex,
                            admin_password_hash='', website_url='https://iowod4tool.coresite.pro',
                            website_token='', hotspot_name='', port=5443)
            save_settings(settings)
        return json.loads(path.read_text(encoding='utf-8'))


app = Flask(__name__, static_folder=str(APP_ROOT/'static'), template_folder=str(APP_ROOT/'templates'))
app.config.update(DATA_DIR=str(DEFAULT_DATA), DATABASE=str(DEFAULT_DATA/'registration.db'),
                  SECRET_KEY=load_settings()['secret_key'], MAX_CONTENT_LENGTH=13*1024*1024,
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=True,
                  TRUSTED_HOSTS=['localhost', '127.0.0.1'], PERMANENT_SESSION_LIFETIME=timedelta(hours=4))


class LocalSessionInterface(SecureCookieSessionInterface):
    """Keep embedded loopback cookies separate from secure phone cookies."""
    def get_cookie_secure(self, application):
        return False if request.environ.get('iowo.desktop') else super().get_cookie_secure(application)

    def get_cookie_name(self, application):
        return 'iowo_workspace' if request.environ.get('iowo.desktop') else super().get_cookie_name(application)


app.session_interface = LocalSessionInterface()


def utc_now():
    return datetime.now(timezone.utc)


def utc_now_iso():
    return utc_now().isoformat()


def get_db():
    if '_database' not in g:
        db = g._database = sqlite3.connect(app.config['DATABASE'], timeout=15)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA busy_timeout=15000')
        db.execute('PRAGMA foreign_keys=ON')
    return g._database


@app.teardown_appcontext
def close_connection(exception):
    db = g.pop('_database', None)
    if db is not None:
        db.close()


def event_password_matches(value):
    saved = load_settings().get('admin_password_hash', '')
    return bool(saved and isinstance(value, str) and check_password_hash(saved, value))


def set_admin_password(password):
    if not isinstance(password, str) or not re.fullmatch(r'[A-Za-z]{6}', password):
        raise ValueError('Use exactly six letters (A-Z or a-z). Passwords are case-sensitive.')
    settings = load_settings()
    settings['admin_password_hash'] = generate_password_hash(password)
    settings['admin_password_policy'] = 'six-letters-v1'
    settings['secret_key'] = secrets.token_hex(32)
    save_settings(settings)
    app.secret_key = settings['secret_key']


def is_cache_developer():
    # Event configuration belongs exclusively to the online website.
    return False


@contextmanager
def record_lock(key):
    with _record_locks_guard:
        lock = _record_locks.setdefault(key, threading.RLock())
    with lock:
        yield


def require_laptop():
    if request.remote_addr not in ('127.0.0.1', '::1'):
        abort(403, 'Open this control on the laptop itself.')


def audit(action, ticket_key='', detail=''):
    get_db().execute('INSERT INTO offline_activity(occurred_at,action,ticket_key,station,detail) VALUES (?,?,?,?,?)',
                     (utc_now_iso(), action, ticket_key, request.remote_addr if request else 'laptop', detail[:1000]))


def initialize_storage():
    with _initialize_lock:
        db = get_db()
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('''CREATE TABLE IF NOT EXISTS sheet_accounts_cache (
            sheet_row INTEGER PRIMARY KEY, name TEXT, age TEXT, sex TEXT,
            church_address TEXT, position TEXT)''')
        db.commit()
        event_tables()
        exchange.initialize(db)
        db.executescript('''
            CREATE TABLE IF NOT EXISTS offline_sync_records (
                ticket_key TEXT PRIMARY KEY, baseline_json TEXT, remote_revision INTEGER,
                online_number INTEGER, origin TEXT NOT NULL DEFAULT 'offline',
                acknowledged_at TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS offline_conflicts (
                ticket_key TEXT PRIMARY KEY, event_key TEXT NOT NULL, local_json TEXT NOT NULL,
                remote_json TEXT NOT NULL, fields_json TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS offline_upload_operations (
                ticket_key TEXT NOT NULL, payload_hash TEXT NOT NULL, operation_id TEXT NOT NULL UNIQUE,
                payload_json TEXT NOT NULL, PRIMARY KEY(ticket_key,payload_hash));
            CREATE TABLE IF NOT EXISTS offline_sync_batches (
                key TEXT PRIMARY KEY, kind TEXT NOT NULL, event_key TEXT NOT NULL,
                payload_json TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS offline_activity (
                id INTEGER PRIMARY KEY, occurred_at TEXT NOT NULL, action TEXT NOT NULL,
                ticket_key TEXT NOT NULL DEFAULT '', station TEXT NOT NULL DEFAULT '',
                detail TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS offline_raffle_releases (
                ticket_key TEXT PRIMARY KEY, event_key TEXT NOT NULL,
                attendee_number INTEGER NOT NULL CHECK(attendee_number>0),
                quantity INTEGER NOT NULL CHECK(quantity IN (1,2,3)),
                released_at TEXT NOT NULL, station TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS offline_print_jobs (
                key TEXT PRIMARY KEY, event_id INTEGER NOT NULL, printer TEXT NOT NULL,
                state TEXT NOT NULL, items_json TEXT NOT NULL, created_at TEXT NOT NULL,
                message TEXT NOT NULL DEFAULT '', parent_key TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS offline_event_finance (
                event_key TEXT PRIMARY KEY, fee_cents INTEGER NOT NULL CHECK(fee_cents>=0),
                revision INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS offline_church_contributions (
                event_key TEXT NOT NULL, church_key TEXT NOT NULL, area TEXT NOT NULL,
                church TEXT NOT NULL, amount_cents INTEGER NOT NULL CHECK(amount_cents>=0),
                revision INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL,
                PRIMARY KEY(event_key,church_key));
            CREATE TABLE IF NOT EXISTS offline_finance_entries (
                key TEXT PRIMARY KEY, event_key TEXT NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('expense','other')),
                entry_date TEXT NOT NULL, label TEXT NOT NULL, person TEXT NOT NULL,
                amount_cents INTEGER NOT NULL CHECK(amount_cents>0),
                revision INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL, voided_at TEXT NOT NULL DEFAULT '');
            CREATE INDEX IF NOT EXISTS offline_finance_entries_event ON offline_finance_entries(event_key,kind);
        ''')

        db.commit()


@app.before_request
def local_request_checks():
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        origin = request.headers.get('Origin')
        if origin and origin != request.host_url.rstrip('/'):
            abort(403, 'Request must originate from this registration system.')
    if request.endpoint in ('event_preview','event_save','event_delete_event','activate_local_event','sync_link_event'):
        return jsonify(ok=False,error='Events are managed on the website. This laptop automatically uses its downloaded active event.'),403
    setup_check=app.config.get('REGISTRATION_SETUP_CHECK')
    if setup_check and request.endpoint=='event_details' and not setup_check():
        abort(409, 'The laptop administrator must finish the required Guided setup steps before accepting registrations.')


@app.after_request
def local_response_headers(response):
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'same-origin'
    if request.method == 'POST' and response.status_code < 400 and (request.endpoint or '').startswith('event_') and not getattr(g,'event_audit_handled',False):
        audit(request.endpoint, str(getattr(g,'event_audit_key','') or (request.view_args or {}).get('key', '')))
        get_db().commit()
    return response


@app.context_processor
def offline_context():
    return dict(offline=True, desktop=bool(request.environ.get('iowo.desktop')))


@app.get('/')
def welcome():
    return render_template('welcome.html', csrf=event_csrf(), active=event_current())


@app.get('/healthz')
def healthz():
    return jsonify(ok=True, application='IOWO Offline Registration', protocol=1)


# Existing website registration functions follow; ownership, review, IDs and
# manual print/release rules are deliberately retained.

@app.template_filter('ccm_expiration')
def ccm_expiration(value):
    try:
        return date.fromisoformat(value).strftime('%b %d, %Y')
    except (TypeError, ValueError):
        return 'Invalid date' if value else 'Not set'



def ccm_photo(upload):
    from PIL import Image, ImageOps, UnidentifiedImageError
    if not upload or not upload.filename:
        raise ValueError('Take or upload a worker photo.')
    raw = upload.read(12 * 1024 * 1024 + 1)
    if len(raw) > 12 * 1024 * 1024:
        raise ValueError('This photo is too large to upload. Choose it again so the browser can resize it, or take a new photo.')
    try:
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as photo:
                if photo.format not in ('JPEG', 'MPO', 'PNG', 'WEBP'):
                    raise ValueError('Choose a JPEG, PNG or WebP photo, or use Take photo.')
                if photo.width * photo.height > 80000000:
                    raise ValueError('Choose this photo again so the browser can resize it, or take a new photo.')
                photo.draft('RGB', (1400, 1400))
                photo = ImageOps.exif_transpose(photo)
                photo.thumbnail((1400, 1400))
                photo = photo.convert('RGB')
                out = io.BytesIO()
                photo.save(out, 'PNG', compress_level=3)
                return out.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombWarning, Image.DecompressionBombError):
        raise ValueError('The photo could not be read. Retake it or choose another image.') from None



def ccm_churches():
    # Select explicit public ministry fields, never credentials or birthdays.
    rows = get_db().execute("""SELECT name,age,sex,church_address FROM sheet_accounts_cache
        WHERE LOWER(TRIM(position))='pastor' AND TRIM(COALESCE(church_address,''))<>''
        ORDER BY age,church_address,name""").fetchall()
    return [{'key': uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(list(r))).hex, 'pastor': r['name'] or '', 'area': r['age'] or '',
             'church_id': r['sex'] or '', 'address': r['church_address'] or ''} for r in rows]



def event_tables():
    db = get_db()
    db.executescript('''
        CREATE TABLE IF NOT EXISTS registration_events (
            id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, name TEXT NOT NULL UNIQUE,
            kind TEXT NOT NULL, start_date TEXT NOT NULL, end_date TEXT NOT NULL,
            theme TEXT NOT NULL, scripture TEXT NOT NULL, background TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1, next_number INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE UNIQUE INDEX IF NOT EXISTS registration_one_active_event ON registration_events(active) WHERE active=1;
        CREATE TABLE IF NOT EXISTS event_attendees (
            key TEXT PRIMARY KEY, event_id INTEGER NOT NULL REFERENCES registration_events(id),
            number INTEGER, name TEXT NOT NULL, birthday TEXT NOT NULL, contact TEXT NOT NULL DEFAULT '',
            area TEXT NOT NULL, church TEXT NOT NULL, address TEXT NOT NULL, pastor TEXT NOT NULL,
            new_church INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            photo TEXT NOT NULL DEFAULT '', photo_drive_id TEXT NOT NULL DEFAULT '',
            complete INTEGER NOT NULL DEFAULT 0, paid INTEGER NOT NULL DEFAULT 0,
            printed INTEGER NOT NULL DEFAULT 0, released INTEGER NOT NULL DEFAULT 0,
            revision INTEGER NOT NULL DEFAULT 1, backed_up_revision INTEGER NOT NULL DEFAULT 0,
            sheet_row INTEGER, cloud_snapshot TEXT NOT NULL DEFAULT '', backup_error TEXT NOT NULL DEFAULT '',
            UNIQUE(event_id,number));
        CREATE TABLE IF NOT EXISTS event_request_limits (
            key TEXT PRIMARY KEY, started REAL NOT NULL, count INTEGER NOT NULL);
    ''')
    for table in ('registration_events','event_attendees'):
        if 'deleted_at' not in {r['name'] for r in db.execute(f'PRAGMA table_info({table})')}:
            try:
                db.execute(f"ALTER TABLE {table} ADD COLUMN deleted_at TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                if 'deleted_at' not in {r['name'] for r in db.execute(f'PRAGMA table_info({table})')}:
                    raise
    if 'id_design' not in {r['name'] for r in db.execute('PRAGMA table_info(registration_events)')}:
        try:
            db.execute("ALTER TABLE registration_events ADD COLUMN id_design TEXT NOT NULL DEFAULT 'classic'")
        except sqlite3.OperationalError:
            if 'id_design' not in {r['name'] for r in db.execute('PRAGMA table_info(registration_events)')}:
                raise
    for column in ('id_drive_id','id_backup_hash'):
        if column not in {r['name'] for r in db.execute('PRAGMA table_info(event_attendees)')}:
            try:
                db.execute(f"ALTER TABLE event_attendees ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                if column not in {r['name'] for r in db.execute('PRAGMA table_info(event_attendees)')}:
                    raise
    if 'physical_printed' not in {r['name'] for r in db.execute('PRAGMA table_info(event_attendees)')}:
        try:
            # Legacy printed marks also meant downloaded; require explicit confirmation.
            db.execute('ALTER TABLE event_attendees ADD COLUMN physical_printed INTEGER NOT NULL DEFAULT 0')
        except sqlite3.OperationalError:
            if 'physical_printed' not in {r['name'] for r in db.execute('PRAGMA table_info(event_attendees)')}:
                raise
    db.executescript('''
        CREATE TABLE IF NOT EXISTS event_deletion_queue (
            key TEXT PRIMARY KEY, event_id INTEGER NOT NULL, payload TEXT NOT NULL,
            backup_error TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS event_roster_versions (event_id INTEGER PRIMARY KEY, version INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS event_attendee_roster ON event_attendees(event_id,complete,deleted_at,number);
        CREATE TRIGGER IF NOT EXISTS event_roster_insert AFTER INSERT ON event_attendees BEGIN
            INSERT INTO event_roster_versions VALUES (NEW.event_id,1)
            ON CONFLICT(event_id) DO UPDATE SET version=version+1;
        END;
        CREATE TRIGGER IF NOT EXISTS event_roster_update AFTER UPDATE OF
            name,number,area,church,address,photo,complete,paid,printed,physical_printed,released,revision,deleted_at
            ON event_attendees BEGIN
            INSERT INTO event_roster_versions VALUES (NEW.event_id,1)
            ON CONFLICT(event_id) DO UPDATE SET version=version+1;
        END;
        CREATE TRIGGER IF NOT EXISTS event_roster_delete AFTER DELETE ON event_attendees BEGIN
            INSERT INTO event_roster_versions VALUES (OLD.event_id,1)
            ON CONFLICT(event_id) DO UPDATE SET version=version+1;
        END;
        CREATE TRIGGER IF NOT EXISTS event_roster_event AFTER UPDATE ON registration_events BEGIN
            INSERT INTO event_roster_versions VALUES (NEW.id,1)
            ON CONFLICT(event_id) DO UPDATE SET version=version+1;
        END;
        CREATE TRIGGER IF NOT EXISTS event_roster_cleanup AFTER DELETE ON event_deletion_queue BEGIN
            INSERT INTO event_roster_versions VALUES (OLD.event_id,1)
            ON CONFLICT(event_id) DO UPDATE SET version=version+1;
        END;
    ''')
    db.commit()



def event_admin():
    # This flag is set only by the password-authenticated loopback gateway.
    # A phone/header/query parameter cannot set WSGI environment entries.
    return bool(request.environ.get('iowo.desktop')) or session.get('event_admin_until', 0) > time.time()



def event_csrf():
    if not session.get('event_csrf'):
        session['event_csrf'] = secrets.token_urlsafe(32)
    return session['event_csrf']



def event_guard(admin=False, developer=False):
    if admin and not event_admin():
        abort(403)
    if developer and not is_cache_developer():
        abort(403)
    supplied = request.headers.get('X-CSRF-Token') or request.form.get('csrf_token', '')
    if not supplied or not hmac.compare_digest(supplied.encode(), session.get('event_csrf', '').encode()):
        abort(400, 'Reload Event Registration before trying again.')
    if request.content_length is not None and request.content_length > 13*1024*1024:
        abort(413, 'The picture is too large. Choose a picture smaller than 12 MB.')



def event_limit(label, maximum, seconds):
    import hashlib
    key = label + ':' + hashlib.sha256((request.remote_addr or '').encode()).hexdigest()
    now = time.time()
    db = get_db()
    db.execute('''INSERT INTO event_request_limits VALUES (?,?,1) ON CONFLICT(key) DO UPDATE SET
        count=CASE WHEN started<? THEN 1 ELSE count+1 END,
        started=CASE WHEN started<? THEN excluded.started ELSE started END''', (key,now,now-seconds,now-seconds))
    db.commit()
    if db.execute('SELECT count FROM event_request_limits WHERE key=?', (key,)).fetchone()[0] > maximum:
        abort(429, 'Too many attempts. Please try again later.')



def event_asset_path(filename):
    if not re.fullmatch(r'[a-f0-9]{64}\.png', filename or ''):
        abort(404)
    root = Path(data_path('event_assets'))
    root.mkdir(parents=True, exist_ok=True)
    return root / filename



def event_asset_write(body):
    import hashlib
    path = event_asset_path(hashlib.sha256(body).hexdigest() + '.png')
    if not path.exists():
        temporary = path.with_suffix('.' + uuid.uuid4().hex + '.tmp')
        try:
            with temporary.open('wb') as handle:
                handle.write(body)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return path.name



def event_current():
    return get_db().execute("SELECT * FROM registration_events WHERE active=1 AND deleted_at='' ").fetchone()



def event_background_path(event):
    """Use the saved artwork, with a recoverable fallback for the bundled design."""
    path = event_asset_path(event['background']) if event.get('background') else None
    if path and path.is_file():
        return path
    if event.get('id_design') == 'harvest_2026':
        bundled = Path(app.static_folder) / EVENT_HARVEST_TEMPLATE
        if bundled.is_file():
            return bundled
    raise CCMStorageError('The ID artwork for this event is missing. Open Admin > Event & backup > '
                          'Edit event / ID design, then upload the finished ID template picture and save. '
                          'Registration details and camera capture can still be completed.')



def event_attendee(key, admin=False, include_deleted=False):
    if not re.fullmatch(r'[a-f0-9]{32}', key or ''):
        abort(404)
    if not event_admin() and (admin or key != session.get('event_registration_key')):
        abort(403)
    row = get_db().execute('SELECT * FROM event_attendees WHERE key=?', (key,)).fetchone()
    if not row or (row['deleted_at'] and not include_deleted):
        abort(404)
    return dict(row)



def event_render_id(event, attendee=None, photo=None, background=None, temporary=False, review=False):
    """Fill a ready-made template or render the original event layout."""
    from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter
    from reportlab.graphics.barcode.qrencoder import QRCode, QRErrorCorrectLevel
    width, height = 1000, 1500
    ready_made = event.get('id_design', 'classic') in ('harvest_2026', 'ready_made')
    if background is None and (event.get('background') or ready_made):
        background = event_background_path(event).read_bytes()
    if background:
        with Image.open(io.BytesIO(background)) as source:
            card = ImageOps.fit(source.convert('RGB'), (width,height)).convert('RGBA')
    else:
        card = Image.new('RGBA', (width,height), '#16284e' if review and ready_made else '#f1e8d3')
    font_path = str(Path(app.static_folder) / 'ccm' / 'Tinos-Bold.ttf')

    def layout(value, box, initial, minimum, limit, font_file=font_path):
        available = box[2]-box[0]-20
        for size in range(initial, minimum-1, -1):
            font = ImageFont.truetype(font_file,size)
            lines = []
            for paragraph in str(value).splitlines() or ['']:
                line = ''
                for word in paragraph.split():
                    pieces = [word]
                    if font.getlength(word)>available:
                        pieces, piece = [], ''
                        for char in word:
                            if piece and font.getlength(piece+char)>available:
                                pieces.append(piece)
                                piece = ''
                            piece += char
                        pieces.append(piece)
                    for piece in pieces:
                        candidate = (line+' '+piece).strip()
                        if line and font.getlength(candidate) > available:
                            lines.append(line)
                            line = piece
                        else:
                            line = candidate
                if line:
                    lines.append(line)
            bounds = [font.getbbox(line,stroke_width=2) for line in lines]
            heights = [b[3]-b[1] for b in bounds]
            gap = max(4,round(size*.12))
            total = sum(heights)+max(0,len(lines)-1)*gap
            if lines and len(lines) <= limit and total <= box[3]-box[1]-16:
                return font,lines,bounds,heights,gap,total
        raise ValueError('Text is too long to print readably: '+str(value)[:65]+'. Shorten it or add suitable line breaks.')

    def text(value, box, initial, minimum=20, limit=2, color='#071e48', theme=False, glow=True, font_file=None):
        nonlocal card
        font,lines,bounds,heights,gap,total = layout(value,box,initial,minimum,limit,font_file or font_path)
        if glow:
            backing = Image.new('L',card.size,0)
            ImageDraw.Draw(backing).rounded_rectangle(box,radius=18,fill=145)
            backing = backing.filter(ImageFilter.GaussianBlur(13))
            white = Image.new('RGBA',card.size,'white')
            white.putalpha(backing)
            card = Image.alpha_composite(card,white)
        positions, y = [],box[1]+(box[3]-box[1]-total)/2
        mask = Image.new('L',card.size,0)
        for line,bound,line_height in zip(lines,bounds,heights):
            position = ((box[0]+box[2]-(bound[2]-bound[0]))/2-bound[0],y-bound[1])
            ImageDraw.Draw(mask).text(position,line,font=font,fill=245,stroke_width=4,stroke_fill=245)
            positions.append(position)
            y += line_height+gap
        if glow:
            white = Image.new('RGBA',card.size,'white')
            white.putalpha(mask.filter(ImageFilter.GaussianBlur(5)))
            card = Image.alpha_composite(card,white)
        draw = ImageDraw.Draw(card)
        for index,(line,position) in enumerate(zip(lines,positions)):
            fill = '#740b12' if theme and index == len(lines)-1 else color
            draw.text(position,line,font=font,fill=fill,stroke_width=2 if theme else 0,stroke_fill='#d5a43c')

    if not ready_made:
        # A lightly frosted, translucent panel keeps the uploaded background visible.
        panel_box = (38,28,962,638)
        frosted = card.crop(panel_box).filter(ImageFilter.GaussianBlur(7))
        frosted = Image.alpha_composite(frosted,Image.new('RGBA',frosted.size,(255,255,255,100)))
        panel_mask = Image.new('L',frosted.size,0)
        ImageDraw.Draw(panel_mask).rounded_rectangle((0,0,frosted.width-1,frosted.height-1),radius=28,fill=255)
        card.paste(frosted,panel_box[:2],panel_mask)
        border = Image.new('RGBA',card.size)
        ImageDraw.Draw(border).rounded_rectangle((38,28,961,637),radius=28,outline=(255,255,255,175),width=2)
        card = Image.alpha_composite(card,border)
        organization = 'INTERNATIONAL ONE WAY\nOUTREACH · DISTRICT 4'
        organization_layout = layout(organization,(0,0,752,118),52,40,2)
        organization_height = organization_layout[-1]
        organization_width = max(bound[2]-bound[0] for bound in organization_layout[2])
        with Image.open(Path(app.static_folder)/'img'/'logo.png') as original:
            logo = original.convert('RGBA')
            logo = logo.crop(logo.getbbox())
            logo.thumbnail((organization_height,organization_height),Image.Resampling.LANCZOS)
            # Center the actual logo and lettering together, keeping a 14px visual gap.
            logo_x = round((width-logo.width-14-organization_width)/2)
            organization_x = logo_x+logo.width+14
            organization_box = (organization_x-10,48,organization_x+organization_width+10,166)
            card.alpha_composite(logo,(logo_x,round((organization_box[1]+organization_box[3]-logo.height)/2)))
        text(organization,organization_box,52,40,2,glow=False)
        year = date.fromisoformat(event['start_date']).year
        title = ('General Convention' if event['kind']=='District Convention' else 'Youth Convention')+' '+str(year)
        text(title,(90,166,910,254),72,36,1,color='#740b12',glow=False,
             font_file=str(Path(app.static_folder)/'fonts'/'Kalam-Regular.ttf'))
        text('THEME',(365,254,635,294),28,20,1,color='#740b12',glow=False)
        text(event['theme'],(60,294,940,532),96,30,5,theme=True,glow=False)
        text(event['scripture'],(80,538,920,630),42,22,3,glow=False)
    draw = ImageDraw.Draw(card)
    portrait_box = (329,624,671,921) if ready_made else (306,654,694,1037)
    portrait_size = (portrait_box[2]-portrait_box[0],portrait_box[3]-portrait_box[1])
    if not ready_made:
        draw.rounded_rectangle((300,648,700,1043),radius=24,fill='#fffdf8',outline='#c99b2c',width=5)
    if photo:
        with Image.open(io.BytesIO(photo)) as source:
            portrait = ImageOps.fit(ImageOps.exif_transpose(source).convert('RGB'),portrait_size,
                                    centering=(.5,1) if ready_made else (.5,.4))
        mask = Image.new('L',portrait.size,0)
        ImageDraw.Draw(mask).rounded_rectangle((0,0,portrait.width-1,portrait.height-1),radius=34 if ready_made else 18,fill=255)
        card.paste(portrait,portrait_box[:2],mask)
    elif ready_made:
        draw.ellipse((443,675,557,789),fill='#d8c4bb')
        draw.rounded_rectangle((386,801,614,893),radius=45,fill='#d8c4bb')
    else:
        draw.ellipse((420,726,580,886),fill='#b9c3ce')
        draw.rounded_rectangle((354,899,646,1020),radius=55,fill='#b9c3ce')
    attendee = attendee or {'name':'SAMPLE ATTENDEE','area':'4','church':'Sample Church','key':'0'*32}
    if ready_made:
        text(attendee['name'],(130,940,870,1018),62,25,2,color='white',glow=False)
        text('AREA '+attendee['area'],(380,1025,620,1067),37,22,1,color='#740b12',glow=False)
        text(attendee['church'],(125,1069,875,1121),42,20,2,color='white',glow=False)
    else:
        text(attendee['name'],(45,1055,955,1140),65,25,2)
        text('Area '+attendee['area'],(180,1152,820,1197),37,22,1)
        text(attendee['church'],(80,1204,920,1270),39,22,2)
    if not review:
        qr = QRCode(None,QRErrorCorrectLevel.M)
        qr.addData(CCM_BASE_URL.rsplit('/ccm',1)[0]+'/event-registration/ticket/'+attendee['key'])
        qr.make()
        qr_size = 324 if ready_made else 200
        scale = max(1,qr_size//(qr.moduleCount+8))
        qr_image = Image.new('RGB',((qr.moduleCount+8)*scale,)*2,'white')
        qdraw = ImageDraw.Draw(qr_image)
        for y,row in enumerate(qr.modules):
            for x,dark in enumerate(row):
                if dark:
                    qdraw.rectangle(((x+4)*scale,(y+4)*scale,(x+5)*scale-1,(y+5)*scale-1),fill='black')
        if ready_made:
            # Fill the template's QR panel, including its four-module quiet zone.
            # Nearest-neighbor keeps the enlarged modules pure black and white.
            qr_image = qr_image.resize((qr_size,qr_size),Image.Resampling.NEAREST)
        qr_y = 1140+(324-qr_image.height)//2 if ready_made else 1290+(200-qr_image.height)//2
        card.paste(qr_image,((width-qr_image.width)//2,qr_y))
    if temporary:
        # Keep the portrait, name and QR unobstructed. Printable originals never use this banner.
        draw = ImageDraw.Draw(card)
        draw.rounded_rectangle((40,760,280,900),radius=12,fill='#fff0c4',outline='#9a5700',width=3)
        draw.multiline_text((160,830),'TEMPORARY\nID',font=ImageFont.truetype(font_path,34),
                            anchor='mm',align='center',fill='#773c00')
    if review:
        # Baked into the pixels, so hiding webpage elements cannot remove the
        # watermark or reveal a QR. Attendee previews never generate a QR code.
        qr_box = (345,1180,655,1415) if ready_made else (390,1300,610,1480)
        text('PREVIEW ONLY\nNOT VALID\nFOR ENTRY',qr_box,32,22,3,color='#742334',glow=False)
        watermark = Image.new('RGBA',card.size)
        watermark_draw = ImageDraw.Draw(watermark)
        watermark_font = ImageFont.truetype(str(Path(app.static_folder)/'fonts'/'NotoSans-Bold.ttf'),64)
        for y in range(-200,height+200,240):
            for x in range(-300,width+300,650):
                watermark_draw.text((x,y),'PREVIEW ONLY',font=watermark_font,
                                    fill=(255,255,255,115),stroke_width=2,stroke_fill=(8,24,50,65))
        card = Image.alpha_composite(card,watermark.rotate(32,resample=Image.Resampling.BICUBIC))
        banner = ImageDraw.Draw(card)
        banner.rectangle((0,0,width,54),fill='#10254e')
        banner.text((width//2,27),'PREVIEW ONLY - NOT VALID FOR ENTRY',
                    font=ImageFont.truetype(font_path,27),fill='white',anchor='mm')
        card = card.resize((600,900),Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    card.convert('RGB').save(buffer,'PNG',dpi=(96,96) if review else
                            (width*25.4/EVENT_PRINT_WIDTH_MM,height*25.4/EVENT_PRINT_HEIGHT_MM),compress_level=3)
    return buffer.getvalue()



def event_form_config():
    event_id = request.form.get('event_id','')
    old = get_db().execute("SELECT * FROM registration_events WHERE id=? AND deleted_at=''",(event_id,)).fetchone() if event_id else None
    if event_id and not old:
        abort(404)
    config = dict(old) if old else {}
    upload = request.files.get('background')
    has_upload = bool(upload and upload.filename)
    # Cached original forms retain their renderer. The current form explicitly
    # uses a finished template; its theme/reference fields are event metadata.
    legacy_form = 'theme' in request.form or 'scripture' in request.form
    design = request.form.get('id_design',config.get('id_design','classic') if legacy_form else 'ready_made')
    if design not in ('classic','harvest_2026','ready_made'):
        raise ValueError('Choose an available ID design.')
    if design == 'ready_made' and not has_upload and config.get('id_design') == 'harvest_2026':
        design = 'harvest_2026'
    kind = request.form.get('kind','')
    if kind not in EVENT_TYPES:
        raise ValueError('Choose District Convention or Youth Convention.')
    try:
        start = date.fromisoformat(request.form.get('start_date',''))
        end = date.fromisoformat(request.form.get('end_date',''))
        if end < start:
            raise ValueError
    except ValueError:
        raise ValueError('Choose valid event dates; the end must be on or after the start.') from None
    if design == 'harvest_2026':
        defaults = {'theme':EVENT_HARVEST_THEME,'scripture':EVENT_HARVEST_SCRIPTURE}
    else:
        defaults = config if not has_upload else {}
    theme,scripture = (request.form.get(field,defaults.get(field,'')).strip() for field in ('theme','scripture'))
    if not theme or not scripture or len(theme)>600 or len(scripture)>500:
        raise ValueError('Enter a theme (up to 600 characters) and Bible verse/reference (up to 500 characters).')
    if request.form.get('id_design') == 'harvest_2026' and (kind != 'District Convention' or start.year != 2026 or
                                    theme != EVENT_HARVEST_THEME or scripture != EVENT_HARVEST_SCRIPTURE):
        raise ValueError('The Harvest template is for General Convention 2026, “The Urgent Call For The Great Harvest”, Matt. 9:35–38. Upload an updated template to use different event text.')
    config.update(kind=kind,name=kind+' '+str(start.year),start_date=start.isoformat(),end_date=end.isoformat(),
                  theme=theme,scripture=scripture,id_design=design)
    if old and old['name']!=config['name'] and get_db().execute('SELECT 1 FROM event_attendees WHERE event_id=?',(old['id'],)).fetchone():
        raise ValueError('An event with registrations must keep its original event type and year.')
    if design == 'harvest_2026':
        background = (Path(app.static_folder) / EVENT_HARVEST_TEMPLATE).read_bytes()
    else:
        background = ccm_photo(upload) if has_upload else None
        # Different layouts cannot reuse artwork with incompatible field positions.
        if not background and old and old['id_design'] != design:
            raise ValueError('Upload a finished ID template picture with blank attendee spaces.')
    if design == 'classic':
        # The downloadable template already has all event lettering and frames.
        # Reject it as an original-layout background, including a saved upload.
        artwork = background
        if artwork is None and config.get('background'):
            saved = event_asset_path(config['background'])
            if saved.is_file():
                artwork = saved.read_bytes()
        if artwork:
            from PIL import Image, ImageOps
            with Image.open(io.BytesIO(artwork)) as uploaded, \
                 Image.open(Path(app.static_folder) / EVENT_HARVEST_TEMPLATE) as bundled:
                expected = ImageOps.exif_transpose(bundled).convert('RGB')
                expected.thumbnail(uploaded.size)
                if expected.size == uploaded.size and expected.tobytes() == uploaded.convert('RGB').tobytes():
                    raise ValueError('This picture is the ready-made Harvest template. Reload the event editor '
                                     'and upload it as the ID template picture to align the attendee fields '
                                     'without duplicating event text.')
    if not background and not config.get('background'):
        raise ValueError('Upload the finished ID template picture for this event.')
    if design == 'ready_made' and background:
        from PIL import Image
        with Image.open(io.BytesIO(background)) as artwork:
            if abs(artwork.width / artwork.height - 2/3) > .025:
                raise ValueError('Use a portrait template with a 2:3 width-to-height ratio and the same field positions as the Harvest template.')
    return config,background



def event_directory():
    # A missing church name must use New church; never print an address as its name.
    areas = [r[0] for r in get_db().execute("SELECT DISTINCT TRIM(age) FROM sheet_accounts_cache WHERE TRIM(COALESCE(age,''))<>''")]
    areas = sorted((area for area in areas if not (area.isdigit() and int(area)==0)),
                   key=lambda v:(not v.isdigit(),int(v) if v.isdigit() else v.casefold()))
    overseers = {}
    for row in get_db().execute("""SELECT name,TRIM(age) area,church_address FROM sheet_accounts_cache
            WHERE LOWER(TRIM(position))='area overseer' ORDER BY sheet_row"""):
        overseers.setdefault(row['area'],row)
    churches = []
    for area in areas:
        leader = overseers.get(area)
        churches.append(dict(key='area-overseer:'+area,area=area,church_id='Area Overseer',role='area_overseer',
                             address=(leader['church_address'] or '') if leader else '',pastor=(leader['name'] or '') if leader else ''))
    churches.extend(church for church in ccm_churches() if church['church_id'].strip() and church['area'] in areas)
    return churches, areas



def event_registration_name(name, area, church, minister=False):
    """Use one Ptr. title for declared ministers and matching pastor/overseer Accounts."""
    def without_title(value):
        return re.sub(r'^(?:(?:ptr\.|rev\.)\s*|(?:ptr|pastor|rev|reverend)\s+)+','', ' '.join(value.split()),flags=re.I).strip()

    name = ' '.join(name.split())
    base = without_title(name)
    if not base:
        raise ValueError('Enter your full name after the title.')
    has_title = base != name
    known_minister = any(without_title(row['name'] or '').casefold()==base.casefold()
                         and (row['sex'] or '').strip().casefold()==church.casefold()
        for row in get_db().execute("""SELECT name,sex FROM sheet_accounts_cache WHERE TRIM(age)=?
            AND LOWER(TRIM(position)) IN ('pastor','area overseer')""",(area,)))
    result = 'Ptr. '+base if minister or has_title or known_minister else name
    if len(result)>150:
        raise ValueError('Your full name, including Ptr., must be at most 150 characters.')
    return result



@app.get('/event-registration')
def event_registration():
    event_tables()
    tab = request.args.get('tab','registration')
    if tab not in ('registration','attendees','admin'):
        tab = 'registration'
    developer, admin = is_cache_developer(), event_admin()
    active = event_current()
    events = [dict(r) for r in get_db().execute("SELECT * FROM registration_events WHERE deleted_at='' ORDER BY id DESC")] if admin or developer else []
    chosen = active
    # Query strings cannot switch the registration desk to a different event.
    attendees = [dict(r) for r in get_db().execute("SELECT * FROM event_attendees WHERE event_id=? AND complete=1 AND deleted_at='' ORDER BY created_at,key",
                 (chosen['id'],))] if chosen and (tab=='attendees' or tab=='admin' and admin) else []
    registered_count = get_db().execute("SELECT COUNT(*) FROM event_attendees WHERE event_id=? AND complete=1 AND deleted_at=''",
                                      (chosen['id'],)).fetchone()[0] if chosen else 0
    meal_sessions, meal_totals = [], []
    churches, areas = event_directory() if tab == 'registration' and active else ([], [])
    if active and session.get('event_form_event_key')!=active['key']:
        legacy_same_event = not session.get('event_form_event_key') and session.get('event_form_event_id')==active['id']
        if not legacy_same_event:
            session.pop('event_form_key',None)
            session.pop('event_registration_key',None)
        session['event_form_event_id'] = active['id']
        session['event_form_event_key'] = active['key']
    if request.args.get('new') == '1':
        session.pop('event_registration_key', None)
        session.pop('event_form_key', None)
    if not session.get('event_form_key'):
        session['event_form_key'] = uuid.uuid4().hex
    draft = None
    if session.get('event_registration_key') and active:
        row = get_db().execute("SELECT * FROM event_attendees WHERE key=? AND event_id=? AND deleted_at=''",
                              (session['event_registration_key'], active['id'])).fetchone()
        draft = dict(row) if row else None
        if not row:
            session.pop('event_registration_key',None)
            session['event_form_key'] = uuid.uuid4().hex
    return render_template('event_registration.html', view='main', tab=tab, active=dict(active) if active else None,
        event=dict(chosen) if chosen else None, events=events, attendees=attendees, admin=admin, developer=developer,
        csrf=event_csrf(), churches=churches, areas=areas, draft=draft, form_key=session['event_form_key'],
        today=utc_now().astimezone(PH_TZ or timezone(timedelta(hours=8))).date().isoformat(), event_types=EVENT_TYPES,
        meal_sessions=meal_sessions,meal_totals=meal_totals,
        registered_count=registered_count,website_connected=bool(load_settings().get('website_token')),
        completed_count=sum(bool(p['paid'] and p['physical_printed'] and p['released']) for p in attendees),
        pending_deletions=0,
        registration_preview=bool(active and tab=='registration' and utc_now()<EVENT_REGISTRATION_OPENS_AT
                                  and (admin or developer)),
        opening_at=EVENT_REGISTRATION_OPENS_AT.isoformat())



@app.get('/event-registration/progress')
def event_progress():
    """O(1) version check; roster data is returned only after a change."""
    admin = request.args.get('admin') == '1'
    if admin and not event_admin():
        return jsonify(ok=False,error='Unlock Admin again to resume updates.'),403
    db = get_db()
    # One SQLite read snapshot ties the version to the exact returned roster.
    db.execute('BEGIN')
    try:
        event = event_current()
        event_id = event['id'] if event else None
        version = db.execute('SELECT version FROM event_roster_versions WHERE event_id=?',(event_id,)).fetchone()
        cursor = (event['key'] if event else 'none')+':'+str(version[0] if version else 0)
        changed = request.args.get('cursor') != cursor
        result = dict(ok=True,changed=changed,cursor=cursor,event_id=event_id)
        if changed:
            fields = 'key,number,name,area,church,address,photo,paid,printed,physical_printed,released,revision,created_at' if admin else 'number,name,area,church,created_at'
            people = [dict(row) for row in db.execute(f'''SELECT {fields} FROM event_attendees
                WHERE event_id=? AND complete=1 AND deleted_at='' ORDER BY created_at,key''',(event_id,))]
            result.update(count=len(people))
            if admin:
                for person in people:
                    person.update(status_url=url_for('event_status',key=person['key']),
                        delete_url=url_for('event_delete_attendee',key=person['key']),
                        details_url=url_for('event_delegate_details',key=person['key']),
                        photo_url=url_for('event_image',key=person['key'],side='photo'),
                        print_url=url_for('event_print',key=person['key']),
                        release_url=url_for('event_release',key=person['key']))
                    person.pop('photo')
                result['pending_deletions'] = 0
            if request.args.get('list') == '1' or admin:
                result['attendees'] = people
        return jsonify(result)
    finally:
        db.rollback()



@app.post('/event-registration/admin/login')
def event_login():
    event_guard()
    event_tables()
    event_limit('login',10,600)
    if event_password_matches(request.form.get('password','')):
        session['event_admin_until'] = time.time()+4*3600
        session['event_csrf'] = secrets.token_urlsafe(32)
    else:
        flash('Incorrect local admin password. Set your password in the laptop launcher on first use.','error')
    return redirect(url_for('event_registration',tab='admin'))



@app.post('/event-registration/admin/logout')
def event_logout():
    event_guard(admin=True)
    session.pop('event_admin_until',None)
    session.pop('event_csrf',None)
    return redirect(url_for('event_registration',tab='admin'))



@app.post('/event-registration/admin/event/preview')
def event_preview():
    event_guard(developer=True)
    event_tables()
    try:
        config,background = event_form_config()
        return send_file(io.BytesIO(event_render_id(config,background=background)),mimetype='image/png')
    except (ValueError,CCMStorageError) as exc:
        return jsonify(ok=False,error=str(exc)),400



@app.post('/event-registration/admin/event/save')
def event_save():
    event_guard(developer=True)
    event_tables()
    try:
        config,background = event_form_config()
        event_render_id(config,background=background)
        if background:
            config['background'] = event_asset_write(background)
        now = utc_now_iso()
        db = get_db()
        db.execute('BEGIN IMMEDIATE')
        try:
            if config.get('id'):
                changed = db.execute('''UPDATE registration_events SET name=?,kind=?,start_date=?,end_date=?,theme=?,scripture=?,background=?,id_design=?,updated_at=?
                              WHERE id=? AND deleted_at='' ''',tuple(config[f] for f in ('name','kind','start_date','end_date','theme','scripture','background','id_design'))+(now,config['id']))
                if not changed.rowcount:
                    raise ValueError('This event was deleted. Reload the admin page.')
            else:
                db.execute('UPDATE registration_events SET active=0 WHERE active=1')
                db.execute('''INSERT INTO registration_events
                    (key,name,kind,start_date,end_date,theme,scripture,background,id_design,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                    (uuid.uuid4().hex,)+tuple(config[f] for f in ('name','kind','start_date','end_date','theme','scripture','background','id_design'))+(now,now))
            db.commit()
        except Exception:
            db.rollback()
            raise
        return jsonify(ok=True,redirect=url_for('event_registration',tab='admin'))
    except sqlite3.IntegrityError:
        return jsonify(ok=False,error='An event with that type and year already exists. Edit that event instead.'),400
    except (ValueError,CCMStorageError) as exc:
        return jsonify(ok=False,error=str(exc)),400



@app.get('/event-registration/background/<int:event_id>.png')
def event_background(event_id):
    event_tables()
    row = get_db().execute('SELECT * FROM registration_events WHERE id=?',(event_id,)).fetchone()
    if not row or row['deleted_at'] or not (row['active'] or event_admin() or is_cache_developer()):
        abort(404)
    try:
        artwork = event_background_path(dict(row))
    except CCMStorageError:
        abort(404)
    return send_file(artwork,mimetype='image/png')



@app.post('/event-registration/details')
def event_details():
    event_guard()
    event_tables()
    event_limit('registration',600,3600)
    active = event_current()
    if not active or str(active['id'])!=request.form.get('event_id') or active['key']!=request.form.get('event_key'):
        return jsonify(ok=False,error='The active event changed. Reload the page before registering.'),409
    key = request.form.get('form_key','')
    if not re.fullmatch(r'[a-f0-9]{32}',key) or key!=session.get('event_form_key'):
        abort(400)
    try:
        def field(name,limit,optional=False):
            value = ' '.join(request.form.get(name,'').split())
            if (not value and not optional) or len(value)>limit:
                raise ValueError('Enter a valid '+name.replace('_',' ')+'.')
            return value
        name,contact = field('name',150),field('contact',60,True)
        try:
            birthday = date.fromisoformat(request.form.get('birthday',''))
            today = utc_now().astimezone(PH_TZ or timezone(timedelta(hours=8))).date()
            if birthday<date(1900,1,1) or birthday>today:
                raise ValueError
        except ValueError:
            raise ValueError('Enter a valid birthday that is not in the future.') from None
        churches,areas = event_directory()
        area = field('area',30)
        if area not in areas:
            raise ValueError('Choose an area from the district records.')
        new = request.form.get('new_church')=='1'
        area_overseer = False
        if new:
            church,address,pastor = field('church',200),field('address',300),field('pastor',150)
        else:
            selected = next((c for c in churches if c['key']==request.form.get('church_key') and c['area']==area),None)
            if not selected:
                raise ValueError('Choose a church or check New church.')
            church,address,pastor = selected['church_id'],selected['address'],selected['pastor']
            area_overseer = selected.get('role') == 'area_overseer'
        name = event_registration_name(name,area,church,request.form.get('minister')=='1' or area_overseer)
        # Validate printable text independently of artwork availability. A missing
        # background must not prevent saving details and reaching camera capture.
        event_render_id(dict(active),dict(name=name,area=area,church=church,key=key),background=b'')
        now = utc_now_iso()
        db = get_db()
        db.execute('BEGIN IMMEDIATE')
        try:
            current_event = db.execute('SELECT id FROM registration_events WHERE active=1').fetchone()
            if not current_event or current_event['id']!=active['id']:
                raise ValueError('The active event changed. Reload the registration page.')
            old = db.execute('SELECT * FROM event_attendees WHERE key=?',(key,)).fetchone()
            if old and (old['event_id']!=active['id'] or old['deleted_at']):
                raise ValueError('Reload the registration form for the current event.')
            if not old:
                db.execute('''INSERT INTO event_attendees
                    (key,event_id,name,birthday,contact,area,church,address,pastor,new_church,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (key,active['id'],name,birthday.isoformat(),contact,area,church,address,pastor,int(new),now,now))
            elif not old['complete']:
                db.execute('''UPDATE event_attendees SET name=?,birthday=?,contact=?,area=?,church=?,address=?,pastor=?,new_church=?,updated_at=?,revision=revision+1
                              WHERE key=?''',(name,birthday.isoformat(),contact,area,church,address,pastor,int(new),now,key))
            db.commit()
        except Exception:
            db.rollback()
            raise
        session['event_registration_key'] = key
        saved = db.execute('SELECT photo,complete FROM event_attendees WHERE key=?',(key,)).fetchone()
        return jsonify(ok=True,redirect=url_for('event_review_page' if saved['photo'] and not saved['complete'] else 'event_photo_page',key=key))
    except (ValueError,CCMStorageError) as exc:
        return jsonify(ok=False,error=str(exc)),400



@app.get('/event-registration/photo/<key>')
def event_photo_page(key):
    event_tables()
    attendee = event_attendee(key)
    event = dict(get_db().execute('SELECT * FROM registration_events WHERE id=?',(attendee['event_id'],)).fetchone())
    return render_template('event_registration.html',view='complete' if attendee['complete'] else 'photo',
                           attendee=attendee,event=event,csrf=event_csrf(),tab='registration',admin=event_admin(),developer=False)



@app.post('/event-registration/photo/<key>')
def event_photo_save(key):
    event_guard()
    event_tables()
    attendee = event_attendee(key)
    if attendee['complete']:
        return jsonify(ok=True,redirect=url_for('event_photo_page',key=key))
    if request.form.get('camera_capture')!='1':
        return jsonify(ok=False,error='Take your picture using the registration camera.'),400
    try:
        photo = ccm_photo(request.files.get('photo'))
        filename = event_asset_write(photo)
        db = get_db()
        db.execute('BEGIN IMMEDIATE')
        try:
            active = db.execute('SELECT * FROM registration_events WHERE active=1').fetchone()
            if not active or active['id']!=attendee['event_id']:
                raise ValueError('Registration for this event is no longer active. Your details are still saved locally.')
            current = db.execute('SELECT complete,deleted_at FROM event_attendees WHERE key=?',(key,)).fetchone()
            if not current or current['deleted_at']:
                raise ValueError('This registration was deleted. Open a new registration form.')
            if not current['complete']:
                db.execute('UPDATE event_attendees SET photo=?,updated_at=?,revision=revision+1 WHERE key=?',
                           (filename,utc_now_iso(),key))
            db.commit()
        except Exception:
            db.rollback()
            raise
        return jsonify(ok=True,redirect=url_for('event_review_page',key=key))
    except (ValueError,CCMStorageError) as exc:
        return jsonify(ok=False,error=str(exc)),400



@app.get('/event-registration/review/<key>')
def event_review_page(key):
    event_tables()
    attendee = event_attendee(key)
    if attendee['complete'] or not attendee['photo']:
        return redirect(url_for('event_photo_page',key=key))
    event = dict(get_db().execute('SELECT * FROM registration_events WHERE id=?',(attendee['event_id'],)).fetchone())
    return render_template('event_registration.html',view='review',attendee=attendee,event=event,
                           csrf=event_csrf(),tab='registration',admin=event_admin(),developer=False)



@app.post('/event-registration/review/<key>')
def event_confirm_registration(key):
    event_guard()
    event_tables()
    if key != session.get('event_registration_key'):
        abort(403)
    attendee = event_attendee(key)
    if attendee['complete']:
        return jsonify(ok=True,redirect=url_for('event_photo_page',key=key))
    db = get_db()
    try:
        db.execute('BEGIN IMMEDIATE')
        active = event_current()
        current = db.execute('SELECT * FROM event_attendees WHERE key=?',(key,)).fetchone()
        if not current or current['deleted_at']:
            raise ValueError('This registration was deleted. Open a new registration form.')
        if current['complete']:
            db.commit()
            return jsonify(ok=True,redirect=url_for('event_photo_page',key=key))
        if not active or active['id'] != current['event_id']:
            raise ValueError('Registration for this event is no longer active. Your details and photo are still saved locally.')
        if not current['photo']:
            raise ValueError('Take your ID photo before confirming registration.')
        if current['revision'] != request.form.get('revision',type=int):
            raise ValueError('Your details or photo changed. Reload this review before confirming registration.')
        if not current['complete']:
            db.execute('UPDATE registration_events SET next_number=next_number+1 WHERE id=?',(active['id'],))
            db.execute('UPDATE event_attendees SET number=?,complete=1,updated_at=?,revision=revision+1 WHERE key=?',
                       (active['next_number'],utc_now_iso(),key))
        db.commit()
        return jsonify(ok=True,redirect=url_for('event_photo_page',key=key))
    except ValueError as exc:
        db.rollback()
        return jsonify(ok=False,error=str(exc)),400
    except Exception:
        db.rollback()
        raise



@app.post('/event-registration/cancel/<key>')
def event_cancel_registration(key):
    event_guard()
    event_tables()
    if key != session.get('event_registration_key'):
        abort(403)
    event_attendee(key)
    if request.form.get('confirm') != 'yes':
        return jsonify(ok=False,error='Confirm before cancelling this registration.'),400
    changed = get_db().execute("DELETE FROM event_attendees WHERE key=? AND complete=0 AND deleted_at=''",(key,))
    get_db().commit()
    if not changed.rowcount:
        return jsonify(ok=False,error='This registration is already complete. Ask an administrator if it needs to be deleted.'),409
    for field in ('event_registration_key','event_form_key','event_form_event_id','event_form_event_key'):
        session.pop(field,None)
    return jsonify(ok=True,redirect=url_for('event_registration',new=1))



@app.get('/event-registration/image/<key>/<side>.png')
def event_image(key,side):
    event_tables()
    attendee = event_attendee(key,admin=side in ('id','shared'))
    if not attendee['complete'] and (side not in ('photo','review') or not attendee['photo']):
        abort(404)
    photo = event_asset_path(attendee['photo']).read_bytes()
    if side=='photo':
        body = photo
    elif side in ('id','shared','review'):
        event = dict(get_db().execute('SELECT * FROM registration_events WHERE id=?',(attendee['event_id'],)).fetchone())
        try:
            if side == 'review':
                try:
                    background = event_background_path(event).read_bytes()
                except CCMStorageError:
                    background = b''  # A missing template must not block attendee review.
                body = event_render_id(event,attendee,photo,background=background,review=True)
            else:
                body = event_render_id(event,attendee,photo,temporary=side=='shared' and not attendee['physical_printed'])
        except CCMStorageError as exc:
            return jsonify(ok=False,error=str(exc)),503
    else:
        abort(404)
    return send_file(io.BytesIO(body),mimetype='image/png',as_attachment=request.args.get('download')=='1',
                     download_name='Event-'+str(attendee['number'])+'-'+side+'.png')



def finance_event():
    if not event_admin():abort(403)
    if request.method=='POST':event_guard(admin=True)
    event=event_current()
    if not event:abort(404,'Complete Website event setup first.')
    if request.method=='POST' and request.form.get('event_key')!=event['key']:
        abort(409,'The active event changed. Reload Finance before saving.')
    return event


def finance_password_cached(settings=None):
    settings=settings or load_settings()
    return bool(settings.get('website_admin_password_hash') and
                settings.get('website_admin_password_origin')==settings.get('website_url','').rstrip('/'))


def finance_unlocked(event):
    settings=load_settings()
    revision=hashlib.sha256(settings.get('website_admin_password_hash','').encode()).hexdigest()
    return bool(finance_password_cached(settings) and session.get('finance_until',0)>time.time() and
                session.get('finance_event')==event['key'] and session.get('finance_password_revision')==revision)


def finance_money(value, blank_zero=False):
    value=str(value).strip()
    if not value and blank_zero:return 0
    if len(value)>16 or not re.fullmatch(r'(?:\d+(?:\.\d{1,2})?|\.\d{1,2})',value):
        raise ValueError('Enter a non-negative amount with at most two decimal places.')
    try:cents=int(Decimal(value)*100)
    except (InvalidOperation,ValueError,OverflowError):raise ValueError('Enter a valid amount.') from None
    if cents>99_999_999_999:raise ValueError('The amount is too large.')
    return cents


def finance_church_key(area,church):
    return hashlib.sha256(exchange.canonical([area.casefold(),church.casefold()]).encode()).hexdigest()


def finance_churches(event):
    """Church identity survives pastor changes and duplicate directory entries."""
    db=get_db();churches={}
    def add(area,church):
        area,church=' '.join((area or '').split()),' '.join((church or '').split())
        if not church or church.casefold()=='area overseer':return
        key=finance_church_key(area,church)
        churches.setdefault(key,dict(key=key,area=area,church=church,amount_cents=0,revision=0))
    for row in db.execute("SELECT age,sex FROM sheet_accounts_cache WHERE LOWER(TRIM(position))='pastor'"):
        add(row['age'],row['sex'])
    for row in db.execute("SELECT DISTINCT area,church FROM event_attendees WHERE event_id=? AND complete=1 AND deleted_at=''",(event['id'],)):
        add(row['area'],row['church'])
    for row in db.execute('SELECT * FROM offline_church_contributions WHERE event_key=?',(event['key'],)):
        # Saved contributions remain visible even if the directory later changes.
        churches[row['church_key']]=dict(key=row['church_key'],area=row['area'],church=row['church'],
                                       amount_cents=row['amount_cents'],revision=row['revision'])
    return sorted(churches.values(),key=lambda row:(not row['area'].isdigit(),int(row['area']) if row['area'].isdigit() else row['area'].casefold(),row['church'].casefold()))


def finance_snapshot(event):
    db=get_db()
    saved=db.execute('SELECT * FROM offline_event_finance WHERE event_key=?',(event['key'],)).fetchone()
    fee=saved['fee_cents'] if saved else None
    areas=[dict(row) for row in db.execute('''SELECT area,COUNT(*) registered,
        SUM(CASE WHEN paid=1 THEN 1 ELSE 0 END) paid,
        SUM(CASE WHEN paid=1 AND physical_printed=1 AND released=1 THEN 1 ELSE 0 END) completed
        FROM event_attendees WHERE event_id=? AND complete=1 AND deleted_at='' GROUP BY area''',(event['id'],))]
    areas.sort(key=lambda row:(not row['area'].isdigit(),int(row['area']) if row['area'].isdigit() else row['area'].casefold()))
    for area in areas:area['received_cents']=area['paid']*fee if fee is not None else None
    paid=sum(area['paid'] for area in areas)
    churches=finance_churches(event)
    contributions=sum(church['amount_cents'] for church in churches)
    registration=paid*fee if fee is not None else None
    entries=[dict(row) for row in db.execute('''SELECT key,kind,entry_date,label,person,amount_cents,revision
        FROM offline_finance_entries WHERE event_key=? AND voided_at='' ORDER BY entry_date,created_at,key''',(event['key'],))]
    expenses=sum(row['amount_cents'] for row in entries if row['kind']=='expense')
    other=sum(row['amount_cents'] for row in entries if row['kind']=='other')
    total=registration+contributions+other if registration is not None else None
    return dict(ok=True,event_key=event['key'],event_name=event['name'],currency='PHP',fee_cents=fee,
        fee_revision=saved['revision'] if saved else 0,areas=areas,churches=churches,
        registered=sum(area['registered'] for area in areas),paid=paid,
        registration_received_cents=registration,contributions_received_cents=contributions,
        entries=entries,other_received_cents=other,expenses_cents=expenses,
        total_received_cents=total,balance_cents=total-expenses if total is not None else None,
        password_verified=finance_password_cached(),unlocked=finance_unlocked(event),
        unlock_seconds=max(0,int(session.get('finance_until',0)-time.time())))


@app.get('/event-registration/admin/finance')
def event_finance():
    event=finance_event();db=get_db();db.execute('BEGIN')
    try:return jsonify(finance_snapshot(event))
    finally:db.rollback()


@app.post('/event-registration/admin/finance/unlock')
def event_finance_unlock():
    event=finance_event();event_limit('finance-unlock',5,900)
    password=request.form.get('password','')
    if not password or len(password)>256:raise ValueError('Enter the website event-admin password.')
    if request.form.get('verify_website')=='yes':
        require_laptop()
        # This explicit button action alone may contact the website. Enrolment
        # verifies its current password without downloading or uploading records.
        authorize_website(load_settings().get('website_url',''),password)
    settings=load_settings()
    if not finance_password_cached(settings):
        return jsonify(ok=False,code='VERIFY_WEBSITE',error='Verify the website password once with an internet connection before offline finance editing.'),403
    if not check_password_hash(settings['website_admin_password_hash'],password):
        return jsonify(ok=False,error='Incorrect website event-admin password.'),403
    session.update(finance_event=event['key'],finance_until=time.time()+900,
        finance_password_revision=hashlib.sha256(settings['website_admin_password_hash'].encode()).hexdigest())
    return jsonify(ok=True,unlocked=True)


@app.post('/event-registration/admin/finance/lock')
def event_finance_lock():
    finance_event()
    for field in ('finance_event','finance_until','finance_password_revision'):session.pop(field,None)
    return jsonify(ok=True,unlocked=False)


@app.post('/event-registration/admin/finance/fee')
def event_finance_fee():
    event=finance_event()
    if not finance_unlocked(event):return jsonify(ok=False,code='FINANCE_LOCKED',error='Unlock the registration amount with the website password before saving this fee.'),403
    cents=finance_money(request.form.get('amount',''));revision=request.form.get('revision',type=int)
    db=get_db();db.execute('BEGIN IMMEDIATE')
    old=db.execute('SELECT revision FROM offline_event_finance WHERE event_key=?',(event['key'],)).fetchone()
    if revision!=(old['revision'] if old else 0):
        db.rollback();return jsonify(ok=False,error='The registration amount changed in another window. Refresh Finance before saving.'),409
    db.execute('''INSERT INTO offline_event_finance VALUES (?,?,1,?) ON CONFLICT(event_key) DO UPDATE SET
        fee_cents=excluded.fee_cents,revision=revision+1,updated_at=excluded.updated_at''',(event['key'],cents,utc_now_iso()))
    db.commit()
    return jsonify(ok=True,revision=revision+1,fee_cents=cents)


@app.post('/event-registration/admin/finance/contributions')
def event_finance_contributions():
    event=finance_event()
    try:changes=json.loads(request.form.get('changes',''))
    except (ValueError,TypeError):raise ValueError('Send the edited church contributions.') from None
    if not isinstance(changes,list) or not 1<=len(changes)<=2000:raise ValueError('Select between 1 and 2000 church amounts to save.')
    db=get_db();db.execute('BEGIN IMMEDIATE')
    churches={church['key']:church for church in finance_churches(event)};prepared=[];seen=set()
    for change in changes:
        if not isinstance(change,dict) or not isinstance(change.get('key'),str) or change['key'] not in churches or change['key'] in seen:
            raise ValueError('A church is unavailable or duplicated. Refresh Finance before saving.')
        church=churches[change['key']];seen.add(change['key'])
        if type(change.get('revision')) is not int or change['revision']!=church['revision']:
            db.rollback();return jsonify(ok=False,error='A church amount changed in another window. Refresh Finance before saving. No contributions were changed.'),409
        prepared.append((church,finance_money(change.get('amount',''),blank_zero=True)))
    for church,cents in prepared:
        db.execute('''INSERT INTO offline_church_contributions VALUES (?,?,?,?,?,1,?)
            ON CONFLICT(event_key,church_key) DO UPDATE SET amount_cents=excluded.amount_cents,
            revision=revision+1,updated_at=excluded.updated_at''',
            (event['key'],church['key'],church['area'],church['church'],cents,utc_now_iso()))
    db.commit()
    return jsonify(ok=True,saved=len(prepared))


def finance_text(field,title,maximum,required=True):
    value=' '.join(request.form.get(field,'').split())
    if (required and not value) or len(value)>maximum or any(ord(char)<32 for char in value):
        raise ValueError('Enter '+title+' (up to '+str(maximum)+' characters).')
    return value


@app.post('/event-registration/admin/finance/churches')
def event_finance_new_church():
    event=finance_event()
    area=finance_text('area','the area',80,required=False)
    church=finance_text('church','the church name',200)
    if church.casefold()=='area overseer':raise ValueError('Enter a church name, rather than Area Overseer.')
    cents=finance_money(request.form.get('amount',''))
    key=finance_church_key(area,church)
    db=get_db();db.execute('BEGIN IMMEDIATE')
    if key in {row['key'] for row in finance_churches(event)}:
        db.rollback();return jsonify(ok=False,error='This church already exists in that area. Refresh Finance and edit its contribution in the list.'),409
    db.execute('INSERT INTO offline_church_contributions VALUES (?,?,?,?,?,1,?)',
        (event['key'],key,area,church,cents,utc_now_iso()))
    audit('finance_church_added',detail=json.dumps(dict(event=event['key'],church=church,area=area,amount_cents=cents)))
    db.commit()
    return jsonify(ok=True,key=key),201


@app.post('/event-registration/admin/finance/entries/<key>')
def event_finance_entry(key):
    event=finance_event()
    if not re.fullmatch(r'[0-9a-f]{32}',key):raise ValueError('Invalid finance entry identifier.')
    action=request.form.get('action','save')
    if action not in ('save','void'):raise ValueError('Choose Save or Void.')
    revision=request.form.get('revision',type=int)
    db=get_db();db.execute('BEGIN IMMEDIATE')
    old=db.execute('SELECT * FROM offline_finance_entries WHERE key=?',(key,)).fetchone()
    if (old and (old['event_key']!=event['key'] or old['voided_at'] or revision!=old['revision'])) or (not old and revision!=0):
        db.rollback();return jsonify(ok=False,error='This entry changed or was already saved in another window. Refresh Finance before trying again.'),409
    now=utc_now_iso()
    if action=='void':
        if not old:raise ValueError('Only a saved entry can be voided.')
        db.execute('UPDATE offline_finance_entries SET voided_at=?,updated_at=?,revision=revision+1 WHERE key=?',(now,now,key))
        detail=dict(old)
    else:
        kind=request.form.get('kind','')
        if kind not in ('expense','other') or (old and kind!=old['kind']):raise ValueError('Choose Expenses or Other receipts.')
        label=finance_text('label','an expense description or receipt category',200)
        person=finance_text('person','the recipient' if kind=='expense' else 'the source or donor (use Anonymous if unknown)',200)
        try:entry_date=date.fromisoformat(request.form.get('entry_date','')).isoformat()
        except ValueError:raise ValueError('Enter a valid transaction date.') from None
        amount=finance_money(request.form.get('amount',''))
        if amount<=0:raise ValueError('Enter an amount greater than zero.')
        db.execute('''INSERT INTO offline_finance_entries
            (key,event_key,kind,entry_date,label,person,amount_cents,revision,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,1,?,?) ON CONFLICT(key) DO UPDATE SET
            entry_date=excluded.entry_date,label=excluded.label,person=excluded.person,
            amount_cents=excluded.amount_cents,revision=revision+1,updated_at=excluded.updated_at''',
            (key,event['key'],kind,entry_date,label,person,amount,now,now))
        detail=dict(key=key,event=event['key'],kind=kind,entry_date=entry_date,label=label,person=person,amount_cents=amount,
                    previous=dict(old) if old else None)
    audit('finance_entry_'+action,detail=json.dumps(detail,ensure_ascii=False))
    db.commit()
    return jsonify(ok=True,key=key,revision=revision+1)


@app.get('/event-registration/admin/finance/report.pdf')
def event_finance_pdf():
    from html import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,LongTable,TableStyle,PageBreak
    event=finance_event();db=get_db();db.execute('BEGIN')
    try:
        data=finance_snapshot(event)
        delegates=[dict(row) for row in db.execute('''SELECT number,name,area,church,paid FROM event_attendees
            WHERE event_id=? AND complete=1 AND deleted_at='' ORDER BY area,church,name,number''',(event['id'],))]
    finally:db.rollback()
    body=io.BytesIO();styles=getSampleStyleSheet()
    navy=colors.HexColor('#18344d');teal=colors.HexColor('#13776d');muted=colors.HexColor('#56677a')
    styles['Title'].textColor=navy;styles['Title'].alignment=0
    styles['Heading2'].textColor=navy
    styles.add(ParagraphStyle('Cell',fontName='Helvetica',fontSize=8,leading=11,textColor=navy,wordWrap='CJK'))
    styles.add(ParagraphStyle('CellRight',parent=styles['Cell'],alignment=2))
    styles.add(ParagraphStyle('TableHead',parent=styles['Cell'],fontName='Helvetica-Bold',textColor=colors.white))
    styles.add(ParagraphStyle('Note',parent=styles['BodyText'],fontSize=9,leading=13,textColor=muted))
    def text(value,style='Cell'):return Paragraph(escape(str(value)),styles[style])
    def money(value):return 'PHP '+format(Decimal(value)/100,',.2f') if value is not None else 'Not set'
    generated=utc_now().astimezone(PH_TZ).strftime('%d %B %Y, %I:%M %p')+' PHT'
    story=[text('IOWO DISTRICT 4 | EVENT FINANCE','Note'),Spacer(1,12),
           Paragraph('Statement of receipts<br/>and expenses',styles['Title']),text(data['event_name'],'Heading2'),
           text('Event dates: '+str(event['start_date'])+' to '+str(event['end_date']),'Note'),
           text('Prepared as of '+generated,'Note'),Spacer(1,18),Paragraph('Financial summary',styles['Heading2'])]
    def table(rows,widths,total=False):
        result=LongTable([[text(cell,'TableHead' if index==0 else 'CellRight' if col==len(row)-1 else 'Cell')
                          for col,cell in enumerate(row)] for index,row in enumerate(rows)],
                         colWidths=widths,repeatRows=1,hAlign='LEFT')
        commands=[('BACKGROUND',(0,0),(-1,0),navy),
            ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f2f6f8')]),
            ('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,0),1,teal),
            ('LINEBELOW',(0,1),(-1,-1),.3,colors.HexColor('#dae3e9')),
            ('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),
            ('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7)]
        if total:commands.extend([('BACKGROUND',(0,-1),(-1,-1),colors.HexColor('#dceee9')),('LINEABOVE',(0,-1),(-1,-1),1,teal)])
        result.setStyle(TableStyle(commands))
        return result
    summary=[['Money received from','Amount (PHP)'],
        ['Registration fees ('+str(data['paid'])+' paid delegates)',money(data['registration_received_cents'])],
        ['Church contributions',money(data['contributions_received_cents'])],
        ['Other receipts - donations, offerings and other income',money(data['other_received_cents'])],
        ['TOTAL MONEY RECEIVED',money(data['total_received_cents'])]]
    story.extend([table(summary,[355,150],True),Spacer(1,16),
        table([['Funds reconciliation','Amount (PHP)'],['Total money received',money(data['total_received_cents'])],
            ['Less: total expenses',money(data['expenses_cents'])],['MONEY REMAINING / (SHORTFALL)',money(data['balance_cents'])]],[355,150],True),
        Spacer(1,14),text('Registration basis: '+str(data['paid'])+' paid of '+str(data['registered'])+
            ' registered delegates, at '+money(data['fee_cents'])+' each.','Note'),
        text('A negative remaining amount indicates expenses exceed recorded receipts.','Note')])
    if data['fee_cents'] is None:
        story.append(text('INCOMPLETE TOTALS: Set the registration amount in Finance to calculate registration receipts, total money received and money remaining.','Note'))
    story.extend([Spacer(1,12),text('Report scope: saved records for this event on this laptop, through the preparation time above. '
        'Registration receipts use the current fee and Paid status, including delegates awaiting printing or release. '
        'Unpaid delegates, voided entries and unsaved inputs contribute no receipts. '
        'This report does not reconcile bank balances or funds recorded elsewhere.','Note'),
        Spacer(1,14),text('Supporting schedules follow: registration by area and delegate; church contributions; other receipts; itemized expenses.','Note'),
        PageBreak(),Paragraph('01 | Registration receipts',styles['Heading2']),
        text('Area summary. Only completed, non-deleted registrations are included.','Note'),Spacer(1,10)])
    area_rows=[['Area','Registered','Paid','Registration received']]+[[row['area'] or 'Unassigned',row['registered'],row['paid'],money(row['received_cents'])] for row in data['areas']]
    area_rows.append(['Total',data['registered'],data['paid'],money(data['registration_received_cents'])])
    story.extend([table(area_rows,[70,95,65,275],True),Spacer(1,18),Paragraph('Registered delegates',styles['Heading2']),
        text('All registered names are listed; only Paid delegates contribute to receipts.','Note'),Spacer(1,8)])
    delegate_rows=[['No.','Registered name','Area / Church','Payment','Received']]
    delegate_rows.extend([[row['number'],row['name'],(row['area'] or 'Unassigned')+' / '+(row['church'] or 'Unassigned'),
        'Paid' if row['paid'] else 'Unpaid',money(data['fee_cents'] if row['paid'] else 0)] for row in delegates])
    delegate_rows.append(['','Total registration receipts','','',money(data['registration_received_cents'])])
    story.extend([table(delegate_rows,[35,145,145,55,125],True),PageBreak(),Paragraph('02 | Church contributions',styles['Heading2']),
        text('Churches with a recorded contribution, including churches added in Finance.','Note'),Spacer(1,10)])
    church_rows=[['Area','Church','Contribution received']]+[[row['area'] or 'Unassigned',row['church'],money(row['amount_cents'])]
        for row in data['churches'] if row['amount_cents']>0]
    if len(church_rows)==1:church_rows.append(['','No church contributions recorded',''])
    church_rows.append(['','Total church contributions',money(data['contributions_received_cents'])])
    story.append(table(church_rows,[65,280,160],True))
    for kind,title,person_title,total_key in [('other','03 | Other receipts','Source / donor','other_received_cents'),
                                            ('expense','04 | Expenses','Received by','expenses_cents')]:
        story.extend([PageBreak(),Paragraph(title,styles['Heading2'])])
        entries=[row for row in data['entries'] if row['kind']==kind]
        story.extend([text(str(len(entries))+' saved transaction(s). Voided entries are excluded.','Note'),Spacer(1,10)])
        rows=[['Date','Description / category',person_title,'Amount']]
        rows.extend([[row['entry_date'],row['label'],row['person'],money(row['amount_cents'])] for row in entries])
        if not entries:rows.append(['','No transactions recorded','',''])
        rows.append(['','Total '+('other receipts' if kind=='other' else 'expenses'),'',money(data[total_key])])
        story.append(table(rows,[65,175,145,120],True))
    def page_frame(canvas,document):
        canvas.saveState();width,height=A4
        canvas.setStrokeColor(teal);canvas.setLineWidth(1);canvas.line(45,height-30,width-45,height-30)
        canvas.setFont('Helvetica',8);canvas.setFillColor(muted)
        canvas.drawString(45,25,'IOWO District 4 | Finance | '+generated)
        canvas.drawRightString(width-45,25,'Page '+str(document.page));canvas.restoreState()
    document=SimpleDocTemplate(body,pagesize=A4,rightMargin=45,leftMargin=45,topMargin=48,bottomMargin=48,
        title='Event finance report - '+data['event_name'],author='IOWO District 4')
    document.build(story,onFirstPage=page_frame,onLaterPages=page_frame)
    return send_file(io.BytesIO(body.getvalue()),mimetype='application/pdf',as_attachment=True,
                     download_name='District4-Finance-'+utc_now().astimezone(PH_TZ).strftime('%Y-%m-%d')+'.pdf')


@app.post('/event-registration/admin/status/<key>')
def event_status(key):
    event_guard(admin=True)
    event_tables()
    field = request.form.get('field')
    if field not in ('paid','released','physical_printed') or request.form.get('value') not in ('0','1'):
        abort(400)
    db = get_db()
    db.execute('BEGIN IMMEDIATE')
    attendee = event_attendee(key,admin=True)
    if not attendee['complete']:
        abort(400)
    value = int(request.form['value'])
    if attendee[field] and not value and request.form.get('confirm')!='yes':
        return jsonify(ok=False,error='Confirm before changing this status back.'),400
    if field=='released' and value and not (attendee['paid'] and attendee['physical_printed']):
        return jsonify(ok=False,error='Confirm payment and physical ID printing before releasing this ID.'),400
    if field=='released' and value and request.form.get('confirm')!='yes':
        return jsonify(ok=False,error='Confirm that you handed the physical ID to the attendee.'),400
    if field=='physical_printed' and value and request.form.get('physical_confirmed')!='yes':
        return jsonify(ok=False,error='Confirm that the physical ID was printed. Downloading alone does not qualify.'),400
    if field in ('paid','physical_printed') and not value and attendee['released']:
        return jsonify(ok=False,error='Undo the physical ID release before clearing payment or printing.'),400
    revision = request.form.get('revision',type=int)
    extra = ',printed='+str(value) if field=='physical_printed' else ''
    cursor = db.execute(f"UPDATE event_attendees SET {field}=?{extra},revision=revision+1,updated_at=? WHERE key=? AND revision=? AND deleted_at=''",
                             (value,utc_now_iso(),key,revision))
    db.commit()
    if not cursor.rowcount:
        return jsonify(ok=False,error='This attendee was updated in another window. Reload before changing their status.'),409
    return jsonify(ok=True,revision=revision+1,**{field:value})


def raffle_coupon_quantity(number):
    if not isinstance(number,int) or number<1:
        return None
    return 3 if number<=100 else 2 if number<=300 else 1


def raffle_release_info(person,event_key):
    saved=get_db().execute('SELECT * FROM offline_raffle_releases WHERE ticket_key=?',(person['key'],)).fetchone()
    if saved and saved['event_key']!=event_key:
        abort(409,'This ticket has a raffle record for another event. Ask the laptop administrator to check it.')
    quantity=raffle_coupon_quantity(person['number'])
    return dict(quantity=saved['quantity'] if saved else quantity,entitled_quantity=quantity,
                released=bool(saved),released_at=saved['released_at'] if saved else '',
                attendee_number=saved['attendee_number'] if saved else person['number'])


@app.post('/event-registration/admin/release/scan')
def event_release_scan():
    """Look up an ID; record ID and raffle handovers as separate explicit actions."""
    event_guard(admin=True)
    action=request.form.get('action','id')
    if action not in ('lookup','id','coupon'):
        return jsonify(ok=False,error='Choose ID release or raffle coupon release.'),400
    if action!='lookup' and request.form.get('approve')!='yes':
        return jsonify(ok=False,error='Start Scan to release only when handing over the physical ID.'),400
    ticket=request.form.get('ticket','').strip()
    try:
        scanned=urlsplit(ticket) if 0<len(ticket)<=2048 else None
        origins={urlsplit(request.host_url).netloc.lower(),urlsplit(CCM_BASE_URL).netloc.lower(),
                 urlsplit(load_settings().get('website_url','')).netloc.lower()}
        match=re.fullmatch(r'/event-registration/ticket/([a-f0-9]{32})/?',scanned.path) if scanned else None
        valid=bool(match and scanned.netloc and scanned.scheme in ('https','http') and scanned.netloc.lower() in origins
                   and not scanned.username and not scanned.password and not scanned.query and not scanned.fragment)
    except ValueError:
        valid=False
    if not valid:
        return jsonify(ok=False,error='This is not an event ID ticket QR. Scan the QR printed on the ID.'),400
    event_tables()
    db=get_db()
    db.execute('BEGIN IMMEDIATE')
    try:
        event=event_current()
        if not event or request.form.get('event_key')!=event['key']:
            return jsonify(ok=False,error='The active event changed. Reload Admin before scanning another ID.'),409
        attendee=db.execute("""SELECT key,number,name,area,church,paid,physical_printed,released,revision
            FROM event_attendees WHERE key=? AND event_id=? AND complete=1 AND deleted_at=''""",
            (match[1],event['id'])).fetchone()
        if not attendee:
            return jsonify(ok=False,error='This ticket is not registered in this laptop\'s active event. Ask the laptop administrator to check the event and manually download missing registrations.'),404
        person=dict(attendee)
        coupons=raffle_release_info(person,event['key'])
        already_released=bool(coupons['released'] if action=='coupon' else person['released'])
        if action!='lookup' and not already_released and not (person['paid'] and person['physical_printed']):
            return jsonify(ok=False,error='Confirm payment and physical ID printing before releasing this ID.'),400
        expected_revision=request.form.get('revision',type=int)
        if action!='lookup' and not already_released and 'revision' in request.form and expected_revision!=person['revision']:
            return jsonify(ok=False,error='This attendee changed in another window. Scan again before handing anything over.'),409
        if action=='id' and not already_released:
            db.execute("UPDATE event_attendees SET released=1,revision=revision+1,updated_at=? WHERE key=?",
                       (utc_now_iso(),person['key']))
            person.update(released=1,revision=person['revision']+1)
        elif action=='coupon' and not already_released:
            if expected_revision is None:
                return jsonify(ok=False,error='Scan the ID and check its current details before releasing raffle coupons.'),400
            if not coupons['entitled_quantity']:
                return jsonify(ok=False,error='This attendee needs a valid registration number before raffle coupons can be released.'),400
            if request.form.get('quantity',type=int)!=coupons['entitled_quantity']:
                return jsonify(ok=False,error='The coupon quantity changed. Scan again and check the number to hand over.'),409
            db.execute('INSERT INTO offline_raffle_releases VALUES (?,?,?,?,?,?)',
                (person['key'],event['key'],person['number'],coupons['entitled_quantity'],utc_now_iso(),request.remote_addr or ''))
            audit('raffle_coupon_release',person['key'],str(coupons['entitled_quantity'])+' coupons; attendee #'+str(person['number']))
            g.event_audit_handled=True
            coupons=raffle_release_info(person,event['key'])
        if action!='id':g.event_audit_handled=True
        db.commit()
        g.event_audit_key=person['key']
        return jsonify(ok=True,action=action,already_released=already_released,attendee=person,coupons=coupons)
    finally:
        if db.in_transaction:
            db.rollback()



@app.post('/event-registration/admin/print/prepare')
def event_print_prepare():
    event_guard(admin=True)
    event_tables()
    keys = request.form.getlist('keys')
    event_id = request.form.get('event_id',type=int)
    if not keys or len(keys)>100 or any(not re.fullmatch(r'[a-f0-9]{32}',key) for key in keys):
        return jsonify(ok=False,error='Select between 1 and 100 IDs to print.'),400
    keys = list(dict.fromkeys(keys))
    placeholders = ','.join('?' for _ in keys)
    rows = {row['key']:dict(row) for row in get_db().execute(f'''SELECT a.key,a.number,a.name,a.area,a.church,a.revision,a.physical_printed
        FROM event_attendees a JOIN registration_events e ON e.id=a.event_id
        WHERE a.event_id=? AND e.deleted_at='' AND a.complete=1 AND a.deleted_at='' AND a.key IN ({placeholders})''',(event_id,*keys))}
    if len(rows) != len(keys):
        return jsonify(ok=False,error='Some selected registrations changed or are unavailable. Refresh the attendee list before printing.'),409
    items = [dict(**rows[key],image_url=url_for('event_image',key=key,side='id'),
                  status_url=url_for('event_status',key=key)) for key in keys]
    if request.form.get('native') == 'yes':
        require_laptop()
        handler = app.config.get('NATIVE_PRINT_HANDLER')
        if not handler:
            raise ValueError('Open the desktop software to select a Windows printer.')
        printer = request.form.get('printer','').strip()
        if not printer or len(printer)>256:
            raise ValueError('Select a printer first.')
        job_key = request.form.get('job_key','')
        if not exchange.UUID.fullmatch(job_key):
            abort(400)
        old = get_db().execute('SELECT event_id FROM offline_print_jobs WHERE key=?',(job_key,)).fetchone()
        if old:
            if old['event_id']!=event_id:abort(409)
            return jsonify(ok=True,job_key=job_key)
        if not _print_dialog_lock.acquire(blocking=False):
            raise ValueError('Finish or cancel the open printer settings dialog before starting another job.')
        try:
            event = dict(get_db().execute('SELECT * FROM registration_events WHERE id=?',(event_id,)).fetchone())
            for item in items:
                person = dict(get_db().execute('SELECT * FROM event_attendees WHERE key=?',(item['key'],)).fetchone())
                item.update(confirmed=False,print_fields={field:person[field] for field in ('name','area','church','address','photo')},event_updated_at=event['updated_at'])
            get_db().execute('INSERT INTO offline_print_jobs VALUES (?,?,?,?,?,?,?,?)',
                (job_key,event_id,printer,'preparing',exchange.canonical(items),utc_now_iso(),'Preparing IDs and opening printer settings.',request.form.get('parent_key','')[:32]))
            get_db().commit()
            _active_print_jobs.add(job_key)
            threading.Thread(target=run_print_job,args=(app,job_key,handler),daemon=True).start()
        except Exception:
            _active_print_jobs.discard(job_key)
            _print_dialog_lock.release()
            raise
        return jsonify(ok=True,job_key=job_key)
    document = render_template_string('''<!doctype html><html><head><meta charset="utf-8"><title>Event IDs</title>
        <style>@page{size:{{ paper_width }}mm {{ paper_height }}mm;margin:{{ top }}mm {{ right }}mm {{ bottom }}mm {{ left }}mm}
        html,body{margin:0;padding:0;width:{{ width }}mm;line-height:0}
        img{display:block;width:{{ width }}mm;height:{{ height }}mm;object-fit:fill;break-inside:avoid;break-after:page;page-break-after:always;print-color-adjust:exact;-webkit-print-color-adjust:exact}
        img:last-child{break-after:auto;page-break-after:auto}</style></head><body>
        {% for item in items %}<img src="{{ item.image_url }}" alt="ID for {{ item.name }}">{% endfor %}</body></html>''',
        items=items,width=EVENT_PRINT_WIDTH_MM,height=EVENT_PRINT_HEIGHT_MM,
        paper_width=EVENT_PAPER_WIDTH_MM,paper_height=EVENT_PAPER_HEIGHT_MM,
        left=(EVENT_PAPER_WIDTH_MM-EVENT_PRINT_WIDTH_MM)/2+EVENT_PRINT_OFFSET_X_MM,
        top=(EVENT_PAPER_HEIGHT_MM-EVENT_PRINT_HEIGHT_MM)/2+EVENT_PRINT_OFFSET_Y_MM,
        right=(EVENT_PAPER_WIDTH_MM-EVENT_PRINT_WIDTH_MM)/2-EVENT_PRINT_OFFSET_X_MM,
        bottom=(EVENT_PAPER_HEIGHT_MM-EVENT_PRINT_HEIGHT_MM)/2-EVENT_PRINT_OFFSET_Y_MM)
    return jsonify(ok=True,items=items,html=document,width_mm=EVENT_PRINT_WIDTH_MM,height_mm=EVENT_PRINT_HEIGHT_MM,
        paper_width_mm=EVENT_PAPER_WIDTH_MM,paper_height_mm=EVENT_PAPER_HEIGHT_MM,
        offset_x_mm=EVENT_PRINT_OFFSET_X_MM,offset_y_mm=EVENT_PRINT_OFFSET_Y_MM)


def run_print_job(application, key, handler):
    """Only an explicit administrator POST starts this worker; never replay on startup."""
    try:
        with application.app_context():
            row = get_db().execute('SELECT * FROM offline_print_jobs WHERE key=?',(key,)).fetchone()
            items = json.loads(row['items_json'])
            event = dict(get_db().execute('SELECT * FROM registration_events WHERE id=?',(row['event_id'],)).fetchone())
            if any(event['updated_at']!=item['event_updated_at'] for item in items):
                raise ValueError('The event design changed during preparation. Prepare a new print job.')
            folder = Path(data_path('print-work'));folder.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(prefix='job-',dir=folder) as directory:
                paths=[]
                for index,item in enumerate(items):
                    person=dict(get_db().execute('SELECT * FROM event_attendees WHERE key=?',(item['key'],)).fetchone())
                    if person['deleted_at'] or any(person[field]!=value for field,value in item['print_fields'].items()):
                        raise ValueError('An ID changed during preparation. Prepare a new print job.')
                    path=Path(directory)/f'{index}.png'
                    path.write_bytes(event_render_id(event,person,event_asset_path(person['photo']).read_bytes()))
                    paths.append(str(path))
                result=handler(dict(printer=row['printer'],images=paths,title='IOWO IDs '+key[:8],
                    width_mm=EVENT_PRINT_WIDTH_MM,height_mm=EVENT_PRINT_HEIGHT_MM,
                    paper_width_mm=EVENT_PAPER_WIDTH_MM,paper_height_mm=EVENT_PAPER_HEIGHT_MM,
                    offset_x_mm=EVENT_PRINT_OFFSET_X_MM,offset_y_mm=EVENT_PRINT_OFFSET_Y_MM),directory)
                state='cancelled' if result.get('cancelled') else 'awaiting_confirmation' if result.get('ok') else 'failed'
                message='Confirm only the physical IDs that printed successfully.' if state=='awaiting_confirmation' else result.get('error') or 'Printing cancelled. No physical printing was confirmed.'
                get_db().execute('UPDATE offline_print_jobs SET printer=?,state=?,message=? WHERE key=?',
                    (result.get('printer') or row['printer'],state,message,key))
                get_db().commit()
    except Exception as exc:
        with application.app_context():
            get_db().execute("UPDATE offline_print_jobs SET state='failed',message=? WHERE key=?",
                ('Printing was not confirmed: '+str(exc)[:500]+'. Check the printer before manually retrying.',key))
            get_db().commit()
    finally:
        _active_print_jobs.discard(key)
        _print_dialog_lock.release()


@app.get('/event-registration/admin/printers')
def event_printers():
    require_laptop();event_guard(admin=True)
    provider=app.config.get('PRINTER_LIST_HANDLER')
    if not provider:return jsonify(ok=True,native=False,printers=[])
    result=provider()
    if not result.get('ok'):raise ValueError(result.get('error') or 'Windows printers could not be checked.')
    return jsonify(ok=True,native=True,printers=result.get('printers',[]))


@app.get('/event-registration/admin/print/jobs')
def event_print_jobs():
    require_laptop();event_guard(admin=True)
    jobs=[]
    for row in get_db().execute('SELECT * FROM offline_print_jobs WHERE event_id=? ORDER BY created_at DESC,key', (request.args.get('event_id',type=int),)):
        job=dict(row);job['items']=json.loads(job.pop('items_json'))
        if job['state']=='preparing' and job['key'] not in _active_print_jobs:
            job.update(state='interrupted',message='The software closed before submission was confirmed. Check the printer before retrying manually.')
        jobs.append(job)
    return jsonify(ok=True,jobs=jobs)


@app.post('/event-registration/admin/print/jobs/<key>/confirm')
def event_print_job_confirm(key):
    require_laptop();event_guard(admin=True)
    if request.form.get('physical_confirmed')!='yes':abort(400)
    db=get_db();db.execute('BEGIN IMMEDIATE')
    job=db.execute('SELECT * FROM offline_print_jobs WHERE key=?',(key,)).fetchone()
    if not job or (job['state'] not in ('awaiting_confirmation','completed','failed') and not (job['state']=='preparing' and key not in _active_print_jobs)):abort(409)
    items=json.loads(job['items_json']);chosen=set(request.form.getlist('keys'))
    if not chosen or not chosen.issubset({item['key'] for item in items}):abort(400)
    errors=[]
    event=db.execute('SELECT updated_at FROM registration_events WHERE id=?',(job['event_id'],)).fetchone()
    for item in items:
        if item['key'] not in chosen or item['confirmed']:continue
        person=db.execute('SELECT * FROM event_attendees WHERE key=? AND event_id=? AND complete=1 AND deleted_at=\'\'',(item['key'],job['event_id'])).fetchone()
        if not person or not event or event['updated_at']!=item['event_updated_at'] or any(person[field]!=value for field,value in item['print_fields'].items()):
            errors.append(item['name']+': ID details changed. Review and print the current ID.');continue
        if not person['physical_printed']:
            db.execute('UPDATE event_attendees SET physical_printed=1,printed=1,revision=revision+1,updated_at=? WHERE key=?',(utc_now_iso(),item['key']))
        item['confirmed']=True
    state='completed' if all(item['confirmed'] for item in items) else 'awaiting_confirmation'
    db.execute('UPDATE offline_print_jobs SET items_json=?,state=? WHERE key=?',(exchange.canonical(items),state,key))
    db.commit()
    return jsonify(ok=True,errors=errors,items=items,state=state)


@app.post('/event-registration/admin/print/jobs/<key>/cancel')
def event_print_job_cancel(key):
    require_laptop();event_guard(admin=True)
    if request.form.get('confirm')!='yes':abort(400)
    db=get_db();db.execute('BEGIN IMMEDIATE')
    # Do not orphan an open printer dialog that can still submit this batch.
    if key in _active_print_jobs:
        db.rollback()
        return jsonify(ok=False,error='Finish or cancel the open printer settings dialog, then remove this print job.'),409
    db.execute('DELETE FROM offline_print_jobs WHERE key=?',(key,))
    audit('print_job_cancelled',detail=key)
    db.commit()
    return jsonify(ok=True)



@app.get('/event-registration/print/<key>')
def event_print(key):
    if not event_admin():
        return redirect(url_for('event_registration',tab='admin'))
    event_tables()
    attendee = event_attendee(key,admin=True)
    if not attendee['complete']:
        abort(404)
    event = dict(get_db().execute('SELECT * FROM registration_events WHERE id=?',(attendee['event_id'],)).fetchone())
    return render_template('event_registration.html',view='print',attendee=attendee,event=event,
                           admin=True,developer=False,csrf=event_csrf(),tab='admin')



@app.get('/event-registration/release/<key>')
def event_release(key):
    if not event_admin():
        return redirect(url_for('event_registration',tab='admin'))
    event_tables()
    attendee = event_attendee(key,admin=True)
    if not attendee['complete']:
        abort(404)
    event = dict(get_db().execute('SELECT * FROM registration_events WHERE id=?',(attendee['event_id'],)).fetchone())
    return render_template('event_registration.html',view='release',attendee=attendee,event=event,
                           admin=True,developer=False,csrf=event_csrf(),tab='admin')



@app.get('/event-registration/thumbnail/<int:event_id>/<int:number>.jpg')
def event_thumbnail(event_id,number):
    """Small public photo for the active roster, without exposing ticket keys."""
    row = get_db().execute("""SELECT a.photo FROM event_attendees a JOIN registration_events e ON e.id=a.event_id
        WHERE e.id=? AND e.active=1 AND e.deleted_at='' AND a.number=? AND a.complete=1 AND a.deleted_at=''""",
        (event_id,number)).fetchone()
    if not row:
        abort(404)
    from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError
    portrait = None
    if re.fullmatch(r'[a-f0-9]{64}\.png',row['photo'] or ''):
        try:
            with Image.open(event_asset_path(row['photo'])) as source:
                portrait = ImageOps.fit(ImageOps.exif_transpose(source).convert('RGB'),(80,96))
        except (OSError,UnidentifiedImageError):
            pass
    if portrait is None:
        portrait = Image.new('RGB',(80,96),'#e8eef8')
        drawing = ImageDraw.Draw(portrait)
        drawing.ellipse((25,15,55,45),fill='#8495b0')
        drawing.rounded_rectangle((12,50,68,88),radius=22,fill='#8495b0')
    body = io.BytesIO()
    portrait.save(body,'JPEG',quality=82,optimize=True)
    return send_file(io.BytesIO(body.getvalue()),mimetype='image/jpeg')



@app.get('/event-registration/ticket/<key>')
def event_ticket(key):
    event_tables()
    if not re.fullmatch(r'[a-f0-9]{32}',key):
        abort(404)
    row = get_db().execute("SELECT name,area,church,event_id FROM event_attendees WHERE key=? AND complete=1 AND deleted_at=''",(key,)).fetchone()
    if not row:
        abort(404)
    event = get_db().execute('SELECT name FROM registration_events WHERE id=?',(row['event_id'],)).fetchone()
    return render_template('event_registration.html',view='ticket',attendee=dict(row),event=dict(event),
                           admin=False,developer=False,tab='registration',csrf=event_csrf())



@app.after_request
def event_private_responses(response):
    if (request.endpoint or '').startswith('event_'):
        response.headers['Cache-Control'] = 'private, no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
    return response


# Laptop controls and manual website exchange. These are never called by startup.
def local_document(row, event_key=None):
    result = exchange.serialize(get_db(), row, event_key)
    tracking = get_db().execute('SELECT origin,online_number FROM offline_sync_records WHERE ticket_key=?', (row['key'],)).fetchone()
    result['origin'] = tracking['origin'] if tracking else 'offline'
    result['online_number'] = tracking['online_number'] if tracking else None
    return result


def baseline_for(key):
    row = get_db().execute('SELECT baseline_json FROM offline_sync_records WHERE ticket_key=?', (key,)).fetchone()
    return json.loads(row['baseline_json']) if row and row['baseline_json'] else None


def save_baseline(remote, origin=None):
    old = get_db().execute('SELECT origin FROM offline_sync_records WHERE ticket_key=?', (remote['key'],)).fetchone()
    origin = origin or (old['origin'] if old else remote.get('origin', 'online'))
    get_db().execute('''INSERT INTO offline_sync_records VALUES (?,?,?,?,?,?)
        ON CONFLICT(ticket_key) DO UPDATE SET baseline_json=excluded.baseline_json,
        remote_revision=excluded.remote_revision,online_number=excluded.online_number,
        acknowledged_at=excluded.acknowledged_at''',
        (remote['key'], exchange.canonical(remote), remote.get('revision'), remote.get('number'), origin, utc_now_iso()))


def pending_records(event_id):
    result = []
    event = get_db().execute('SELECT key FROM registration_events WHERE id=?', (event_id,)).fetchone()
    if not event:
        return result
    for row in get_db().execute('SELECT * FROM event_attendees WHERE event_id=? AND complete=1 ORDER BY created_at,key', (event_id,)):
        record = local_document(row, event['key'])
        base = baseline_for(row['key'])
        if base is None or exchange.content(record) != exchange.content(base):
            if not (base is None and record['deleted_at']):
                result.append(dict(record=record, base=base))
    return result


def remember_conflict(local, remote, fields):
    get_db().execute('''INSERT INTO offline_conflicts VALUES (?,?,?,?,?,?)
        ON CONFLICT(ticket_key) DO UPDATE SET local_json=excluded.local_json,
        remote_json=excluded.remote_json,fields_json=excluded.fields_json,created_at=excluded.created_at''',
        (local['key'], local['event_key'], exchange.canonical(local), exchange.canonical(remote or {}),
         exchange.canonical(fields), utc_now_iso()))


def write_local(record, event_id):
    """Preserve local reference numbers; website ordinals are tracked separately."""
    db = get_db()
    old = db.execute('SELECT * FROM event_attendees WHERE key=?', (record['key'],)).fetchone()
    if old:
        if not old['complete']:
            raise ValueError('A local unfinished form uses this ticket key. Finish or review it first.')
        if any(old[field] != record[field] for field in exchange.EDIT_FIELDS):
            db.execute('''UPDATE event_attendees SET name=?,birthday=?,contact=?,area=?,church=?,address=?,pastor=?,
                new_church=?,photo=?,paid=?,physical_printed=?,released=?,deleted_at=?,printed=?,
                updated_at=?,revision=revision+1 WHERE key=?''',
                tuple(record[field] for field in exchange.EDIT_FIELDS)+(record['physical_printed'], utc_now_iso(), record['key']))
        return
    event = db.execute('SELECT next_number FROM registration_events WHERE id=?', (event_id,)).fetchone()
    db.execute('UPDATE registration_events SET next_number=next_number+1 WHERE id=?', (event_id,))
    fields = ('key','event_id','number','name','birthday','contact','area','church','address','pastor',
              'new_church','photo','created_at','updated_at','complete','paid','printed','physical_printed','released','deleted_at')
    values = dict(record, event_id=event_id, number=event['next_number'], updated_at=utc_now_iso(),
                  complete=1, printed=record['physical_printed'])
    db.execute('INSERT INTO event_attendees('+','.join(fields)+') VALUES ('+','.join('?' for _ in fields)+')', tuple(values[field] for field in fields))


def website_request(method, suffix, **kwargs):
    settings = load_settings()
    base = kwargs.pop('website_url', settings.get('website_url', '')).rstrip('/')
    parsed = urlsplit(base)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.path not in ('', '/') or parsed.query or parsed.fragment:
        raise ValueError('Use the website HTTPS origin, for example https://iowod4tool.coresite.pro.')
    headers = kwargs.pop('headers', {})
    if suffix != '/enroll':
        if not settings.get('website_token'):
            raise ValueError('Connect this laptop to the website first.')
        headers.update(Authorization='Bearer '+settings['website_token'], **{'X-IOWO-Laptop-ID':settings['laptop_id']})
    response = requests.request(method, base+exchange.PREFIX+suffix, headers=headers,
                                timeout=(10, 60), allow_redirects=False, **kwargs)
    if response.status_code in (301,302,303,307,308):
        raise ValueError('Website redirected the API request. Check the deployed HTTPS address.')
    return response


def response_json(response):
    try:
        result = response.json()
    except ValueError:
        raise ValueError('Website did not return registration API JSON. Deploy the included website integration first.') from None
    if not response.ok or not result.get('ok'):
        error = ValueError(result.get('error') or 'Website did not confirm this operation.')
        error.result = result
        raise error
    return result


def download_image(filename):
    if not exchange.ASSET.fullmatch(filename or ''):
        raise ValueError('Website returned an invalid source-image identifier.')
    path = event_asset_path(filename)
    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()+'.png' == filename:
        return
    response = website_request('GET', '/assets/'+filename)
    if not response.ok:
        response_json(response)
    body = response.content
    if len(body)>12*1024*1024 or hashlib.sha256(body).hexdigest()+'.png' != filename:
        raise ValueError('Downloaded photo/artwork checksum did not match. Records were not imported.')
    from PIL import Image
    with Image.open(io.BytesIO(body)) as picture:
        if picture.format != 'PNG' or picture.width*picture.height>80_000_000:
            raise ValueError('Website returned an invalid PNG.')
        picture.verify()
    event_asset_write(body)


def import_event(event, directory, *, authoritative=False):
    if not exchange.UUID.fullmatch(str(event.get('key', ''))):
        raise ValueError('Invalid event key.')
    db = get_db()
    old = db.execute('SELECT * FROM registration_events WHERE key=?', (event['key'],)).fetchone()
    fields = ('name','kind','start_date','end_date','theme','scripture','background','id_design','updated_at')
    if old:
        if old['deleted_at'] and not authoritative:
            raise ValueError('This event was closed locally. Review it before importing.')
        db.execute('UPDATE registration_events SET '+','.join(field+'=?' for field in fields)+' WHERE id=?', tuple(event[field] for field in fields)+(old['id'],))
        event_id = old['id']
    else:
        same_name = db.execute('SELECT id,key FROM registration_events WHERE name=?', (event['name'],)).fetchone()
        if same_name:
            if not authoritative:
                raise ValueError('A local event has this name but a different identity. Existing registrations have been preserved separately.')
            # Never infer shared identity from a name. Retain the old collection,
            # including all tickets/photos/timestamps, under an archive label.
            archived=event['name']+' (saved offline '+same_name['key']+')'
            db.execute('UPDATE registration_events SET name=? WHERE id=?',(archived,same_name['id']))
        if not db.execute('SELECT 1 FROM registration_events WHERE active=1').fetchone():
            active = 1
        else:
            active = 0
        all_fields = ('key',)+fields+('created_at','active')
        values = dict(event, active=active)
        cursor = db.execute('INSERT INTO registration_events('+','.join(all_fields)+') VALUES ('+','.join('?' for _ in all_fields)+')', tuple(values[field] for field in all_fields))
        event_id = cursor.lastrowid
    if directory:
        churches = directory.get('churches', [])
        if not isinstance(churches, list) or len(churches)>10000:
            raise ValueError('Invalid district directory.')
        db.execute('DELETE FROM sheet_accounts_cache')
        for i, church in enumerate(churches, 1):
            db.execute('INSERT INTO sheet_accounts_cache VALUES (?,?,?,?,?,?)',
                       (i, church.get('pastor',''), church.get('area',''), church.get('church_id',''),
                        church.get('address',''), 'Area Overseer' if church.get('role')=='area_overseer' else 'Pastor'))
    return event_id


def website_active_event():
    result=response_json(website_request('GET','/events'))
    events=result.get('events')
    if not isinstance(events,list):raise ValueError('The website returned an invalid event list.')
    active=[event for event in events if event.get('active') and not event.get('deleted_at')]
    if len(active)!=1:
        raise ValueError('The website must have exactly one active registration event. Ask its administrator to activate the event there, then retry.')
    if not exchange.UUID.fullmatch(str(active[0].get('key',''))):raise ValueError('The website returned an invalid active event identity.')
    return active[0]


def authorize_website(address,password):
    settings=load_settings()
    address=address.strip().rstrip('/')
    parsed=urlsplit(address)
    if parsed.scheme!='https' or not parsed.hostname or parsed.path or parsed.query or parsed.fragment or parsed.username:
        raise ValueError('Enter the website HTTPS origin without a path.')
    result=response_json(website_request('POST','/enroll',json=dict(laptop_id=settings['laptop_id'],
        label='IOWO registration laptop',admin_password=password),website_url=address))
    token=result.get('access_token','')
    if not isinstance(token,str) or not re.fullmatch(r'[a-f0-9]{64}',token):
        raise ValueError('The website did not return valid laptop authorization.')
    settings.update(website_url=address,website_token=token,
                    website_admin_password_hash=generate_password_hash(password),
                    website_admin_password_origin=address)
    save_settings(settings)
    audit('website_authorized');get_db().commit()


def setup_website_event(address=None,password=None):
    """One explicitly requested first-setup action: authorize, fetch, verify, merge."""
    if address is not None:authorize_website(address,password)
    previous=event_current()
    event=website_active_event()
    prepared=prepare_website_download(event['key'])
    counts=apply_website_download(prepared['batch'],initial_setup=True)
    preserved=get_db().execute("SELECT COUNT(*) FROM event_attendees WHERE event_id=? AND complete=1 AND deleted_at=''",(previous['id'],)).fetchone()[0] if previous and previous['key']!=event['key'] else 0
    message='Website active event downloaded: '+event['name']
    if preserved:message+='; '+str(preserved)+' earlier offline registrations were preserved separately, without changing their event identity.'
    return dict(ok=True,event=event['name'],message=message,preserved_previous=preserved,**counts)


@app.errorhandler(ValueError)
def offline_value_error(exc):
    get_db().rollback()
    return jsonify(ok=False, error=str(exc)), 400


@app.errorhandler(requests.RequestException)
def offline_network_error(exc):
    get_db().rollback()
    return jsonify(ok=False, error=network_error_message(exc)), 503


@app.errorhandler(HTTPException)
def registration_http_error(exc):
    # Phone saves must show the actual validation/access error rather than
    # treating an HTML error page as an unexplained connection failure.
    if request.method=='POST' and request.path.startswith('/event-registration/'):
        return jsonify(ok=False,error=exc.description),exc.code
    return exc


@app.get('/offline/sync')
def sync_page():
    require_laptop()
    if not event_admin():
        return redirect(url_for('event_registration', tab='admin'))
    active=event_current()
    events = [dict(active)] if active else []
    for event in events:
        event['pending'] = len(pending_records(event['id']))
    settings = load_settings()
    conflicts = []
    for row in get_db().execute('SELECT * FROM offline_conflicts ORDER BY created_at'):
        item = dict(row)
        item['local'] = json.loads(item['local_json'])
        item['remote'] = json.loads(item['remote_json'])
        item['fields'] = json.loads(item['fields_json'])
        conflicts.append(item)
    activity = [dict(row) for row in get_db().execute('SELECT * FROM offline_activity ORDER BY id DESC LIMIT 40')]
    return render_template('sync.html', csrf=event_csrf(), events=events, conflicts=conflicts,
                           website_url=settings['website_url'], connected=bool(settings.get('website_token')),
                           remote_events=[], activity=activity,active=dict(active) if active else None)


def transfer_report(stage, completed=None, total=None, name='', outcome=''):
    token=getattr(g,'transfer_progress_token',None)
    if not token:return
    with _progress_lock:
        state=_transfer_progress[token]
        state.update(stage=stage,current_name=name,updated=time.monotonic())
        if completed is not None:state['completed']=completed
        if total is not None:state['total']=total
        if outcome:
            state['recent'].append(dict(name=name,outcome=outcome))
            state['recent']=state['recent'][-100:]


def transfer_records(records, stage, outcome='Processed'):
    total=len(records)
    transfer_report(stage,0,total)
    for index,record in enumerate(records):
        person=record.get('record',record)
        name=person.get('name') or person.get('ticket_key') or 'Registration'
        transfer_report(stage,index,total,name)
        yield record
        transfer_report(stage,index+1,total,name,outcome)


def tracked_transfer(function):
    @wraps(function)
    def wrapped(*args,**kwargs):
        require_laptop();event_guard(admin=True)
        token=request.form.get('progress_token','')
        if token:
            if not exchange.UUID.fullmatch(token):abort(400)
            with _progress_lock:
                now=time.monotonic()
                for old in list(_transfer_progress):
                    if now-_transfer_progress[old]['updated']>3600:del _transfer_progress[old]
                if token in _transfer_progress:abort(409)
                if len(_transfer_progress)>=128:raise ValueError('Too many recent transfers. Wait before trying again.')
                _transfer_progress[token]=dict(owner=session.get('event_csrf'),updated=now,stage='Preparing requested action',
                    completed=0,total=None,current_name='',recent=[],done=False,failed=False)
            g.transfer_progress_token=token
        try:
            response=function(*args,**kwargs)
            if token:
                with _progress_lock:
                    _transfer_progress[token].update(done=True,failed=isinstance(response,tuple) and response[1]>=400)
            return response
        except Exception:
            if token:
                with _progress_lock:_transfer_progress[token].update(done=True,failed=True)
            raise
    return wrapped


@app.get('/offline/sync/progress/<token>')
def sync_transfer_progress(token):
    # Local status only: polling never contacts the website or retries transfers.
    require_laptop();event_guard(admin=True)
    with _progress_lock:
        state=_transfer_progress.get(token)
        if not state or state['owner']!=session.get('event_csrf'):abort(404)
        return jsonify(ok=True,**{key:value for key,value in state.items() if key not in ('owner','updated')})


@app.post('/offline/sync/connect')
@tracked_transfer
def sync_connect():
    require_laptop()
    event_guard(admin=True)
    return jsonify(setup_website_event(request.form.get('website_url',''),request.form.get('website_password','')))


@app.post('/offline/sync/events')
def sync_events():
    require_laptop()
    event_guard(admin=True)
    event=website_active_event()
    audit('website_events_requested')
    get_db().commit()
    return jsonify(ok=True, events=[event])


@app.post('/offline/sync/link-event')
def sync_link_event():
    require_laptop()
    event_guard(admin=True)
    if request.form.get('confirm')!='LINK':
        raise ValueError('Confirm that these are the same convention before linking.')
    local = get_db().execute("SELECT * FROM registration_events WHERE id=? AND deleted_at=''", (request.form.get('event_id',type=int),)).fetchone()
    remote = next((event for event in load_settings().get('remote_events',[]) if event['key']==request.form.get('event_key')), None)
    if not local or not remote:
        raise ValueError('Find website events first, then select the local and website event.')
    if local['key']==remote['key']:
        return jsonify(ok=True,message='These events are already linked.')
    if local['kind']!=remote['kind'] or local['start_date'][:4]!=remote['start_date'][:4]:
        raise ValueError('Only the same event type and year can be linked.')
    db=get_db()
    db.execute('BEGIN IMMEDIATE')
    try:
        if db.execute('SELECT 1 FROM registration_events WHERE key=?',(remote['key'],)).fetchone():
            raise ValueError('The website event already exists locally. Review the two local event collections before combining them.')
        if db.execute('SELECT 1 FROM event_attendees WHERE event_id=? AND complete=0',(local['id'],)).fetchone():
            raise ValueError('Finish or cancel unfinished registration forms before linking this event.')
        if db.execute('''SELECT 1 FROM offline_sync_records s JOIN event_attendees a ON a.key=s.ticket_key
            WHERE a.event_id=? AND s.baseline_json IS NOT NULL LIMIT 1''',(local['id'],)).fetchone():
            raise ValueError('This collection already has synchronized registrations. Its event identity cannot be reassigned.')
        db.execute('UPDATE registration_events SET key=?,updated_at=? WHERE id=?', (remote['key'],utc_now_iso(),local['id']))
        db.execute('DELETE FROM offline_sync_batches WHERE event_key=?',(local['key'],))
        audit('local_event_linked',detail=local['key']+' -> '+remote['key'])
        db.commit()
        return jsonify(ok=True,message='Event linked locally. Ticket IDs, photos, creation times and local attendee numbers are unchanged. Download or upload remains manual.')
    except Exception:
        db.rollback()
        raise


@app.post('/offline/sync/download/prepare')
@tracked_transfer
def sync_download_prepare():
    require_laptop()
    event_guard(admin=True)
    event_key = website_active_event()['key']
    prepared=prepare_website_download(event_key)
    session['download_batch']=prepared['batch']
    return jsonify(prepared)


def prepare_website_download(event_key):
    if not exchange.UUID.fullmatch(event_key):
        raise ValueError('Select a website event.')
    if not _transfer_lock.acquire(blocking=False):
        raise ValueError('Another manual transfer is in progress.')
    try:
        result = response_json(website_request('GET', '/events/'+event_key+'/snapshot'))
        if result.get('protocol')!=1 or result.get('event',{}).get('key')!=event_key or not isinstance(result.get('records'),list):
            raise ValueError('Website snapshot does not match this event/protocol.')
        expected = result.pop('snapshot_hash', '')
        if exchange.digest(result)!=expected:
            raise ValueError('Website snapshot checksum did not match.')
        if len(result['records'])>100000:
            raise ValueError('Snapshot is too large.')
        for record in result['records']:
            # Preserve historical website marks without inventing physical-print
            # confirmation for records created before that field existed.
            exchange.validate_record(record, event_key, strict_status=False)
        transfer_report('Downloading and verifying event artwork',0,None)
        download_image(result['event']['background'])
        for record in transfer_records(result['records'],'Downloading and verifying registrations'):
            if not record.get('deleted_at'):download_image(record['photo'])
        current = get_db().execute('SELECT updated_at FROM registration_events WHERE key=?',(event_key,)).fetchone()
        result['local_event_updated_at'] = current['updated_at'] if current else None
        batch = uuid.uuid4().hex
        get_db().execute('INSERT INTO offline_sync_batches VALUES (?,?,?,?,?)', (batch,'download',event_key,exchange.canonical(result),utc_now_iso()))
        get_db().commit()
        return dict(ok=True,batch=batch,count=len(result['records']),event=result['event']['name'],
                    tombstones=len(result.get('tombstones',[])),message='Active website event and images verified. Confirm to merge registrations and apply its design/directory.')
    finally:
        _transfer_lock.release()


@app.post('/offline/sync/download/apply')
@tracked_transfer
def sync_download_apply():
    require_laptop()
    event_guard(admin=True)
    batch = request.form.get('batch')
    if request.form.get('confirm')!='yes' or batch!=session.get('download_batch'):
        abort(400)
    counts=apply_website_download(batch)
    session.pop('download_batch',None)
    return jsonify(ok=True,**counts)


def apply_website_download(batch, *, initial_setup=False):
    saved = get_db().execute("SELECT * FROM offline_sync_batches WHERE key=? AND kind='download'", (batch,)).fetchone()
    if not saved:
        raise ValueError('Prepare the download again.')
    payload = json.loads(saved['payload_json'])
    if not payload['event'].get('active') or payload['event'].get('deleted_at'):
        raise ValueError('This snapshot is not the website active event. Prepare a new download.')
    if initial_setup:create_backup()
    counts = dict(downloaded=0,updated=0,unchanged=0,conflicting=0)
    db = get_db()
    db.execute('BEGIN IMMEDIATE')
    try:
        existing = db.execute('SELECT updated_at FROM registration_events WHERE key=?',(saved['event_key'],)).fetchone()
        if (existing['updated_at'] if existing else None)!=payload['local_event_updated_at']:
            raise ValueError('The local event changed after preview. Prepare the download again.')
        event_id = import_event(payload['event'], payload.get('directory'),authoritative=True)
        db.execute('UPDATE registration_events SET active=0 WHERE active=1')
        db.execute("UPDATE registration_events SET active=1,deleted_at='' WHERE id=?",(event_id,))
        db.execute('DELETE FROM offline_sync_batches WHERE event_key<>?',(saved['event_key'],))
        for remote in transfer_records(payload['records'],'Merging registrations into laptop'):
            row = db.execute('SELECT * FROM event_attendees WHERE key=?',(remote['key'],)).fetchone()
            if row:
                local = local_document(row, saved['event_key'])
                if row['event_id']!=event_id or not row['complete']:
                    remember_conflict(local,remote,['event_or_draft_conflict'])
                    counts['conflicting']+=1
                    continue
                merged, fields = exchange.merge_record(baseline_for(row['key']),local,remote)
                if fields:
                    remember_conflict(local,remote,fields)
                    counts['conflicting']+=1
                    continue
                changed = exchange.content(local)!=exchange.content(merged)
                write_local(merged,event_id)
                counts['updated' if changed else 'unchanged']+=1
            elif remote.get('deleted_at'):
                continue
            else:
                write_local(remote,event_id)
                counts['downloaded']+=1
            save_baseline(remote)
            db.execute('DELETE FROM offline_conflicts WHERE ticket_key=?',(remote['key'],))
        tombstones=payload.get('tombstones',[])
        deletion_records=transfer_records(tombstones,'Reviewing website deletion notices') if tombstones else []
        for remote in deletion_records:
            row = db.execute("SELECT * FROM event_attendees WHERE key=? AND deleted_at=''",(remote['ticket_key'],)).fetchone()
            if row:
                remember_conflict(local_document(row),remote,['remote_deleted'])
                counts['conflicting']+=1
        audit('manual_download',detail=exchange.canonical(counts))
        db.execute('DELETE FROM offline_sync_batches WHERE key=?',(batch,))
        db.commit()
        settings=load_settings()
        settings['website_event_key']=saved['event_key']
        settings['website_event_downloaded_at']=utc_now_iso()
        settings.setdefault('desktop_setup',{})['event']=dict(status='done',event_key=saved['event_key'],at=utc_now_iso())
        settings['desktop_setup']['sync']=dict(status='done',at=utc_now_iso())
        save_settings(settings)
        return counts
    except Exception:
        db.rollback()
        raise


@app.post('/offline/sync/upload/prepare')
@tracked_transfer
def sync_upload_prepare():
    require_laptop()
    event_guard(admin=True)
    event = event_current()
    if request.form.get('event_id',type=int) not in (None,event['id'] if event else None):
        raise ValueError('Uploads use only the downloaded active website event.')
    if not event:
        abort(404)
    pending = pending_records(event['id'])
    records = []
    for item in transfer_records(pending,'Preparing upload preview'):
        if get_db().execute('SELECT 1 FROM offline_conflicts WHERE ticket_key=?',(item['record']['key'],)).fetchone():
            continue
        identity = exchange.digest(item)
        old = get_db().execute('SELECT * FROM offline_upload_operations WHERE ticket_key=? AND payload_hash=?', (item['record']['key'],identity)).fetchone()
        if old:
            body = json.loads(old['payload_json'])
        else:
            body = dict(item,operation_id=uuid.uuid4().hex)
            get_db().execute('INSERT INTO offline_upload_operations VALUES (?,?,?,?)',
                             (item['record']['key'],identity,body['operation_id'],exchange.canonical(body)))
        records.append(body)
    batch = uuid.uuid4().hex
    get_db().execute('INSERT INTO offline_sync_batches VALUES (?,?,?,?,?)',(batch,'upload',event['key'],exchange.canonical(records),utc_now_iso()))
    get_db().commit()
    session['upload_batch'] = batch
    return jsonify(ok=True,batch=batch,count=len(records),blocked=len(pending)-len(records),
                   records=[dict(name=item['record']['name'],created_at=item['record']['created_at'],
                                 action='Delete' if item['record']['deleted_at'] else 'Update' if item['base'] else 'Add',
                                 paid=bool(item['record']['paid'])) for item in records])


@app.post('/offline/sync/upload/run')
@tracked_transfer
def sync_upload_run():
    require_laptop()
    event_guard(admin=True)
    batch = request.form.get('batch')
    if request.form.get('confirm')!='yes' or batch!=session.get('upload_batch'):
        abort(400)
    saved = get_db().execute("SELECT * FROM offline_sync_batches WHERE key=? AND kind='upload'",(batch,)).fetchone()
    if not saved:
        raise ValueError('Prepare the upload again.')
    if not _transfer_lock.acquire(blocking=False):
        return jsonify(ok=False,error='Another manual transfer is in progress.'),409
    counts = dict(acknowledged=0,failed=0,conflicting=0,errors=[])
    try:
        for body in transfer_records(json.loads(saved['payload_json']),'Uploading registrations and verifying acknowledgements',outcome=''):
            record = body['record']
            try:
                # A staged preview is immutable; changed registrations require a fresh preview.
                current = get_db().execute('SELECT * FROM event_attendees WHERE key=?',(record['key'],)).fetchone()
                if not current or exchange.content(local_document(current))!=exchange.content(record):
                    raise ValueError('Changed after preview; prepare a new upload.')
                filename = record['photo']
                photo = event_asset_path(filename).read_bytes()
                if hashlib.sha256(photo).hexdigest()+'.png'!=filename:
                    raise ValueError('Local photo checksum failed.')
                response_json(website_request('POST','/assets/'+filename,data=photo,headers={'Content-Type':'image/png'}))
                response = website_request('POST','/events/'+saved['event_key']+'/records',json=body)
                result = response_json(response)
                remote = result['record']
                if remote['key']!=record['key'] or remote['event_key']!=record['event_key'] or remote['created_at']!=record['created_at'] or result.get('operation_id')!=body['operation_id']:
                    raise ValueError('Website acknowledgement identity does not match.')
                db = get_db()
                db.execute('BEGIN IMMEDIATE')
                current = db.execute('SELECT * FROM event_attendees WHERE key=?',(record['key'],)).fetchone()
                if current:
                    local = local_document(current)
                    merged,fields = exchange.merge_record(record,local,remote)
                    if fields:
                        remember_conflict(local,remote,fields)
                        counts['conflicting']+=1
                    else:
                        write_local(merged,current['event_id'])
                    save_baseline(remote,origin=record.get('origin','offline'))
                audit('upload_acknowledged',record['key'])
                db.commit()
                counts['acknowledged']+=1
                transfer_report('Uploading registrations and verifying acknowledgements',name=record['name'],outcome='Acknowledged by website')
            except (ValueError,requests.RequestException,OSError) as exc:
                get_db().rollback()
                result = getattr(exc,'result',{})
                if result.get('code')=='CONFLICT':
                    row=get_db().execute('SELECT * FROM event_attendees WHERE key=?',(record['key'],)).fetchone()
                    if row:
                        remember_conflict(local_document(row),result.get('remote'),result.get('fields',[]))
                        get_db().commit()
                    counts['conflicting']+=1
                else:
                    counts['failed']+=1
                counts['errors'].append(record['name']+': '+(str(exc) if isinstance(exc,ValueError) else 'Connection/image operation failed; retry manually.'))
                transfer_report('Uploading registrations and verifying acknowledgements',name=record['name'],outcome='Needs review' if result.get('code')=='CONFLICT' else 'Failed — retry manually')
        audit('manual_upload',detail=exchange.canonical({k:v for k,v in counts.items() if k!='errors'}))
        get_db().execute('DELETE FROM offline_sync_batches WHERE key=?',(batch,))
        get_db().commit()
        session.pop('upload_batch',None)
        return jsonify(ok=True,**counts)
    finally:
        _transfer_lock.release()


@app.post('/offline/conflicts/<key>')
def resolve_conflict(key):
    require_laptop()
    event_guard(admin=True)
    conflict = get_db().execute('SELECT * FROM offline_conflicts WHERE ticket_key=?',(key,)).fetchone()
    row = get_db().execute('SELECT * FROM event_attendees WHERE key=?',(key,)).fetchone()
    if not conflict or not row:
        abort(404)
    local = local_document(row)
    previous = json.loads(conflict['local_json'])
    remote = json.loads(conflict['remote_json'])
    if exchange.content(local)!=exchange.content(previous):
        return jsonify(ok=False,error='Local registration changed. Download again before resolving.'),409
    if request.form.get('confirm')!='yes':
        abort(400)
    choice = request.form.get('choice')
    fields = json.loads(conflict['fields_json'])
    if choice not in ('website','laptop'):
        raise ValueError('Choose the website or laptop version.')
    if 'remote_deleted' in fields:
        if choice!='website':
            raise ValueError('A website-deleted ticket cannot be silently recreated. Keep this conflict for review or accept deletion.')
        remote = dict(local,deleted_at=remote.get('deleted_at') or utc_now_iso())
    if not remote or not remote.get('key'):
        raise ValueError('No complete website version is available. Download again for review.')
    db = get_db()
    db.execute('BEGIN IMMEDIATE')
    try:
        if choice=='website':
            write_local(remote,row['event_id'])
        elif any(local.get(field)!=remote.get(field) for field in exchange.IDENTITY_FIELDS):
            raise ValueError('Ticket identity and creation time cannot be overwritten. Use the website version or review the source data.')
        save_baseline(remote,origin=local.get('origin','offline'))
        db.execute('DELETE FROM offline_conflicts WHERE ticket_key=?',(key,))
        audit('conflict_resolved_'+choice,key)
        db.commit()
        return jsonify(ok=True,message='Resolution saved locally. Upload is still manual.' )
    except Exception:
        db.rollback()
        raise


@app.get('/event-registration/admin/delegate/<key>')
def event_delegate_details(key):
    if not event_admin():
        abort(403)
    person=event_attendee(key,admin=True)
    fields=('number','name','birthday','contact','area','church','address','pastor','created_at','paid','printed','physical_printed','released')
    return jsonify(ok=True,delegate={field:person[field] for field in fields},meals=[],audit=[])


@app.post('/event-registration/admin/delete/<key>')
def event_delete_attendee(key):
    event_guard(admin=True)
    if request.form.get('confirm')!='yes':
        abort(400)
    person=event_attendee(key,admin=True)
    changed=get_db().execute("UPDATE event_attendees SET deleted_at=?,updated_at=?,revision=revision+1 WHERE key=? AND revision=? AND deleted_at=''",
                             (utc_now_iso(),utc_now_iso(),key,request.form.get('revision',type=int)))
    get_db().commit()
    if not changed.rowcount:
        return jsonify(ok=False,error='Registration changed. Refresh before deleting.'),409
    return jsonify(ok=True,pending_deletions=0)


@app.post('/event-registration/admin/event/<int:event_id>/delete')
def event_delete_event(event_id):
    event_guard(admin=True)
    if request.form.get('confirm')!='yes' or not event_password_matches(request.form.get('password','')):
        abort(403)
    if get_db().execute('SELECT 1 FROM event_attendees WHERE event_id=?',(event_id,)).fetchone():
        raise ValueError('Keep events that contain registrations. Select another event instead; registrations must remain available for synchronization.')
    changed=get_db().execute('DELETE FROM registration_events WHERE id=? AND updated_at=?',(event_id,request.form.get('updated_at')))
    get_db().commit()
    if not changed.rowcount:
        return jsonify(ok=False,error='Event changed. Reload before deleting.'),409
    return jsonify(ok=True,redirect=url_for('event_registration',tab='admin'))


@app.post('/offline/events/<int:event_id>/activate')
def activate_local_event(event_id):
    event_guard(admin=True)
    event=get_db().execute("SELECT * FROM registration_events WHERE id=? AND deleted_at=''",(event_id,)).fetchone()
    if not event:
        abort(404)
    get_db().execute('UPDATE registration_events SET active=0 WHERE active=1')
    get_db().execute('UPDATE registration_events SET active=1,updated_at=? WHERE id=?',(utc_now_iso(),event_id))
    get_db().commit()
    return jsonify(ok=True)


def create_backup():
    root=Path(data_path())
    folder=Path(load_settings().get('backup_directory') or root/'backups')
    if load_settings().get('backup_directory') and not folder.is_dir():
        raise ValueError('The selected backup folder is unavailable. Reconnect the drive or choose another folder in Guided setup.')
    folder.mkdir(exist_ok=True)
    name='offline-registration-'+datetime.now(PH_TZ).strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]+'.zip'
    destination=folder/name
    with tempfile.TemporaryDirectory(prefix='iowo-backup-') as directory:
        snapshot=Path(directory)/'registration.db'
        with closing(sqlite3.connect(snapshot)) as target:
            get_db().backup(target)
        with closing(sqlite3.connect(snapshot)) as saved:
            names={row[0] for row in saved.execute("SELECT photo FROM event_attendees WHERE photo<>'' UNION SELECT background FROM registration_events WHERE background<>''")}
        with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED) as archive:
            archive.write(snapshot,'registration.db')
            hashes={}
            for filename in sorted(names):
                path=event_asset_path(filename)
                if not path.is_file():
                    raise ValueError('Cannot complete backup: a referenced source image is missing.')
                hashes[filename]=hashlib.sha256(path.read_bytes()).hexdigest()
                archive.write(path,'event_assets/'+filename)
            archive.writestr('manifest.json',exchange.canonical(dict(format=1,created_at=utc_now_iso(),images=hashes)))
    return destination


@app.post('/offline/backup')
def local_backup():
    require_laptop()
    event_guard(admin=True)
    path=create_backup()
    audit('local_backup',detail=path.name)
    get_db().commit()
    return send_file(path,as_attachment=True,download_name=path.name,mimetype='application/zip')


def validate_backup(path):
    with zipfile.ZipFile(path) as archive:
        members=archive.infolist()
        if sum(item.file_size for item in members)>4*1024**3 or len(members)>100000:
            raise ValueError('Backup exceeds the supported recovery size.')
        allowed={'registration.db','manifest.json'}
        for item in members:
            if item.filename not in allowed and not (item.filename.startswith('event_assets/') and exchange.ASSET.fullmatch(item.filename.removeprefix('event_assets/'))):
                raise ValueError('Backup contains an unexpected path.')
        if len({item.filename for item in members})!=len(members):
            raise ValueError('Backup contains duplicate paths.')
        manifest=json.loads(archive.read('manifest.json'))
        if manifest.get('format')!=1:
            raise ValueError('Unsupported backup version.')
        for filename,expected in manifest['images'].items():
            if not exchange.ASSET.fullmatch(filename) or hashlib.sha256(archive.read('event_assets/'+filename)).hexdigest()!=expected or filename[:-4]!=expected:
                raise ValueError('Backup image checksum failed.')
        with tempfile.TemporaryDirectory(prefix='iowo-check-') as directory:
            db_path=Path(directory)/'registration.db'
            db_path.write_bytes(archive.read('registration.db'))
            with closing(sqlite3.connect(db_path.as_uri()+'?mode=ro',uri=True)) as saved:
                if saved.execute('PRAGMA quick_check').fetchone()[0]!='ok':
                    raise ValueError('Backup database integrity check failed.')
                if not {'registration_events','event_attendees','offline_sync_records'} <= {row[0] for row in saved.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
                    raise ValueError('This is not an offline registration backup.')
                referenced = {row[0] for row in saved.execute("SELECT photo FROM event_attendees WHERE photo<>'' UNION SELECT background FROM registration_events WHERE background<>''")}
                if not referenced <= set(manifest['images']):
                    raise ValueError('Backup is missing a referenced source image.')
    return manifest


@app.post('/offline/restore')
def stage_restore():
    require_laptop()
    event_guard(admin=True)
    if request.form.get('confirm')!='RESTORE':
        raise ValueError('Enter RESTORE to stage recovery.')
    upload=request.files.get('backup')
    if not upload:
        raise ValueError('Choose an offline registration backup ZIP.')
    # Large backups are selected in the launcher instead of passing the photo request limit.
    pending=Path(data_path('restore-pending.zip'))
    candidate=pending.with_suffix('.'+uuid.uuid4().hex+'.tmp')
    try:
        upload.save(candidate)
        validate_backup(candidate)
        create_backup()
        os.replace(candidate,pending)
    finally:
        candidate.unlink(missing_ok=True)
    return jsonify(ok=True,message='Recovery staged. Close and reopen the laptop application to apply it safely.')


@app.get('/offline/activity.csv')
def activity_export():
    require_laptop()
    if not event_admin():
        abort(403)
    import csv
    output=io.StringIO()
    writer=csv.writer(output)
    writer.writerow(['Occurred at','Action','Ticket key','Station','Detail'])
    for row in get_db().execute('SELECT occurred_at,action,ticket_key,station,detail FROM offline_activity ORDER BY id'):
        writer.writerow(["'"+str(value) if str(value).startswith(('=','+','-','@')) else value for value in row])
    return send_file(io.BytesIO(output.getvalue().encode('utf-8-sig')),mimetype='text/csv',as_attachment=True,download_name='registration-activity.csv')


_original_details=app.view_functions['event_details']


@wraps(_original_details)
def checked_registration_details():
    event_guard()
    active=event_current()
    if active and request.form.get('duplicate_confirm')!='yes':
        bare=lambda value: re.sub(r'^(?:(?:ptr\.|rev\.)\s*|(?:pastor|ptr|rev|reverend)\s+)+','', ' '.join(value.split()),flags=re.I).casefold()
        for row in get_db().execute("SELECT key,name FROM event_attendees WHERE event_id=? AND birthday=? AND complete=1 AND deleted_at=''",(active['id'],request.form.get('birthday',''))):
            if row['key']!=request.form.get('form_key') and bare(row['name'])==bare(request.form.get('name','')):
                return jsonify(ok=False,code='POSSIBLE_DUPLICATE',error='A registration with this name and birthday already exists. Check the attendee list. If this is a different person, confirm the duplicate review below.'),409
    return _original_details()


app.view_functions['event_details']=checked_registration_details

