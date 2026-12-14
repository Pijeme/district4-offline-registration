# Validation — 14 December 2026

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
