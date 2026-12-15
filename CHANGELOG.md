# coordledger changelog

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
