# Security Policy

## Supported Versions
| Version | Supported |
| :--- | :--- |
| `4.x` (`main`) | ✅ Active |
| `< 4.0` | ❌ Upgrade to `v4.0.0` |

## Security Controls in DevMind AI
- **Secrets Protection:** `.env`, `secrets.toml`, `*.key`, `*.pem`, `*.pfx`, `*.p12`, `*.kdbx`, `credentials*.json`, `service-account*.json`, `chroma_db/`, `data/*.pdf`, and `logs/` are excluded via `.gitignore` and `.dockerignore`.
- **Automated Leak Guard:** `scripts/check_release.py` verifies ignore patterns and scans tracked files for token patterns before publishing.
- **Secret Redaction:** `src/config.py` `redact_secrets()` masks configured keys and Google token patterns across API errors, desktop audit logs, telemetry, playbooks, bookmarks, and exports.
- **Human-in-the-Loop Desktop Safety:** `src/desktop_agent.py` blocks secret files, symlinks/junctions, ignored dirs, path traversal, and destructive shell commands; writes require unified diff preview + `approved=True` (with undo backup snapshots); GUI actions require `approved=True` with `FAILSAFE=True`.
- **Citation Grounding:** `src/agent.py` strips fabricated inline PDF citations not present in retrieved ChromaDB chunks.
- **API Protections:** `app/api.py` enforces upload size limits, PDF magic-byte validation, audio extension/size validation, `X-Request-ID`, and per-client sliding-window rate limiting (`API_RATE_LIMIT_PER_MIN`).

## Reporting a Vulnerability
Please open a private security advisory on [GitHub Security Advisories](https://github.com/Harsh18-ux/DevMindAI/security/advisories) or contact the repository owner (`Harsh18-ux`) without posting live secrets or private documents in public issues.
