# Security

## Reporting

Please report vulnerabilities privately through GitHub: **Security → Report a vulnerability** on this repository. Don't open a public issue for anything that could expose someone's media, credentials or system.

Useful details: the affected file or command, what an attacker or a misbehaving agent could do, and how to reproduce it with synthetic data.

## Scope

In scope: the scripts, the installer, the project adapters and deny list, and anything in the skill's instructions that could lead an agent to modify original media, bypass the deny list, leak private media to a cloud service without consent, or overwrite a project or export.

Out of scope: vulnerabilities in Premiere Pro, prmcp, ffmpeg or your agent. Report those to their maintainers. Do let us know if the skill should defend against them.

## Design notes

- The session register and leases are a cooperative record between agent sessions, not a security boundary.
- The hard boundary for risky Premiere operations is the harness deny list installed by `session.py link`.
- The skill never uploads original video or audio. Viewing frames requires per-project, per-environment consent ([docs/privacy.md](docs/privacy.md)).
