# Publishing application updates

The maintainer's current workflow is: implement requested changes, test the source
and installers, publish the matching source and stable update, then let the user
choose Check for updates, Download update, and Install and restart. Do not replace
the installed desktop app directly unless the user separately asks for that.
Publishing tested updates for requested work is authorized by this workflow.
For future releases, upload only **IOWO-Offline-Registration-Update.exe**.
The user explicitly requested update-only uploads on 22 December 2026. Do not
upload the full installation/setup installer unless the user explicitly asks for
it. Local full-installer builds may still be used for isolated validation.

The installed application's **App updates** page reads only the latest stable
public GitHub Release in `Pijeme/district4-offline-registration`. A Git push alone
does not publish an application update. No checks run at startup, on reconnect,
on a timer, after registration, or after an error. State/progress polling is local.

Users choose **Check for updates**, review the version and release notes, choose
**Download update**, then **Install and restart** when registration/printing is
finished. Downloads can be cancelled. The official release's SHA-256 digest and
size must match the downloaded Windows installer. Missing digests, changed bytes,
other repositories, insecure redirects, drafts and prereleases are rejected.

Older installations need the full 0.3.0 setup once to obtain this feature. Existing
records, website authorization and setup choices stay in the separate data folder.

## Maintainer release procedure

1. Set `APP_VERSION` in `launcher.py` to a new numeric major.minor.patch version.
   The executable name, installer and version probe read that value. Update the
   local `Start IOWO Offline Registration.cmd` and README's example filenames too.
2. Run the temporary-data tests and synthetic update handoff checks:

   ```powershell
   .venv\Scripts\python -m unittest discover -s tests -v
   powershell -NoProfile -ExecutionPolicy Bypass -File tests\Test-PhoneFirewall.ps1
   powershell -NoProfile -ExecutionPolicy Bypass -File tests\Test-AppUpdateHandoff.ps1
   powershell -NoProfile -ExecutionPolicy Bypass -File Build-Installer.ps1 -RebuildApp
   powershell -NoProfile -ExecutionPolicy Bypass -File Test-Installer.ps1
   ```

   Also run the packaged `--desktop-smoke-test` before distributing it. These
   checks use synthetic releases/installers and temporary records; they never
   execute a public update or change live event registrations.
3. Review the release files and commit the corresponding source. Create a release
   tagged exactly `v<APP_VERSION>` and upload **IOWO-Offline-Registration-Update.exe**
   from `dist`, keeping that asset name unchanged. This smaller package requires
   an existing installed application and reuses its Microsoft runtime.
4. Upload only the update package for normal releases. Do not upload
   `IOWO Offline Registration Setup <version>.exe` unless explicitly requested.
   Both locally built packages use only allowlisted application payloads and
   exclude runtime records/settings.
5. Write clear release notes, publish the release as stable, and verify GitHub's
   asset metadata supplies `digest: sha256:...` matching `build/installer-build.json`.
   Never relabel an older installer as a newer version. If the digest is missing,
   re-upload the asset; do not weaken the updater's checks.

Publishing makes the installers publicly downloadable. Follow the maintainer's
authorized workflow above. No website credentials or GitHub
tokens are shipped in the application or its installers.

## Installation and recovery

The app rechecks the verified installer, makes a local recovery ZIP using the
existing backup function, then copies a handoff helper into the runtime updates
folder before closing. The helper waits for the old process to exit, rechecks
the installer, backs up program files/shortcuts and their Windows Apps entries,
and runs the per-user installer. A version-only probe must report the expected
version before the new app is opened. The probe does not initialize a database
or contact the website.

An installer failure or wrong version restores the previous application files,
shortcuts and Windows Apps entries, then reopens the old app. Registration data
is kept in place rather than reverting it to an older backup. Recovery ZIPs,
program backups and update logs are retained under the runtime folder; no
automatic cleanup deletes user backups. A verified downloaded installer can be
used after restarting offline. Normal app updates do not change printer drivers,
certificate trust, firewall rules or phone network choices.

Keep the existing selected backup drive connected when installing an update.
If that backup destination is unavailable, installation stops before closing the
app. Finish manual transfers and print dialogs first. Physical phones temporarily
lose the laptop service while the app restarts.
