# Validation — 22 December 2026

## Version 0.3.15 finance receipts, expenses and detailed reports

- All 127 temporary-data unit tests pass, including 19 finance tests. New cases
  verify finance-only church creation, duplicate identity checks, event isolation,
  exact money totals, unknown registration fees, shortfalls, edits, voids, concurrent
  saves, lost-response retries, authorization checks and ledger backup contents.
- The source and packaged WebView2 walkthroughs pass on the laptop and a 420px phone layout.
  Both exercise all four tabs, new churches, expenses, other receipts, editing,
  voiding and unsaved-input PDF protection. Dropping a response after a committed
  save preserves the form; a manual retry creates no duplicate transaction.
- A six-page PDF generated entirely from synthetic data was rendered and visually
  inspected: page one reconciles income by source, total expenses and remaining
  funds; later pages show area totals, paid/unpaid delegate names and churches,
  church contributions, other receipts and expense recipients. Large schedules,
  repeating headers, long descriptions, escaped text and empty reports also pass.
  The church contribution schedule excludes churches with zero contributions;
  they remain available for entry in Finance and for delegate church affiliations.
- The built executable matches the tested source code and UI. Runtime records,
  credentials and private certificates are excluded; website integration copies
  remain identical. Isolated installation, full/update-only upgrades, installed-app
  self-check and uninstall pass, as do synthetic update success and rollback checks.
- No live records were used or changed. Version 0.3.15 is distributed as an update
  installer only; connected phones should refresh Admin after the laptop restarts.

## Version 0.3.14 direct church contribution entry

- All 120 temporary-data tests pass. Church contribution saves work after Admin
  sign-in without the extra Finance unlock or a cached website password, on the
  laptop and remote phones. Admin, CSRF, origin and current-event checks remain
  enforced, along with exact money validation and conflicting-edit protection.
- Source and packaged browser walkthroughs save and restore synthetic church
  amounts before unlocking the registration fee on desktop and 420px mobile
  layouts. Contribution fields remain editable after the fee is locked again;
  the registration amount retains its password unlock and expiry.
- Packaged code and UI match source. Runtime data and private certificates are
  excluded, and both website integration copies remain identical. Isolated
  fresh install, full/update-only upgrade, self-test and uninstall pass without
  replacing the live application or its records.
- Version 0.3.14 is distributed as an update installer only. Connected phones
  should refresh Admin after the laptop installs and restarts the update.

## Version 0.3.13 raffle coupon handovers and mobile Finance

