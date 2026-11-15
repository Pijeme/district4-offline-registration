# Agreed implementation

Version 0.2.3 embeds the existing Flask registration/admin screens in a WebView2
Windows application. The laptop does not open an external browser. Only phones
use browser access. The former Tk interface remains for historical preview checks.

The software requires a six-letter password with Show/Hide controls. Existing
passwords must be entered before they can be replaced during upgrade. Guided
setup requires storage, password and a verified website-event download; hotspot, firewall,
phone/camera preparation, backups, printer and manual sync can be skipped and
completed later. All choices are stored in runtime settings, not the installation.
The first website sign-in downloads its active event automatically. Event editing, creation, selection and linking are blocked offline. Completed setup steps are disabled and advance automatically; unfinished steps stay active.

The authenticated desktop gateway listens on loopback only at a private dynamic
port, with Host validation, CSRF and per-launch signed login cookies. It grants
desktop privilege through an internal WSGI flag, never through request headers.
Phone listeners serve the unprivileged core through HTTPS. Cookie names and
transport flags are separated. TLS handshakes occur in bounded worker threads,
so a speculative TCP connection cannot block the listener's accept loop.

On every launch: show the supplied splash artwork with real animated progress;
check storage/event/assets, attempt Windows Mobile Hotspot startup without
restarting a hotspot already in use, detect its real address, prepare local HTTPS,
start the local server and prepare Wi-Fi/page QR codes. Printing failures do not
block registration. No startup operation contacts the website.

All phones use one laptop database. The welcome page offers Register a Delegate
and password-protected Admin. Laptop/mobile admins retain the existing action
display selector. Printing remains manual. No meal-scanner functionality.

The companion preserves event/ticket keys and original UTC creation timestamps.
Merged lists use original creation order. Existing local and website sequence
numbers remain stable references; the website's number is recorded separately
because disconnected systems can allocate the same sequence number.

Manual download/upload use a dedicated HTTPS bearer API on the website, separate
from Google and scanner credentials. Upload preview/confirmation, durable
operation IDs/receipts, three-way comparison, explicit deletion/conflict review,
and source-image checksum verification protect against interrupted transfers.

Website changes are prepared in the existing repository and copied into
website_integration. The API was backed up and deployed via the existing GitHub/Contabo service workflow at commit f68d1a6; its public endpoint returns 401 JSON until authorized.

Public starter artwork remains only for packaged rendering tests. Fresh installs
create no local event. Existing runtime data is preserved. Runtime data defaults
to %LOCALAPPDATA%\IOWO District4 Offline.

Implemented: embedded startup/workspace, certificates, recovery, 39 isolated tests,
browser verification, standalone Windows packaging and deployment documentation.
See VALIDATION.md for the checks completed and the remaining physical equipment /
production deployment checks. The website API is deployed; actual user-authorized pairing and physical device checks remain.

The header device counter reads Windows GetTetheringClients in a bounded background
check. It counts actual hotspot associations and shows Windows-provided hostnames
or an explicit unnamed-device fallback. The list is available only to the unlocked
laptop workspace and remains in memory, separate from attendee data and sync.

Bulk Print selection excludes physical_printed=1 on both website and companion.
Hidden rows are not printed, selected counts consider eligible visible rows, and
live updates prune newly printed tickets. Individual Print links retain manual
reprint capability. The website change is deployed at b374100.
