# IOWO District 4 Offline Registration

Windows laptop companion for delegate registration through the laptop's local
hotspot. Phones choose **Register a Delegate** or password-protected **Admin**.
The laptop displays Admin inside its own application window using WebView2. All devices
share one laptop database. Online exchange is **manual only**. There is no
automatic printing, Google connection, AI dependency, or meal-scanner module.

## Open or install

This repository contains source code. Executables, local verification reports,
screenshots, databases, backups, passwords and certificates are excluded from Git.
The website integration module and patch are included; the archived full website
application is kept outside version control.

For a fresh source checkout on Windows, prepare and build it with:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m PyInstaller IOWO-Offline.spec
```

Then use `Install.cmd`, or run `Run from source.cmd` to develop without building.
Microsoft WebView2 Runtime must be installed on the laptop.

To send the software to another Windows 10/11 x64 laptop, share just
**`dist\IOWO Offline Registration Setup 0.3.13.exe`**. This setup wizard installs the
application, Desktop and Start Menu shortcuts, and Windows Apps uninstall support.
It includes Microsoft's offline WebView2 installer and installs the runtime only
if missing. Python and a separate runtime download are not needed. No attendee
records, passwords, laptop settings or certificates from this laptop are included.
The recipient creates their own software password and signs into the website's
event-admin account for the first event download; that step needs internet access.
The latest full setup is 0.3.13. Install subsequent releases through **App updates**;
normal releases provide only the update installer.

- **Run immediately:** open `Start IOWO Offline Registration.cmd` or
  `dist\IOWO Offline Registration 0.3.15.exe`.
- **Install for your Windows user:** double-click `Install.cmd`. It copies the
  executable into your user Programs folder and creates Desktop/Start Menu
  shortcuts. Administrator installation rights and a separate Python installation
  are not required. Close the running app before installing an update.
- Microsoft WebView2 Runtime is required. `Install.cmd` checks it. It is already
  installed on this development laptop. If missing on another laptop, place the
  Microsoft x64 Evergreen Standalone Installer next to `Install.cmd` as
  `MicrosoftEdgeWebView2RuntimeInstallerX64.exe` and run installation again.
  Event startup does not download anything.
- **Develop/run source:** open `Run from source.cmd` after installing dependencies
  into `.venv` with `python -m pip install -r requirements-build.txt`.

This initial executable is unsigned. It does not install a Windows service or
change Windows network settings until you run the application and use its setup
controls. All Wi-Fi is the recommended first option and default preparation
method. It uses the laptop's connected Wi-Fi without enabling Mobile Hotspot.
After this update, a later deliberate network choice remains saved.

## App updates

Open **App updates** in the laptop sidebar. Choose **Check for updates**, review
the new version and release notes, then **Download update**. After verification,
choose **Install and restart** when registration and printing are finished.
Downloads show progress and can be cancelled. Installation creates a local
recovery backup and keeps attendee records, website authorization and settings.
Checks, downloads and installation are manual; opening the app never checks online.

Install the full 0.3.5 setup once on older laptops to add this feature. Later
releases use the smaller in-app update package. Until a stable public release is
published, the app reports that no public application updates are available.
See [UPDATES.md](UPDATES.md) for release publishing and recovery details.

## First opening

1. The splash checks local data and prepares the saved phone network (All Wi-Fi
   by default). It
   finishes even when optional phone or printer preparation remains unfinished.
2. Create/unlock the six-letter software password. Existing passwords remain valid
   during upgrade until you change them. Show/Hide controls are provided.
3. On first setup, sign in with the **website event-admin password**. This is the
   password that unlocks the website Event Registration Admin page. It is separate
   from the software password and is never saved. Internet is required once here.
4. That sign-in action automatically authorizes the laptop, downloads and verifies
   the website's single active event, directory, artwork and existing registrations,
   and prepares the offline copy. There is no event selector or local event editor.
5. Guided setup automatically advances past verified steps. Completed steps are
   greyed out and disabled; unfinished/skipped settings remain available. Phone,
   firewall, camera, backup and printer preparation can be completed or skipped.
6. Later openings use the cached event without contacting the website. After you
   finish the wizard, unlocking goes directly to embedded Admin. Reopen Guided
   setup for unfinished settings; use the main menu to change the password.

Event creation, editing, deletion, linking and activation are blocked by the
companion server as well as removed from the interface. Website changes become
available through a later explicit download of its active event. Registrations
for a different earlier event are preserved separately, never reassigned by name.
A recovery backup is created before the initial website event merge.

The laptop workspace is inside WebView2 and needs no manual laptop certificate
installation. Phones use their own local HTTPS listener, certificate preparation
and Windows firewall rule. No firewall rule exposes the private desktop listener.
A missing printer never blocks registration.

## Connected phone counter

The top-right counter beside the readiness badge shows devices currently connected
to this laptop's Windows hotspot. Click it to open the names and local connection
details inside the software. It includes connected devices even if their browser
is closed; this is not a browser-session or registration count.

The list refreshes automatically using a read-only Windows hotspot check. Windows
may not supply a phone name; those entries show "Unnamed device" with its address
and hardware identifier. A failed check shows "Devices unavailable" rather than
claiming nobody is connected. Device information is visible only after unlocking
and is not saved in registration data, logs or backups. No website is contacted.

## Connect Android and iPhone devices

The main application's **Connect phones** page supports **Laptop hotspot**,
**LAN**, **All Wi-Fi**, and **Phone hotspot**, following Studio's connection choices.
For LAN, connect the laptop by cable and phones to the router's Wi-Fi. For All
Wi-Fi, join the same trusted router on the laptop and phones. For Phone hotspot,
enable the phone hotspot and join it from Windows and other phones first.
Selecting a connection method or laptop adapter immediately prepares that local
connection and refreshes its codes. Use **Retry connection** after a failure,
then **Repair phone connections** and approve the Windows administrator prompt.
Repair waits for Windows and verifies the current application, address and ports.
An older firewall rule can stop working after an app update or an address change;
the connection page and readiness badge now flag this explicitly. Old QR codes are hidden
during a switch and never shown for a different selected method or address.
The saved local connection is reused
at later openings. A missing network does not block laptop registration. Switching
methods never switches Windows Wi-Fi or contacts the website. The connected-device
counter reports associations only in Laptop hotspot mode; other modes explicitly
report that counts are unavailable.

Phones connected directly to the laptop must use **Laptop hotspot**. **All Wi-Fi**
means the laptop and phones share a router; that router does not need internet.
On a phone, keep the selected Wi-Fi connection even if it reports "No internet".
After the first event download, details, photos and confirmation are saved on the
laptop without contacting the website. Website transfers and app update checks
and downloads require internet and remain manual. Connection errors distinguish
certificate verification, proxy, timeout and unavailable internet failures.

On reopening, a changed DHCP address is recovered on the same saved adapter.
Retry connection after changing the network while the software is open, then
repair phone access if Windows still has the previous address or app version.

The main screen has two steps:

1. **Join Wi-Fi:** Laptop hotspot shares the laptop hotspot. All Wi-Fi and Phone
   hotspot share the Wi-Fi profile currently connected on the selected laptop
   adapter, when Windows supplies a shareable personal/open-network key. The key
   is kept only in memory for the authenticated laptop QR; it is not saved in
   settings, logs, backups or installation files. If unavailable, join manually.
   LAN displays manual instructions to join the router's Wi-Fi; Ethernet cannot
   supply that Wi-Fi's credentials.
2. **Open registration:** scan the registration QR to open the local HTTPS welcome page.

Certificate preparation is under **Connection help & advanced camera setup**,
instead of a separate required process. If camera access remains blocked, its
optional QR opens a local HTTP page with certificate instructions and the public
root certificate only; attendee/admin data always uses HTTPS.

For iPhone/iPad, download the trust profile, install it from Settings, then enable
full trust in Settings → General → About → Certificate Trust Settings. For Android,
install the provided certificate as a CA certificate through the phone's security
settings. Compare its SHA-256 fingerprint with the laptop before trusting it.
Only prepare volunteer devices whose operators trust the event laptop. The root
private key stays in the laptop's per-user data folder and is never shared.

The HTTPS address uses the selected local adapter IP; no internet DNS or external
certificate service is required. The same root certificate is reused after an
IP change, while the server certificate is renewed for the new address. Camera
capture still requires browser camera permission. Test actual Chrome/Safari
devices before the event; ignoring a browser certificate warning is not a
substitute for properly trusting the certificate.

Admins on laptop and phones use the existing **All actions / Payment only /
Print only / Release only** selector. Each specific action shows only delegates
still needing that step (unpaid, physical print unconfirmed, or unreleased).
Online exchange and recovery controls are
restricted to the laptop's loopback connection. Six phones fit within the
previously tested eight-client hotspot limit; check the actual available limit.

## Registration and printing

The original three-step details → camera → review → confirmation flow is retained.
Drafts do not consume attendee numbers. Preview IDs are watermarked and contain
no usable ticket QR. Confirmation is retry-safe and allocates a number atomically.
Possible matching names/birthdays require explicit duplicate review.

The Print column's select-all checkbox selects only visible IDs that have not
been confirmed as physically printed. Printed rows have disabled bulk checkboxes;
use their individual Print button for a deliberate reprint. Selection counts and
select-all/partial/disabled states follow the current search, area and stage filters.
A live physical-print confirmation removes that delegate from bulk selection.
Downloading an ID alone does not make it physically printed.

In the desktop software, choose an installed Windows printer beside **Print selected**,
then configure its paper and quality settings in the Windows print dialog and choose
Print. **Print jobs** keeps separate batches grouped by the actual printer selected
in that dialog. The dialog runs separately so the workspace stays usable. You can
send another batch to a different printer while the previous printer works.
Version 0.3.5 keeps this original print workflow and uses the printer driver's
exact 100 x 148 mm paper form after the dialog closes. The removed configurable
Print alignment settings are ignored; the fixed 93 x 141 mm layout is retained.

Version 0.3.6 keeps the native printer dialog above the desktop window while the
workspace stays usable. It retains the corrected Epson paper-form handling.
For bulk release, select paid, physically printed IDs using the Release checkboxes
or the Release column's select-all checkbox, then choose **Release selected**.
Confirm the listed names only after handing over those physical IDs. Failed or
conflicting updates remain pending for a manual retry; sharing is unchanged.

Version 0.3.7 adds the **Finance** tab beside Completed Delegates. Enter one
registration amount per delegate in PHP. Registration receipts are calculated as
that amount multiplied by everyone marked Paid, including paid delegates awaiting
printing or release; the table breaks down registered/paid counts and receipts by
area. Deleted and unfinished registrations are excluded.

Church contributions list the cached church directory and additional churches
from this event. Enter each church's total received amount; the entered total
updates immediately. Use **Save contributions** to update saved receipts. Both
registration and contribution amounts are stored per event on this laptop and are
included in database backups; website transfers do not exchange these amounts.

Church contributions are editable directly after Admin sign-in on the laptop or
connected phones. Enter amounts and choose **Save contributions**; no additional
Finance unlock or website password is needed for these church entries.

Use **Unlock registration amount** with the website event-admin password to
change the per-delegate fee. On an older laptop,
verify it once using the explicit **Verify with website now** option and an internet
connection. Later unlocking works offline with the locally verified password; no
password is included in source or installers. Fee editing locks after 15 minutes or
when you choose **Lock registration amount**. Church contributions remain editable.
All changes require valid admin access and reject
concurrent overwrites.

Finance has four tabs: **Registration**, **Church contribution**, **Expenses** and
**Other receipts**. Use **Add a new church** for contributors outside the cached
directory; its name, optional area and contribution are saved for this event's
finances without changing the website directory. Existing church amounts remain
editable in the list.

For each expense, enter the date, description, amount and person who received the
payment. For other receipts, enter the date, category (such as donation or offering),
amount and source/donor; use Anonymous when unknown. **Edit** corrects an entry;
**Void** excludes it from totals and reports while retaining its local record.
These entries require Admin sign-in and are included in laptop backups. All money
uses exact centavo amounts. A save retry cannot add the same entry twice, and
concurrent edits require refreshing before retrying.

**Download financial report** creates a PDF whose first page shows income by
source, total receipts, expenses and money remaining (or a negative shortfall).
Following pages show registration by area and every registered delegate's name,
church, payment status and calculated receipt; contributing churches and their
contributions; donations/other receipts; and itemized expenses with recipients.
Set the registration amount to complete the combined totals. Save or discard all
unfinished inputs before exporting. Financial records remain local; manual website
transfers continue to exchange registration records only.

Check the IDs that physically printed in each job and choose **Mark selected as printed**.
Confirmed IDs disappear immediately from Print jobs; a batch and its printer
heading disappear when no IDs remain pending. Saved physical-print confirmations
and job history remain in the database. A deliberate reprint is a new attempt and
still requires its own physical confirmation.
**Reprint remaining IDs** saves checked successes first, then opens settings for a new
batch of the remaining IDs on the selected printer. Reprints have their own checklists,
even when an earlier physical print was already confirmed. Job history is saved in
the runtime database; interrupted submissions are never replayed automatically.
**Cancel print**, beside **Reprint remaining IDs**, removes the entire batch from
Print jobs. Attendee records and already saved physical-print confirmations stay
intact. Finish or cancel any open printer settings dialog first. Pages already
submitted to Windows may still print; stop those in the Windows printer queue.
The existing ID renderer now prints at **93 × 141 mm** on
**100 × 148 mm paper**, with a 0.5 mm alignment shift left and up from center.
This places the ID 3 mm from the top/left and 4 mm from the bottom/right.
Select that exact paper size (User Defined if needed), Portrait and actual size /
100% scaling.
The native helper checks the driver's accepted sheet size and printable area
before submitting a batch; it rejects settings that would crop the ID. Trim the
white paper border before laminating. A centered 100 × 150 mm film leaves 3.5 mm
at the sides and 4.5 mm above and below the trimmed ID. Print and measure one first.
Browser/phone
printing keeps its existing manual dialog workflow. Downloads, sending a print job
and sharing never confirm physical printing. Release still requires payment,
physical-print confirmation and an explicit handover confirmation.

## Church filtering

In version 0.3.12, choosing **Sort by → Church name** also shows a **Church**
dropdown beside **Area**. Choose an area to narrow its church choices, then a
church to filter the attendee list. Search and the payment/print/release action
views still apply; bulk print and release use only visible eligible attendees.
Choose **All churches** to clear it. Choosing another sort hides and clears the
church filter. Live roster updates retain a selected church, including when it
has no matching attendees, so a pending action never silently expands its scope.

## Mobile ID and raffle coupon release

Version 0.3.13 adds separate **ID release** and **Raffle coupon** options after a
scan. Signed-in workers on phones connected to the laptop open **Admin → Show
actions → Release only → Scan to release**, choose **Start QR scan**, and allow
the rear camera. Scanning checks the attendee without recording a handover.
Check the name and number, then use the appropriate button to confirm each
physical handover. Both actions can be completed from the same scan; choose
**Scan next ID** for the next attendee.

The coupon quantity is calculated from the attendee number: **1–100: 3 coupons;
101–300: 2 coupons; 301 onward: 1 coupon**. The screen shows how many to give.
ID and coupon statuses are separate. A repeat scan shows what was already
released and disables that handover; simultaneous workers cannot record a second
coupon issue. Saved coupon quantities stay fixed even if the attendee number is
later corrected. Coupon receipts and their audit trail are retained in laptop
backups and recovery. Website transfers preserve these local receipts but do not
exchange coupon claims with the website. Coupons are handed out manually.

Existing ID ticket QRs work; cards do not need reprinting. The reader is bundled
locally with its Apache-2.0 license in `static/vendor`, so scanning does not need
internet or open the website printed in the QR. The registration page must use
the laptop's secure HTTPS address with camera permission; use **Connect phones →
Connection help** on the laptop if the browser needs its certificate trusted.

Payment and physical printing must already be confirmed for either handover.
Unknown, deleted, unfinished and other-event tickets are rejected. A repeated
scan does not issue more coupons or change a saved release again. Closing or hiding the scanner
stops the camera. Connection failures never automatically retry a release; check
the attendee list before a deliberate retry. Website upload remains a separate
manual action by the laptop administrator. The existing list-based release and
undo controls remain available.

## Finance on remote mobile Admin

Version 0.3.13 makes **Finance** available to signed-in mobile admins on the same
laptop connection. Read totals, save church contributions directly and download
the PDF. Version 0.3.14 removes the extra Finance lock from church contributions.
Unlock with the website password already verified on the laptop only when changing
the registration amount. Mobile and laptop edits use the same records and reject
conflicting saves. Fee editing relocks after 15 minutes or with **Lock registration amount**. If the password
needs online verification, the laptop administrator must perform that explicit
step on the laptop. Website upload/download controls remain laptop-only.

## Manual website synchronization

Download and upload controls in Admin and Sync & backups show live, local progress:
the current stage, actual processed/total registration counts, the current delegate
name and the latest 100 activity entries. Upload entries distinguish website
acknowledgements, failures and conflicts. While the initial snapshot is being
requested, the bar is indeterminate until a real record total is known. Percentages
describe the current stage's processed records, not elapsed time or network bytes.
Progress polling reads laptop memory only and never initiates a website transfer.

The website registration API was deployed to Contabo on 15 November 2026,
commit f68d1a6. The laptop communicates with that API, never directly with
Google Sheets or Drive.

The laptop **Admin workspace** has **Download changes from website** and
**Upload local changes to website** buttons beside Refresh. Download prepares
and verifies a snapshot, then asks for **Confirm merge into laptop**. Upload
prepares a local preview, then asks for **Confirm upload to website**. Opening
the page performs no website exchange. Errors remain visible for a manual retry.
These buttons are not available to phone admins.

For authorization, conflict review and backups, open **Sync & backups**, or
Admin → gear/settings → **Laptop controls**:

1. First-time website sign-in automatically downloads the active event as described
   above. A revocable laptop token is stored; the website password is not.
2. Later, **Prepare download of active website event** retrieves and verifies a
   snapshot. **Confirm merge** applies it locally without an event chooser.
3. **Preview pending uploads** lists changes for the current cached event without
   contacting the website. **Confirm upload** sends only those previewed versions.
4. Review conflicts and errors. Failed records remain pending. Retrying a lost
   acknowledgement reuses the same durable operation ID to avoid duplicates.

No upload/download runs at startup, on reconnect, after registration, from a
timer or after a failed operation. A batch continues only as part of the manual
operation already started; a later retry requires another click.

Event UUIDs and ticket UUIDs stay identical across systems. Original creation
timestamps are preserved in UTC; lists sort chronologically by those timestamps.
Local and website attendee sequence numbers are separate stable references,
because disconnected systems can both allocate the same number. The canonical
website number is recorded with the local sync baseline. Printed IDs/QRs keep
the original ticket key and do not contain the local sequence number.
The QR retains the existing website URL. A newly created offline ticket becomes
available at that hosted lookup only after its registration is uploaded; the
registration remains stored and usable on the laptop before then.

Synchronization compares the last shared baseline, local data and website data.
Independent field changes merge; conflicting changes are shown. Website deletion
is not silently reversed, and absence from a response never deletes local records.
Conflict decisions are explicit; keeping the laptop version is only a preparation
for a later manual upload. Event management is exclusive to the website. Earlier
local collections with a different event UUID remain in the database/backups;
the software never silently assigns their registrations to another event.

## Local storage, backups and recovery

Runtime files stay in `%LOCALAPPDATA%\IOWO District4 Offline`, separate from the
installed executable: `registration.db`, immutable `event_assets`, settings,
certificate files and backups. Keep this folder during updates. The database uses
WAL and transactional number/status updates. Only the laptop accesses SQLite;
phones communicate through HTTPS.

Version 0.3.10 fixes a Windows permission error when opening a second copy of the
software. It now reports that the application is already running. Use its existing
window, or close it before opening another version. Startup errors include the
local log path and report actual file access failures separately.

In Laptop controls choose **Download local backup** and save a copy on a USB drive.
The ZIP contains a consistent SQLite snapshot, all referenced photos/templates,
sync baselines and audit records. It excludes website tokens, session secrets
and certificate private keys. Backups contain private attendee information.

Use **Restore backup** in the launcher to validate and stage a recovery ZIP. Close
registration on phones, close the app and reopen it. Before listeners start, the
app backs up current data, restores SQLite through its backup API and restores
verified immutable images. Existing browser sessions are invalidated. Recovery
does not start an online transfer or automatically print IDs. Keep only the
recovery copies you need; backup files are not automatically deleted.

Closing the app stops local registration. It leaves an already-running Windows
hotspot enabled. Keep the laptop powered and awake during the event. A saved
registration survives printer failure, internet failure and app restart; a form
that never reached the laptop still needs resubmission from its phone.

## Verification and build

```
.venv\Scripts\python -m unittest discover -s tests -v
.venv\Scripts\python launcher.py --self-test --report self-test-source.json
.venv\Scripts\python launcher.py --release-scan-smoke-test --report release-scan-smoke-source.json
.venv\Scripts\python launcher.py --preview
.venv\Scripts\python -m PyInstaller IOWO-Offline.spec
powershell.exe -NoProfile -ExecutionPolicy Bypass -File Build-Installer.ps1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File Test-Installer.ps1
```

`Build-Installer.ps1` downloads a pinned portable NSIS compiler and the signed
Microsoft x64 WebView2 standalone installer into `build` on its first run. It
creates the shareable setup EXE, a SHA-256 file, and `build/installer-build.json`.
Later builds reuse those prerequisites. Use `-RebuildApp` when application source
has changed. `Test-Installer.ps1` compiles a separate test product with isolated
shortcuts/registry entries and exercises install, upgrade and uninstall using a
temporary application folder; it never uses the live registration database.

The self-test uses temporary data and verified loopback TLS. It never enables the
hotspot, trusts certificates, changes the firewall or contacts the website.
Preview mode shows the splash with animated sample progress and changes no system
settings. Real radio/driver behavior, iPhone/Android trust and Epson paper output
must be checked on event equipment before relying on the application.

See `VALIDATION.md`, `SOURCE_PROVENANCE.json` and `website_integration/README.md`.