- All 118 temporary-data tests pass. Coupon tests cover the confirmed attendee
  ranges (#1–100: 3; #101–300: 2; #301 onward: 1), boundary values, separate ID
  status, CSRF/admin/active-event checks, eligibility, stale previews, server-side
  quantity enforcement, six concurrent workers, repeated scans, schema upgrade,
  website record updates and backup/restore without reissuing coupons.
- A local receipt keyed by the original ticket UUID fixes the issued quantity,
  attendee number and time. Issuance records its audit entry atomically. Coupon
  claims do not change attendee identity, creation timestamps, ID status or shared
  website fields. The two registration_sync.py copies remain identical.
- Source and packaged browser walkthroughs decode a rendered ID with a synthetic
  camera, show both choices and the quantity, require a separate button for each
  handover, and disable completed handovers on rescanning. Camera cleanup and
  connection failure without automatic retry remain covered.
- Mobile Finance endpoint and browser tests pass: 420px phone layout, local
  Admin login, cached-password unlock, fee/contribution saves, PDF export,
  relocking and existing conflict checks. Online password verification and
  website transfers remain blocked for remote phones and available only through
  explicit laptop-administrator actions.
- Packaged code/templates/scripts match source; runtime records, credentials
  and laptop certificates are excluded. Isolated fresh install, full/update-only
  upgrade, self-test and uninstall pass without changing the live installation.
  Actual phone cameras and the event network remain equipment checks.

## Version 0.3.12 Church dropdown beside Area

- All 108 temporary-data regression tests pass. The source and packaged desktop
  walkthroughs pass, including the existing manual print, release and scanner
  flows. New browser checks verify Church appears only with Church name sorting,
  sits beside Area (also at a 420px phone width), filters the list, combines with
  search, narrows its choices by area, and safely displays literal church names.
- Existing bulk print/release selections exclude hidden attendees. Live edits
  retain a selected church even when it has no results; changing the sort clears
  and hides the church filter. Changing Area resets the church choice explicitly.
- The packaged launcher, template, scripts and styles match the final source.
  Website integration copies remain identical. The feature reads existing roster
  data and adds no event-management controls, printing or website transfers.
- Isolated installation, full/update-only upgrades, installed-app self-test and
  uninstall pass. Full/update installers are built locally, with synthetic data
  preserved and no change to the live installed application or registrations.

## Version 0.3.11 mobile Scan to release

- All 108 temporary-data tests pass. New scan tests cover authenticated remote
  workers, CSRF/origin/handover approval, current-event matching, invalid QR data,
  deleted/draft/missing tickets, payment and physical-print requirements,
  concurrent workers, duplicate scans, lost-response retries, stale manual edits,
  live roster updates and the existing synchronization payload. Scans preserve
  ticket UUIDs, creation timestamps, attendee numbers and images.
- The focused scanner walkthrough and full source and packaged WebView2 walkthroughs pass.
  A synthetic canvas camera shows an ID produced by the existing renderer to the
  locally bundled jsQR decoder and approves the real local release endpoint.
  Checks cover denied permission, close/late permission cleanup, one POST per
  deliberate scan, connection failure without retry and duplicate idempotence.
- The scanner control is disabled until a website event is cached. The bundled
  launcher, registration module, scanner scripts/styles, template and decoder
  license match their source files; packages exclude live runtime data.
- The refreshed packaged scanner walkthrough passes. Isolated fresh install,
  full/update-only upgrades, installed-app self-test and uninstall pass with
  synthetic data and unrelated files preserved. Full/update installers are in
  `dist`; the live installed application and registrations were not replaced.
- Workers start scanning explicitly and scan at physical handover; this scan is
  their approval. Existing list-based release, undo and manual print-confirmation
  controls remain available. The decoder and Apache-2.0 license are packaged
  locally; QR URLs are parsed without visiting them. Website transfers remain
  manual laptop-administrator actions. Both integration copies remain identical.
- Physical Android/iPhone camera permission, autofocus and certificate trust on
  the event network still need an equipment check; automated camera tests use
  synthetic frames and never operate a physical camera or printer.

## Version 0.3.10 startup lock handling

- The local startup traceback identifies a read of the locked first byte in
  `application.lock`. Both launcher paths now acquire that lock before accessing
  the byte. The lock file stays in the runtime data folder and is never replaced
  or deleted to bypass another instance.
- All 99 temporary-data tests pass. Five Windows lock tests cover empty/existing
  files, cross-process exclusion, compatibility with older versions, reopening,
  abrupt exit, actual access denial and cleanup after unexpected I/O errors.
- Source and packaged WebView2 walkthroughs pass. The packaged launcher matches
  the final source. Firewall checks and synthetic update success/failure rollback
  checks pass. Packaged files exclude live runtime data; certifi's public trust
  roots remain included. Both website integration copies remain identical.
- Startup messages distinguish duplicate launches from file access failures and
  include the local diagnostic log path. Version 0.3.10 full/update installers
  are built locally; the live installed application and attendee records were not
  replaced by this work.
- The isolated version 0.3.10 installer passes fresh install, full upgrade,
  update-only upgrade, installed-app self-test and uninstall checks, preserving
  the synthetic data marker and unrelated user file.

## Version 0.3.7 Finance and PDF export

- All 88 temporary-data tests pass. New finance tests cover payment counts before
  physical print/release, exclusion of drafts/deleted registrations, exact
  centavo arithmetic, event isolation, auth/CSRF/laptop restrictions, offline
  unlock and explicit website verification, lock/expiry, concurrent fee edits,
  atomic contribution conflicts, directory deduplication/history, PDF contents
  and database backup preservation.
- The source WebView2 walkthrough verifies the Finance tab, initially read-only
  inputs, incorrect-password rejection, offline unlock, registration amount and
  area totals, live entered contribution totals, saved combined receipts, PDF
  download bytes and relocking. The two website integration copies remain identical.
- The requested print-job cleanup is included: partially confirmed batches show
  only remaining IDs; fully confirmed batches and empty printer groups disappear;
  the badge tracks visible pending batches. The desktop walkthrough verifies the
  stored confirmations/history remain intact and deliberate reprints still need
  their own physical confirmation.
- A release retry stays disabled until a fresh local roster is received, so an
  immediate retry after a revision conflict uses the current attendee revision.
- The published payload excludes runtime records, credentials and password hashes.
  No live website exchange or physical print is used in feature testing.

## Version 0.3.6 local installation: printer dialog ownership and bulk release

- Following the later request to apply the source changes, the full and update
  installers were built as 0.3.6. The packaged WebView2 walkthrough and isolated
  install, upgrade, self-check and uninstall tests pass. The installed executable's
  hash and version, Windows Apps entry and Desktop/Start Menu shortcuts are verified.
  Existing registration.db and settings.json hashes are unchanged. No public
  release was published. Program-only files from the previous installation are
  retained in a workspace build backup.
- A temporary native test window verifies that printer settings stay above the
  desktop through ownership without globally always-on-top windows or disabling
  the workspace. Cancel returns focus and never submits pages.
- Epson Properties -> OK validates the retained 93 x 141 mm ID on 100 x 148 mm
  paper in settings-only mode. Microsoft Print to PDF exercises Properties -> OK
  -> Print and renders two synthetic pages with verified sheet dimensions.
  These checks do not send anything to a physical printer.
- All 80 regression tests pass. The source WebView2 walkthrough additionally
  verifies release eligibility, visible-row selection, attendee names in the
  handover confirmation, cancellation, partial revision conflicts and an explicit
  retry. Successful releases become completed and cannot be selected again.
- Bulk release uses the existing admin status endpoint, preserving server-side
  payment, physical-print, handover confirmation and revision checks. No automatic
  printing, release, website transfer or retry was added.

## Version 0.3.5 minimal paper-form correction

- The supplied failed-job screenshot confirms the software refuses submission
  because it reads A4 after the Print dialog. The restored 0.3.2 helper reproduces
  that mismatch in a read-only Epson-driver measurement; the isolated corrected
  helper accepts the same 100 x 148 mm sheet.
- The printer interface and fixed layout remain those of 0.3.2, with configurable
  alignment removed. Only the driver paper-form selection and post-dialog sheet
  handoff are corrected. No saved calibration or attendee data is changed.
- The corrected restored routine renders two synthetic pages using Microsoft
  Print to PDF, with page count and actual 100 x 148 mm MediaBox dimensions
  verified. No physical printing is performed by the tests.

## Requested rollback to pre-alignment 0.3.2

- The exact archived 0.3.2 executable and original full installer were verified
  against their recorded SHA-256 hashes and reinstalled. Desktop/Start Menu
  shortcuts and Windows Apps registration point to 0.3.2. Runtime data is kept.
- Native helper, printer scripts/styles and templates are byte-for-byte restored
  from that executable. Reconstructed app.py and launcher.py code matches the
  archived compiled modules, including the original printing functions.
- Configurable Print alignment, saved-position overrides and the subsequent
  dialog/paper handoff changes are removed from the active code. Existing saved
  settings and extra checklist metadata remain in runtime storage and are ignored
  by this version. All 77 pre-alignment regression tests pass with temporary data.
- The small update package also contains the original 0.3.2 executable. The
  original full installer is retained unchanged. Close any newer app window
  completely and reopen the Desktop shortcut to run the restored program.

The sections below record earlier builds and are historical after this rollback.

## Version 0.3.4 accepted printer settings and real rendering

- The supplied recording shows Convention/User-Defined selected and both OK
  buttons accepted, followed by the driver's A4 mismatch error. A read-only
  check of the latest tracked job confirms no pages were submitted.
- The confirmed Epson dialog path now validates the 100 x 148 mm document
  sheet after OK. The driver advertises its own exact paper identifier; custom
  identifiers differ across drivers and are chosen from advertised forms.
- The actual PrintPage/PrintDocument path produces two synthetic PDF pages,
  whose page count and 100 x 148 mm MediaBox dimensions are checked. This uses
  Microsoft Print to PDF only; no physical Epson page is submitted by tests.
- Out-of-margin errors now list usable signed offsets so a saved position can
  be corrected explicitly. No automatic reprint or saved-position change occurs.
- All 83 regression tests pass. The packaged interface and isolated full/update
  installer checks pass. The installed Desktop executable and shortcuts now
  point to verified 0.3.4; runtime attendee data, jobs and alignment are preserved.
  Video-review tools and extracted frames are excluded from the application.
  The online update feed has not been changed by this local correction.

## Version 0.3.3 printer dialog, alignment and confirmed-job cleanup

- All 82 regression tests pass, including rejection of a missing native window
  owner without opening a print dialog or submitting pages.
- The source WebView2 walkthrough passes real Desktop-handle propagation to
  printer requests, partial-confirmation removal, persistence after a page reload,
  disappearance of fully confirmed batches and retention of database history.
  Other-printer batches remain independent. Print size and paper remain 93 x
  141 mm and 100 x 148 mm; default placement remains -0.5 mm left/up.
- The real standard native Windows dialog passes ownership, stacking above the
  main window, main-workspace enablement, no global always-on-top, cancellation
  without submission and focus-return checks. The newer separately hosted
  Windows 11 print window is avoided so the visible dialog honors ownership.
- Alignment tests cover arrows, dragging, save/reload persistence, separate
  printer positions, blocking unsaved-position printing, invalid/non-finite
  positions and local-admin/CSRF access. Batch settings are frozen, and native
  layout tests resolve the actual selected printer's position or its default.
  Only local app settings change; no driver preferences or event records change.
- The packaged WebView2 walkthrough passes every alignment and job-cleanup
  check; bundled helper/UI files match source and exclude runtime settings,
  attendee databases and private keys. Both installer branches and synthetic
  update/rollback checks pass. The installed Desktop app now reports 0.3.3,
  matches the tested executable hash, and has verified Desktop/Start Menu
  shortcuts and Windows Apps registration. Existing runtime data was untouched.
  This release is built locally and has not been published to the update feed.

## Version 0.3.2 print-position correction

- All 77 temporary-data/native-layout tests pass. An explicit -0.5 mm horizontal
  and vertical correction moves the entire ID left/up without changing its
  93 x 141 mm artwork size, PNG DPI or 100 x 148 mm paper. Target borders are
  3 mm top/left and 4 mm bottom/right. The native payload and both browser print
  paths use that placement. No registration record or QR content is changed.
- Tests verify the adjusted bounds and increased right/bottom clearance, reject
  non-finite offsets and reject movements that would cross hardware margins.
  Native per-page failures describe a stopped print and preserve the instruction
  to confirm only IDs that actually printed, including partial batches.
- The website integration copies remain byte-identical. No physical paper was
  printed or global printer preferences changed during these checks. A physical
  test print is required to confirm this adjustment against the operator's feed.
- The packaged WebView2 walkthrough verifies both the ID/paper dimensions and
  the -0.5 mm native offsets, along with print jobs, physical confirmations and
  existing action filters/manual transfers. Bundled helper, styles and templates
  match source; runtime attendee data, settings and private keys are absent.
- Both 0.3.2 installer branches pass isolated installation, upgrade, self-test
  and removal checks. The real Desktop installation now reports 0.3.2, its
  executable matches the tested hash, and Desktop/Start Menu shortcuts and
  Windows Apps entries point to it. A copy of the previous program is retained;
  live runtime data was not accessed. This build has not been published online.

## Version 0.3.1 print-size correction

- All 74 tests pass (73 in the full suite, then all ten native-layout checks
  including the added Windows PDF measurement regression). The browser page,
  native payload and exported
  PNG metadata distinguish the 93 x 141 mm ID from its 100 x 148 mm paper, with
  3.5 mm borders. The existing artwork and QR composition are retained.
- Native layout tests cover exact centering, printer-unit rounding, precise
  device offsets, wrong paper, landscape, invalid geometry and margins that
  would crop the artwork. They reproduce rejection of the previous 93 x 143 mm
  sheet/ID layout and of a 143 mm ID on a 148 mm sheet with 3 mm hardware margins.
- Read-only checks of the real helper accept a custom 100 x 148 mm measurement
  context from Microsoft Print to PDF. The installed Epson L1300 retains an A4
  context when assigned only a managed custom PaperSize; preflight rejects this
  and requests the exact User Defined sheet size in printer properties.
  The helper uses the page-specific, one-argument CreateMeasurementGraphics
  overload: .NET Framework's two-argument overload measures default settings.
  No physical page was printed and no global printer preferences were saved.
- Website integration copies remain identical. Registration identities, transfer
  rules and manual physical-print/release confirmations are unchanged.
- The packaged WebView2 walkthrough passes the 93 x 141 mm ID / 100 x 148 mm
  paper payload, printer selection, print jobs, cancel/retry, manual confirmations,
  pending-action filters and manual transfers/updates. Bundled helper, styles,
  scripts and templates match source. Runtime records and private keys are absent.
- Both installer branches pass isolated install, upgrade, installed-app self-test
  and uninstall checks. The test executes separate setup copies so Windows file
  locks cannot block rebuilding the update package. Synthetic update success,
  installer-failure rollback and wrong-version rollback checks also pass.

## Version 0.3.0 application updates

- All 64 temporary-data tests pass. New checks cover manual-only release checks,
  numeric versions, stable release/asset validation, official HTTPS redirect
  restrictions, exact download size/checksum checks, cancellation, partial-file
  cleanup, verified offline cache and revalidation before installer handoff.
- Desktop update endpoints require the unlocked laptop and CSRF protection.
  Installation requires explicit confirmation and waits for print dialogs,
  preparation and website transfers. No check starts from startup/state polling.
- Synthetic Windows handoff tests pass for successful update/restart, failed
  installer rollback and unexpected-version rollback. Previous program files
  and Windows Apps entries return, the old app restarts, and synthetic databases
  stay unchanged. No public installer is executed by these tests.
- The packaged WebView2 walkthrough passes the new App updates page, installed
  version display, plain-text notes, separate check/download requests, verified
  progress and declined-install safety, plus existing registration/printing tests.
- Both full and update-only installer branches pass isolated installation tests.
  App version 0.3.0 is installed locally and its Desktop/Start Menu shortcuts and
  Windows Apps entry match the verified build. Full setup is about 320 MB; the
  update-only package is about 39 MB and reuses the installed Microsoft runtime.
- Release feed: `Pijeme/district4-offline-registration`, latest stable GitHub
  Release. Publication is a separate, explicitly approved maintainer action;
  builds contain no registration records, secrets or laptop certificates.

## Version 0.2.9

- All 53 temporary-data tests pass. Cancel print removes the complete job and
  checklist, is idempotent, keeps other jobs and every attendee/status field, and
  requires laptop administrator/CSRF access. Open native dialogs must finish or
  be cancelled before their tracked job can be removed.
- Print documents, browser CSS, native drawing bounds and PNG DPI metadata use
  93 x 143 mm. Tests check the browser document size, the native payload and the
  exported PNG's physical dimensions within 0.01 mm of the requested dimensions.
  The existing renderer's composition and pixel resolution are retained.
- The packaged WebView2 walkthrough verifies Cancel print beside Reprint remaining
  IDs, whole-batch removal without attendee deletion or a blocking popup, and
  the 93 x 143 mm native size. Its remaining printing/filter/transfer checks pass.
- The new shareable installer passes isolated install, upgrade, installed-app
  self-check and removal tests. Packaged helper/UI files match source and runtime
  records/credentials are excluded. Physical output/alignment still requires a
  paper test using actual size / 100% in the printer settings.

## Shareable version 0.2.8 installer

- `IOWO Offline Registration Setup 0.2.8.exe` is a single per-user Windows x64
  installer. It contains the existing tested app, quick-start instructions and
  Microsoft's offline WebView2 runtime installer; the runtime's Microsoft
  Authenticode signature is valid. The compiler is the official portable NSIS
  3.13 download, checked against its pinned SHA-256 hash.
- A separately named test build runs the same installation/removal code with
  isolated shortcuts and registry keys. Fresh installation, shortcut/Windows Apps
  registration, updating, the installed app's temporary-data self-test, and
  uninstall all pass. Synthetic data and unrelated files survive update/removal.
  Existing Desktop shortcuts and live registrations are not changed by testing.
- The runtime-already-installed path is exercised on this laptop. Installation
  of a missing WebView2 runtime still needs verification on a clean Windows laptop;
  setup checks for a usable registered runtime after running Microsoft's installer
  and stops if that prerequisite is still missing.
- Payloads are explicitly allowlisted. No local databases, settings, credentials,
  certificate/private-key folders or attendee image folders are added. A build
  receipt and installer hash are written alongside the generated artifacts in
  `build` and `dist` respectively. Installers are unsigned.

## Version 0.2.8

- Print jobs is moved directly after Print selected in the printing toolbar. It
  remains visible while its job panel is open and is available in each action view.
- The packaged WebView2 walkthrough passes, verifying the button's new position,
  visible active state, return to the attendee list and existing job confirmation.
  Simulated printers and temporary records are used; no paper is printed.
- Packaged templates, styles, scripts and the native print helper match source;
  no runtime data or credentials are included. The installed executable and both
  Desktop and Start Menu shortcuts were verified against version 0.2.8.

## Version 0.2.7

- All 51 temporary-data tests pass, including separate printer batches, explicit
  physical confirmation, reprints, idempotent submissions, cancellation, driver
  failure, interrupted-job recovery and concurrent payment changes.
- Live transfer checks observe real intermediate counts and attendee names before
  an upload completes. Download verification reports names/counts; a connection
  failure never invents completion. Progress reads are local and require laptop
  administrator access with the initiating session's CSRF token.
- The source WebView2 walkthrough passes with two simulated printers. It verifies
  nonmodal job tracking, confirmation in the tab, unpaid/unprinted/unreleased
  filters, transfer preview progress, settings and the existing setup/connection
  workflow. No paper is printed and no website or network settings are changed.
- Windows print-helper syntax is checked. The helper uses the existing rendered
  ID PNGs at 100 × 148 mm and records the printer actually chosen in the native
  dialog. Real driver settings, multi-printer throughput and physical alignment
  still require a test on event printers.
- The version 0.2.7 executable passes the same WebView2 walkthrough, including
  printer selection in settings, failure progress and settings transfer progress.
  Source and bundled local HTTPS/ID-rendering self-checks pass. Archive checks
  confirm that the print helper and UI match source and that no runtime databases,
  attendee image folders, credentials or private certificates are included.

## Version 0.2.6

- All Wi-Fi priority is verified using temporary data: an earlier hotspot default
  upgrades to the Wi-Fi adapter without starting Mobile Hotspot, and subsequent
  deliberate hotspot choices remain saved. The main connection control lists
  All Wi-Fi first and marks it Recommended.
- All 45 isolated tests and the source WebView2 walkthrough pass.
- The packaged walkthrough also passes; installed version 0.2.6 and both Desktop
  and Start Menu shortcuts were verified against the tested build.

## Version 0.2.5

- All 44 isolated tests pass. Added checks cover current Wi-Fi profile QR payloads,
  personal/open/encrypted/enterprise profile handling, credential exclusion from
  settings/state responses, rejection of late QR requests and locked QR access.
- Embedded mode tests now apply the actual local preparation path using simulated
  adapters/listeners, verify automatic QR updates for mode/adapter changes, and
  check that stale codes stay hidden during and after a failed network switch.
- The rebuilt 0.2.5 executable passes that WebView2 walkthrough and local HTTPS/ID
  self-tests. Its launcher and modified assets match the final source; package
  inspection excludes live records, private keys and runtime settings.
- Read-only native WLAN verification on this laptop finds its connected profile
  and a shareable join QR for the current Wi-Fi adapter at 192.168.1.12. No Wi-Fi
  password was printed or saved by this check. Physical phone camera/connectivity
  checks still require the actual devices.

## Version 0.2.4

- All 42 isolated tests pass, including registration ownership, concurrent
  numbering, image integrity, manual transfer retries, conflicts and recovery.
- New local-network checks cover selected Wi-Fi/LAN/phone-hotspot bindings,
  rejection of missing or mismatched adapters before stopping existing listeners,
  continued laptop startup with a missing saved adapter, and unavailable device
  counts on networks Windows Mobile Hotspot does not manage.
- Real WebView2 source walkthrough passes: two main phone connection steps,
  advanced certificate help, wireless adapter selection, mode switching, desktop
  upload preview without website access, and a simulated failed manual download.
- Read-only inspection of this laptop detects the active physical Wi-Fi adapter.
- The rebuilt 0.2.4 executable passes the same WebView2 walkthrough plus local
  HTTPS, QR and 1000 × 1500 ID-rendering self-tests. Bundled launcher and all
  modified screen assets match the final source. Package inspection finds no
  live database, runtime settings, private key or phone trust profile.
- Tests use temporary records and simulated website/network changes. No live
  attendee data was used. Real phone browser/camera and router-isolation checks
  remain physical-device checks.

## Earlier validation — 15 November 2026

## Passed

- 39 isolated automated tests: registration ownership, draft/confirmation lifecycle,
  stale revisions, repeated submission, concurrent unique number allocation,
  duplicate review, public/private data boundaries, CSRF and laptop-only controls.
- Existing manual printing and release rules: PNG download/print preparation does
  not mark physical printing; payment and physical confirmation precede release;
  clearing prerequisites while released is blocked.
- Manual exchange with an independently simulated website: authentication,
  source-image hashes, original ticket/time preservation, durable acknowledgements,
  lost-response retry without duplication, independent edits, conflicting edits,
  revocation and deletion tombstones.
- First-time website authorization downloads the single active website event.
  Offline event mutation and selection endpoints are denied. Fresh installations
  create no seed event. Earlier collections retain their ticket/event identities.
- Download preserves unsynchronized local edits while merging an independent
  website change. Historical release flags are retained without fabricating a
  physical-print confirmation for legacy records.
- Recovery ZIP validation, path/checksum rejection and staged database/photo restore.
- A stable per-laptop trust root and renewed server certificates for changed local IPs.
- Source application self-test: local HTTPS certificate verification, health check,
  welcome page and admin login page. No network-setting changes or cloud access.
- Standalone Windows executable self-test: bundled Python/libraries/assets, verified
  loopback HTTPS and the same welcome/admin checks, using temporary data only.
- Real Chromium browser walkthrough at mobile and laptop sizes: welcome, form,
  browser-generated fake-camera capture, watermarked ID review, registration
  confirmation and authenticated admin/synchronization pages. No JavaScript errors.
- Native splash preview: the exact supplied artwork is preserved and overlaid with
  live status, animated cyan stripes and a real progress percentage. Windows DPI
  scaling was checked and corrected; preview screenshot is `splash-preview.png`.
- Read-only Windows inspection recognizes the hotspot controller and its eight-client
  limit. It did not enable the hotspot or alter its configuration.

## Version 0.2.3 unprinted bulk selection

- Browser regression runs both online and offline JavaScript on isolated attendee
  data. It verifies printed exclusions, download-only eligibility, partial/all
  checkbox states, area filtering, captured print request keys, live confirmation
  deselection, all-printed disabling, unprint re-enabling and individual reprints.
  Print requests are intercepted before a job is created; no paper is printed.
- Sixteen website registration/scanner tests and 39 companion tests passed.
- Native embedded smoke checks the packaged Admin select-all with one confirmed
  print and one unprinted ID. Only the latter is selected.
- Website commit b37410048b4edf1f5899d9085181592fc4485482 deployed through the
  existing Contabo workflow. Live JavaScript was compared with the tested source,
  allowing Windows/Linux line-ending differences. Script version is now 22.
- Previous website assets were backed up under
  /home/developer/backups/bulk-print-selection-20261115T132616Z. No live attendee
  records or print statuses were changed by deployment or browser tests.

## Version 0.2.2 connected hotspot devices

- Read-only Windows check succeeded on this laptop and detected one associated
  device. It did not enable the hotspot or expose its Wi-Fi password.
- Tests verify hostname/address handling, unnamed-device fallback, duplicate MAC
  suppression, disconnect removal, unavailable-state handling and authentication.
- Source WebView2 smoke test opens the counter popup, checks names and two device
  rows, then simulates disconnection and verifies live count/list updates.
- The updater runs separately from preparation and requests Windows client data
  only. It never contacts the website or changes network settings.
- Preview: `desktop-devices-preview.png` uses simulated device names/addresses.

## Version 0.2.1 website-controlled setup

- Real embedded-window test uses a simulated website and temporary data. It checks
  the first-use website sign-in prompt, active-event download transition, disabled
  completed steps, enabled unfinished/skipped steps, automatic advancement,
  removed Admin/sync event controls, embedded pages, password display and locking.
- Core tests exercise the actual enrollment/snapshot/image/merge pipeline against
  an isolated website, including a native application context without a browser
  request. No website password is saved. Later openings do not contact the site.
- Earlier event collections are preserved instead of matched by name. Existing
  registration ownership, numbering, printing, release and conflict checks pass.

## Version 0.2.0 embedded workspace

- Actual WebView2 window tested with temporary data: six-letter password login,
  Show/Hide control, required step gating, optional Skip, remembered progress,
  embedded Admin/settings and synchronization, Lock and reauthentication. The
  test fails if an external browser is launched. `desktop-smoke-source.json`
  and `desktop-smoke-bundled.json` record source and standalone results. Networking, firewall, trust store and live data are not
  changed by the smoke test.
- Gateway tests cover password replacement restrictions, CSRF, Host/remote-address
  restrictions, untrusted desktop-header rejection, independent workspace cookies,
  optional printer setup, selected backup destination and required event setup.
- A real idle TCP connection is held open while another verified TLS request
  succeeds promptly; TLS handshakes no longer block the listener accept loop.
- Failed hotspot preparation still completes laptop startup at 100%.
- WebView2 Runtime is checked at installation. No runtime download or website
  synchronization occurs during startup. The existing live data is not migrated
  until the user opens the new software and chooses setup changes.

## Version 0.1.1 corrections

- Included ReportLab's dynamically loaded barcode modules in the executable.
  The original connection popup failed on the missing `code128` module; source
  tests alone could not detect this packaging error.
- Expanded the packaged executable self-test to generate Wi-Fi/registration QR
  images, a full printable ID, and all three native connection QR widgets.
- The splash now performs preparation only, then opens the main dashboard.
  Connect phones, settings/setup and diagnostics render inside the main window.
- Finished checks no longer appear stalled at 94%. The main dashboard identifies
  remaining password, firewall or hotspot steps explicitly.
- Printer absence and printer-check timeouts are optional/nonfatal. They never
  appear as a blocking startup requirement.
- Firewall readiness checks the current executable as well as IP/ports, so a
  rule for an older executable is not incorrectly reported as ready.
- The actual updated website was imported with temporary databases. Its new API
  was checked for 401 JSON, enrollment, photo upload/checksum, event snapshot,
  preserved identity/time, retry receipts and the existing durable deletion queue.
  Google synchronization and browser-visit hooks were patched to fail if invoked;
  none were called. See `website-integration-smoke-test.json`.
- The original project's `.env`, service-account file and two modified local
  databases were verified unchanged by SHA-256.

## Equipment and deployment checks still required

- Actual hotspot enablement with simultaneous upstream Wi-Fi, and startup when
  upstream Wi-Fi/internet is unavailable. Windows/driver failures are reported with
  a manual Settings/Retry path, while laptop Admin remains available.
- Windows firewall elevation and connectivity from physical phones.
- Android Chrome and iPhone Safari certificate trust, live camera and photo quality.
  Browser automation uses a simulated camera and does not prove phone hardware.
- Epson L1300 physical output on the prepared 100 × 148 mm paper; no paper was
  printed or printer configuration changed during development.
- Actual first sign-in and event download using the operator's website password.
  Production API deployment is complete: commit f68d1a6, service active, endpoint
  401 JSON. Before deployment, a verified SQLite snapshot and event images were
  saved under /home/developer/backups/offline-registration-sync-20261115T115727Z.
  Fifteen existing website registration/scanner tests also passed.

## Artifacts

`self-test-source-0.2.1.json`, `self-test-bundled-0.2.1.json`,
`desktop-smoke-source.json`, `desktop-smoke-bundled.json`, `desktop-setup-preview.png`,
`website-integration-smoke-test.json`, `splash-preview.png`,
`welcome-mobile-preview.png`, `registration-review-mobile-preview.png`,
`admin-mobile-preview.png`, `admin-laptop-preview.png`, `sync-laptop-preview.png`.

All demonstration registrations and test photos are synthetic. They are not
included as live registration data in the executable.
## Version 0.3.9 connection repair

- Confirmed that the installed phone listener was healthy while its firewall rule
  still referenced an older executable and a different laptop address. Repaired
  the running version's rule through an explicit administrator action.
- The connection page now flags unverified phone access. Repair waits for Windows
  approval and verifies the current application, address and both local ports;
  cancellation leaves the step unfinished. Synthetic PowerShell checks cover
  an old executable, changed address, missing port, successful repair and cancellation.
- Saved Wi-Fi adapters recover their changed DHCP address on reopening. Adapter
  recovery, registration and the guided setup checks never contact the website.
- All 94 Python tests passed with temporary data. Six simultaneous HTTPS clients
  saved details/photos and confirmed registrations with website calls forbidden;
  repeated confirmation preserved unique attendee numbering and registration identity.
- Network errors distinguish certificate, proxy, timeout and internet failures.
  Phone save errors retain their HTTP status and show the server's explanation.
  Interrupted browser saves keep entered details/photo on the page for manual retry.
- Synthetic update success, failure/wrong-version rollback and restart checks passed.
  The isolated installer checks passed installation, upgrade, update-only installation,
  installed-app self-test, uninstall and preservation of temporary records.
- The desktop smoke test uses a computed future version rather than a fixed release,
  so raising the application version does not turn its simulated update into an old one.
- The final packaged WebView2 smoke test passed, including manual-only updates,
  verified installer download, network-mode switching and the existing registration,
  finance, printing and release controls. Version 0.3.9 was installed alongside the
  running app, and its installed bytes/version and Desktop shortcut were verified.
  Phone firewall access was verified for the new version while retaining the old
  version's local access until the operator finishes their current work.
