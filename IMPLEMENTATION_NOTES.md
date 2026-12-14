# Agreed implementation

Version 0.2.6 embeds the existing Flask registration/admin screens in a WebView2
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
check storage/event/assets, prepare All Wi-Fi or the later saved local network,
detect its real address, prepare local HTTPS,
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

Version 0.2.4 reduces Connect phones to Join network / Open registration, with
certificate preparation available in advanced help. The local listener can use
the laptop hotspot, physical LAN, shared Wi-Fi, or a phone hotspot; adapter choices
are verified against current Windows addresses before binding. Firewall checks
are scoped to that selected address. Shared network modes never enable Windows
Mobile Hotspot, and a missing saved adapter never blocks laptop startup.
Desktop-only Admin buttons reuse the existing transfer forms and preview/
confirmation endpoints. Loading Admin does not contact the website. Automated
coverage now includes 42 isolated tests and the embedded transfer/mode checks.

Version 0.2.5 applies a phone network selection immediately, including adapter
changes. Codes are hidden while switching, after a failed mismatched selection,
and for a different selected address. QR requests carry the connection mode,
address and a per-preparation revision; late requests for previous connections
are rejected. Native WLAN reads the selected adapter's connected profile without
plaintext export files. Personal/open Wi-Fi join codes are available when Windows
permits sharing; enterprise/encrypted/unavailable keys show manual instructions.
Passwords remain in memory and never enter state responses or runtime settings.
LAN always uses its selected Ethernet address and never a laptop-hotspot join QR.

Version 0.2.6 places All Wi-Fi first and marks it Recommended. The first opening
after this update prefers All Wi-Fi over the earlier saved hotspot default,
without reusing that hotspot's address. Subsequent deliberate mode selections
remain saved. Missing Wi-Fi stays optional for laptop use and never enables a
hotspot as a fallback. Website exchange remains manual.

The header device counter reads Windows GetTetheringClients in a bounded background
check. It counts actual hotspot associations and shows Windows-provided hostnames
or an explicit unnamed-device fallback. The list is available only to the unlocked
laptop workspace and remains in memory, separate from attendee data and sync.

Bulk Print selection excludes physical_printed=1 on both website and companion.
Hidden rows are not printed, selected counts consider eligible visible rows, and
live updates prune newly printed tickets. Individual Print links retain manual
reprint capability. The website change is deployed at b374100.
