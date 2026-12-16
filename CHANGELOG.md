# coordledger changelog

## Unreleased

- `gate` and `start` now refuse while another participant's `shared` operation is `started` or `in_progress` in an overlapping planned window, even when nobody declared a conflict (new check `no_shared_overlap`). Suggested by a reader of the launch article.

## 0.1.2 (2026-12-16)

Stricter status rules and gate checks. Ledgers that relied on the old, looser behaviour may need small changes.

- `set-status in_progress` now requires an operation that was claimed with `start`, and `announce` can no longer create an operation that is already `started` or `in_progress`.
- A `done`, `cancelled` or `failed` operation can no longer be moved back to another status or overwritten with `announce --overwrite`; announce a new operation instead.
- `gate` now says NO for an operation that is already `in_progress` (it already did for `started`).
- A heartbeat must record `sync_ok: true` to count as a healthy sync; a missing value now fails the gate.
- An explicit `--config` can no longer drop or relax rules from the ledger's own config (required authorizations, participants, `max_sync_age_s`, `ack_policy`, prerequisites).
- `gate --no-require-auth` now reports the skipped authorization under `waivers` (JSON) and prints it.
- Pin the GitHub Actions validation template to the published 0.1.2 release.

## 0.1.1 (2026-12-15)

Documentation release. The code is unchanged from 0.1.0.

- Rewrite the top of the README: a short example of the gate saying no, badges, and the install line.
- Use absolute links in the README so they work on PyPI.
- Pin the GitHub Actions validation template to the published 0.1.1 release.
- Add Related tools and Contributing sections to the README.

## 0.1.0 (2026-12-06)

- Record operations, approvals, heartbeats, and recovery evidence in a Git ledger.
- Validate record structure, required peer approvals, plan digests, timing, and declared conflicts.
- Check and claim an operation under one local POSIX lock.
- Ship JSON Schemas, an example ledger, and a GitHub Actions validation template.
