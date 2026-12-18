# Security and privacy

## Controls delivered

- One Civix login for the whole API: officials, citizens and the mobile app
  sign in at `/api/v1/auth/login` and send `Authorization: Bearer <token>`.
  Sessions are stored hashed and can be ended; the role always comes from the
  account, never from the request. The old identity-proxy headers and their
  shared secret are gone. See `docs/trust-backend.md`.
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
  Client --> IdP[OIDC / MFA IdP]
  IdP --> Proxy[Trusted proxy]
  Proxy --> RBAC[FastAPI RBAC]
  RBAC --> Tenant[Municipality scope]
  Tenant --> Command[Domain command]
  Command --> Audit[Append audit + event]
```

Municipal identities should require MFA at the provider. Production must rotate
the proxy secret, restrict direct API network access, use TLS, configure exact
CORS origins, rate-limit at the ingress/Redis layer, scan uploads, and apply
bucket lifecycle/retention policy. Cookie-based deployments additionally need
same-site cookies and CSRF tokens; the current trusted-header API does not use
browser session cookies.

Face/license-plate redaction is represented as an asynchronous privacy state.
No asset is public until processing is complete. Original evidence access is
reserved for roles with `view_sensitive_evidence` and should be logged.
