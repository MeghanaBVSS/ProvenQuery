# Security policy

## Reporting a vulnerability

Please report it privately through [GitHub's vulnerability form](https://github.com/MeghanaBVSS/ProvenQuery/security/advisories/new) and not in a public issue. Include the version or commit, the steps to reproduce it, and what an attacker could do with it.

Fixes are made on `main`. There are no maintained older versions.

## What counts

Especially useful are reports about:

- SQL that passes the validator and does more than one SELECT or a plain `CREATE INDEX`
- a way to write to, or change, the source database
- an escape from the sandbox role or, in Docker Compose, from the sandbox network
- stored passwords or API keys that appear in a response or a log
- database content that makes a model bypass the audit

## Known limits

There are no user accounts, and the API accepts one shared token. Exposing the app without an authenticating proxy in front is unsupported. The [security model](docs/ARCHITECTURE.md#security-model) describes the layers.
