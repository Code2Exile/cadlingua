# Security policy

Please do **not** open a public issue for a security problem. Report it privately through
GitHub: **Security → Report a vulnerability** on this repository.

Include what you found, how to reproduce it and the version or commit you tested. You will get an
answer as soon as possible; there is no bug bounty.

Scope notes:

- Your DeepL key lives in `.env` or `engine/config/default_config.json`, both ignored by git.
  Never paste a key into an issue.
- The upload endpoint accepts DXF only and has a size limit (`MAX_UPLOAD_MB`).
