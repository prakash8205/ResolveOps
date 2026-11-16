# Runbook: Identity (Beta) — SYNTHETIC
Owner team: Identity.
- **SSO redirect loop**: check whether the OIDC state/nonce cookies reach the callback. A cross-site `form_post` callback needs `SameSite=None; Secure` cookies.
- **Users logged out too early**: confirm the unit of the session lifetime setting (seconds vs minutes) in the token service.
- **MFA not prompted**: review every path that creates an authenticated session (login, password reset, magic link); all must pass through the MFA step.
Security issues are severity 1 when a control is bypassed; inform the security officer.
