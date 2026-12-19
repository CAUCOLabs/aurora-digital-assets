const verifierKey = 'aurora_oidc_code_verifier'
const tokenKey = 'aurora_access_token'

function base64Url(bytes: Uint8Array): string {
  let value = ''
  bytes.forEach((byte) => { value += String.fromCharCode(byte) })
  return btoa(value).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '')
}

export async function beginOidcLogin(issuer: string, clientId: string, redirectUri: string) {
  const verifier = base64Url(crypto.getRandomValues(new Uint8Array(32)))
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier))
  const challenge = base64Url(new Uint8Array(digest))
  sessionStorage.setItem(verifierKey, verifier)
  const query = new URLSearchParams({ client_id: clientId, response_type: 'code', scope: 'openid', redirect_uri: redirectUri, code_challenge: challenge, code_challenge_method: 'S256' })
  window.location.assign(`${issuer}/protocol/openid-connect/auth?${query.toString()}`)
}

export function saveAccessToken(token: string) {
  sessionStorage.setItem(tokenKey, token)
}

export function accessTokenExpired(token = sessionStorage.getItem(tokenKey)): boolean {
  if (!token) return true
  try {
    const payload = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
    return typeof payload.exp !== 'number' || payload.exp <= Math.floor(Date.now() / 1000)
  } catch {
    return true
  }
}

export function clearAccessToken() {
  sessionStorage.removeItem(tokenKey)
  sessionStorage.removeItem(verifierKey)
}
