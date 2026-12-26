# Reporting a security issue in SkyUse

[Report privately on GitHub](https://github.com/adrianweidig/sky_use/security/advisories/new) if SkyUse might act outside a grant, capture the wrong window, reveal private information or install an untrusted build. Include the SkyUse version, OS, CPU architecture, client, access mode, expected result and the smallest reproduction with synthetic data. A timing trace or error code is often enough.

Please keep real screenshots, recordings, cookies, credentials, window handles, session tokens, speech, model prompts, local database files and installation logs out of public issues. Redact identifying details in private reports too. To stop input immediately press Esc. End a single session with its own `skyuse_stop`.

Use [ordinary issues](https://github.com/adrianweidig/sky_use/issues/new/choose) for non-sensitive bugs. For a finding that affects the original Freefall code, use [the upstream project's private reporting instructions](https://github.com/walidboulanouar/freefall/security/policy). Never send personal data to either project to demonstrate a bug.

For Live failures, [read the local diagnostic codes](docs/live.md#when-live-goes-quiet-or-stops). The reports can reveal when a session ran and which permissions were active. Share only the minimal relevant codes. You can turn off storage and clear previous sessions in **Details → Live diagnostics**.

## Scope

Reports for the current stable release and `main` are welcome. The project has no guaranteed response time or commercial support contract. Report model hosting, billing and account problems to the provider concerned. SkyUse consumes configured services. It does not own those accounts.

See the [dated security review](docs/security-review.md), [update verification](docs/updates.md), [desktop sessions](docs/sessions.md), [phone pairing](docs/phone-link.md) and [local memory controls](docs/memory.md).
