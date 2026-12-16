# Security policy

Please do **not** open a public issue for a security problem. Report it privately through
GitHub: **Security → Report a vulnerability** on this repository.

Include what you found, how to reproduce it and the version or commit you tested. You will get an
answer as soon as possible; there is no bug bounty.

Scope notes:

- Your DeepL key lives in `.env` or `engine/config/default_config.json`, both ignored by git.
  Never paste a key into an issue.
- The upload endpoint accepts DXF only and has a size limit (`MAX_UPLOAD_MB`). The size is checked while the body is
  read, so an oversize upload is received before it is refused.
- Threat model: CADlingua is a tool you run for yourself and has no login. It answers write requests only when they
  come from `localhost`, `127.0.0.1`, `::1` or a host you list in `ALLOWED_HOSTS`, and refuses requests whose `Origin`
  is another site, so a web page open in your browser cannot use it. That does not protect it on a network: do not
  publish its port (`-p 127.0.0.1:8000:8000` in Docker) and put your own access control in front before exposing it.
