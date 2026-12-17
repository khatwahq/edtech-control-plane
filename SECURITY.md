# Security policy

## Reporting a vulnerability

Please report a suspected vulnerability **privately**, through GitHub's private vulnerability reporting: the
**Security** tab of this repository, then **Report a vulnerability**. Do not open a public issue or pull request for it,
and do not include working exploit details anywhere public.

Useful to include: what is affected (file, endpoint or page), how to reproduce it, and what an attacker could do with
it. We aim to acknowledge a report within 3 working days and to tell you what we will do about it within 10.

## Scope

In scope: the code in this repository (the control-plane API, the web panel, the signer, the deploy scripts and the
CI workflows).

Out of scope: servers and domains not built from this repository, denial of service by volume, social engineering,
and findings that need an already-compromised staff account or host (the design for those is in
[docs/SECURITY_AND_PERMISSIONS.md](docs/SECURITY_AND_PERMISSIONS.md)).

## Testing

Test only against your own local copy (see [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)). Do not test against any
deployed panel, and do not access, change or keep data that is not yours.

## Supported versions

Only the latest commit on `main` is supported. Fixes are made there.
