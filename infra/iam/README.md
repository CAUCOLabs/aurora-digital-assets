# Local IAM integration

Aurora uses Keycloak 26.8.3 for the isolated phase 05 integration. The
official multi-architecture image is pinned to manifest digest
`sha256:d4b6ba7b426d96b94d4b47d631d6eaa435c86a4857785491522aec92c51bc222`
and provides AMD64 and ARM64 manifests. Keycloak is Apache License 2.0 and
supports OpenID Connect, PKCE, TOTP and JWKS key rotation. This is a local
development/test deployment; `start-dev` and HTTP are explicitly not
production settings.

`realm.json` contains no users or credentials. The integration test creates
ephemeral users and passwords through the local Keycloak admin API, then
deletes the isolated Compose project and volume.

The backend validates RS256 access tokens against the configured issuer,
audience, expiry, required claims and cached JWKS. A missing signing key
forces one refresh, covering rotation without accepting an untrusted key.
The browser architecture uses Authorization Code + PKCE and session-scoped
storage; long-lived tokens are not placed in localStorage. Production TLS,
refresh-token rotation policy, external session management and recovery
controls remain deployment decisions for later phases.

Run the Docker-backed Phase 05-B smoke integration from a host terminal with:

```sh
bash infra/iam/run_phase05b_host.sh
```

It uses disposable credentials, performs real browser TOTP enrollment and
authentication, checks the protected admin endpoint and unauthenticated
rejection, then removes the isolated Compose project and volume.
