# Offline registration project

- Preserve the shared ticket UUID and original creation timestamp across transfers.
- All online exchange must be initiated by the laptop administrator. Never add startup, reconnect, timer, registration-completion, or automatic-retry synchronization.
- Keep the existing manual printing and physical-print/release confirmation workflow. Do not add automatic printing or meal scanning.
- Reuse the existing registration and ID renderer. Prefer related changes in the Python file that already owns the feature.
- Keep runtime data outside the installation directory, never package live attendee records, credentials, certificates, or databases.
- Publish update installers only for normal releases. Do not upload the full installation/setup installer unless the user explicitly asks for it; local builds for isolated installer validation are allowed.
- The website integration lives in `registration_sync.py`; keep its deployment copy identical to the companion copy.
- Test registration ownership, concurrent numbering, image integrity, transfer retries, conflicts and recovery with temporary data only.

- Event configuration belongs to the website. Do not restore offline event creation, editing, linking or selection.
- First setup asks for website event-admin sign-in and downloads its active event as part of that explicit action. Later openings use the cache; subsequent transfers stay manual.
- Guided setup skips completed verified steps automatically and disables their controls; unfinished/skipped steps remain available.
