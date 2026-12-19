# Security and privacy

## Controls delivered

- There is one login for the whole API (`/api/v1/auth/*`). Officials, citizens
  and the mobile app sign in the same way and send `Authorization: Bearer`.
  Role and municipality come from the database, never from the request. Citizens
  can sign up and only ever become CITIZEN; official accounts come from an
  administrator script. There is no identity-proxy secret and role headers are ignored.
- A centralized role-to-permission matrix is enforced in FastAPI dependencies,
  plus municipality ownership checks in command handlers and queries.
- Original media uses signed, short-lived private S3 upload URLs. MIME and size
  are allow-listed; SHA-256 is required; public/redacted keys are separate.
- Municipal changes write administrative audit records and incident lifecycle
  events. Suppression cannot omit its justification.
- Public APIs use explicit response construction and visibility filters.
- Default security headers deny framing and unrelated browser capabilities.
- Secrets are environment-only; `.env.example` contains placeholders.

```mermaid
flowchart LR
  Client --> Login[Civix login: bearer session]
  Login --> RBAC[FastAPI RBAC]
  RBAC --> Tenant[Municipality scope]
  Tenant --> Command[Domain command]
  Command --> Audit[Append audit + event]
```

Municipal accounts should get MFA before production. Production must restrict
direct API network access, use TLS, configure exact
CORS origins, rate-limit at the ingress/Redis layer, scan uploads, and apply
bucket lifecycle/retention policy. Cookie-based deployments additionally need
same-site cookies and CSRF tokens; the current trusted-header API does not use
browser session cookies.

Face/license-plate redaction is represented as an asynchronous privacy state.
No asset is public until processing is complete. Original evidence access is
reserved for roles with `view_sensitive_evidence` and should be logged.
