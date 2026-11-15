# Prepare the existing Contabo website

The offline companion is already built against this registration exchange API.
The running Contabo website now includes these source changes. The deployment
status and backup location are recorded below. The companion never deploys website
code automatically.

## Included files

- `registration_sync.py`: shared authenticated registration exchange module.
- `website-app.patch`: the small integration change relative to commit `5b60033`.
- `INTEGRATION_MANIFEST.json`: source checksums and base commit.

The full website `app.py` archive is excluded from the public companion
repository. Apply the supplied patch to the existing website source instead.
Its historical checksum remains in the integration manifest for provenance.

The same changes were applied to the existing local website repository at
`C:\Users\user\Desktop\Programming\district4-tool-main`.

## Deployment status

Deployed 15 November 2026 at commit `f68d1a64b385289527cb25208f910d968fbfdf76`.
The live registration API returns 401 JSON before laptop authorization, as expected.
The existing GitHub main-branch workflow pulls the source into
`/home/developer/district4-tool-main` and restarts `district4-tool.service`.
This server uses that systemd service, not the older Docker instructions.

A verified SQLite backup and event images were saved at
`/home/developer/backups/offline-registration-sync-20261115T115727Z` before deployment.
The persistent data directory is `/home/developer/district4-data` and was retained.
Fifteen existing website registration/scanner tests passed before publishing.

On the laptop, first setup asks for the website Event Registration Admin password
and automatically downloads its active event. Later uploads/downloads are manual.
There is no local event selection, linking, creation or editing.

## API and data behavior

Prefix: `/event-registration/api/offline/v1`.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/enroll` | Rate-limited event-admin password enrollment; returns one laptop token |
| POST | `/revoke` | Rate-limited event-admin password revocation by laptop UUID |
| GET | `/events` | Nondeleted events and full event metadata |
| GET | `/events/<event_key>/snapshot` | Consistent completed-registration snapshot, public ministry directory and deletion notices |
| GET | `/assets/<sha256>.png` | Source image referenced by an event/registration |
| POST | `/assets/<sha256>.png` | Verify and save immutable PNG source image |
| POST | `/events/<event_key>/records` | Idempotent single-record three-way merge with a durable operation receipt |

Protected requests send `X-IOWO-Laptop-ID` and `Authorization: Bearer <token>`.
The website stores only the token hash. Re-enrollment rotates that laptop's token;
revocation stops subsequent access. Keep token provisioning on the laptop only.

Enrollment JSON: `laptop_id` (32 lowercase hex characters), `label`,
`admin_password`. Upload JSON: `operation_id` (persistent UUID hex), `record`,
and `base` (last acknowledged/downloaded version, or null for a new registration).
Reusing an operation ID with different content returns a conflict. Losing the
response and retrying identical content returns the original receipt.

Server records retain the laptop's ticket key and original creation timestamp.
The website allocates its own next available event number for new attendees.
Existing website numbers never change. Independent field changes merge; conflicts
return 409 JSON. A missing/deleted previously synchronized ticket is never silently
recreated. Deletions use the existing durable Google-cleanup queue; they do not
invoke Google during synchronization. Existing Backup Data remains manual.

The new API adds only `registration_sync_*` support tables and a minimal deletion
tombstone trigger, on first authenticated use/enrollment. Existing attendee/event
tables, photos, ticket routes, IDs, printing, scanner contracts and Google exports
remain in use. Authenticated record exchanges do not trigger the website's Google
cache synchronization or browser visit hooks.

## Access boundary

An enrolled laptop has event-administrator-level access to registration details,
source portraits and permitted status changes. It does not gain developer event
creation rights, account credentials, Bible Study data or access to unrelated
modules. Do not distribute its token to volunteer phones. Phone admin sessions
authenticate against the companion's separate local password.

## Verification supplied

The companion tests cover unauthorized requests, immutable-image checksums,
preserved ticket/time identity, retry receipts, independent edits, same-field
conflicts, deletion tombstones and credential revocation. An isolated smoke test
also imports the actual updated website with temporary data and verifies that the
API bypasses Google synchronization. See `../VALIDATION.md` for actual results.
