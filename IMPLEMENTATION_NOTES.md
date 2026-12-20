# Agreed implementation

Version 0.3.7 adds a laptop-only Finance tab with an editable PHP registration
amount, all-paid delegate counts and registration receipts by area, and a church
contribution list drawn from the cached directory and event registrations.
Amounts use integer centavos, save per event, reject concurrent overwrites, and
are included in existing database backups. Website transfers retain their current
attendee-only scope. PDF export includes saved breakdowns and combined receipts.
Finance editing requires the website event-admin password: explicit website
verification caches only a local salted hash, then offline unlocks last 15 minutes.
No credentials or records are packaged. The new workflow tests and publishes the
matching update/source; the user installs it through App updates. The installed
0.3.6 application stays unchanged during this release work. Confirmed print-job
items and fully confirmed batches are hidden from the pending list while saved
confirmations and immutable attempt history remain retained.

Version 0.3.6 adds an owned native printer dialog above the desktop
and a Release selected action with individual/select-all checkboxes. Only paid,
physically printed, unreleased IDs are eligible. A named handover confirmation
precedes the existing per-attendee status requests; conflicts stay pending for
manual retry. The 0.3.5 paper-form correction and fixed ID layout are retained.
The tested changes are packaged and installed locally as version 0.3.6.
No new public release is published by this local installation.

The preceding 0.3.5 correction retained the original 0.3.2 printer interface and fixed
position, with only the driver's paper-form handoff corrected. The configurable
Print alignment feature remains removed. Runtime registrations, payment,
physical-print/release confirmations and jobs are retained.

Version 0.3.6 embeds the existing Flask registration/admin screens in a WebView2
Windows application. The laptop does not open an external browser. Only phones
use browser access. The former Tk interface remains for historical preview checks.

Desktop printing now uses explicit native printer selection and a separate Windows
print-settings process. The administrator's Print action starts one immutable
batch; it is saved in offline_print_jobs and displayed in the Print jobs tab,
grouped by the printer actually selected in the dialog. Each retry/reprint is a
separate attempt and requires its own physical confirmation. Interrupted jobs are
shown for manual review and never replayed. Temporary rendered pages stay under
the runtime data folder and are removed after submission or cancellation.

Cancel print removes a complete tracked batch, preserving attendee/payment/print
and release statuses. It waits for any open native print dialog to finish before
removing a batch; already spooled pages are controlled in the Windows queue.
ID output is 93 x 141 mm across the native drawing bounds, browser print layout
and PNG DPI metadata, on separate 100 x 148 mm paper. An alignment correction of
0.5 mm left and up from center places the top/left at 3 mm and bottom/right at
4 mm. The native payload and both browser print paths share that placement;
downloaded artwork retains its original composition and physical dimensions.
Native validation reads the actual GDI device-context paper size, printable area
and precise pixel offsets after the print dialog and again per page. It rejects
wrong paper, landscape and clipping, without scaling the artwork or changing
global printer preferences. Managed PageSettings alone cannot establish the
driver's accepted sheet size: the Epson L1300 can retain an A4 device context
while a managed custom PaperSize says 100 x 148. Device offsets also avoid its
rounded HardMargin coordinates. The existing renderer and manual confirmations
are reused; a physical print and measurement remain necessary.

Manual transfer endpoints publish per-request local progress tokens. The shared
Admin/settings controls poll local status only, showing verified record counts,
current names and up to 100 recent activity entries. Snapshots with unknown totals
use indeterminate progress. Action filters also exclude delegates whose selected
payment, physical printing or release step is already confirmed.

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
