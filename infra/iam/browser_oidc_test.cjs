const { chromium } = require('playwright');
const crypto = require('crypto');
const http = require('http');

const kc = process.env.KEYCLOAK_BASE || 'http://127.0.0.1:8180';
const api = process.env.BACKEND_BASE || 'http://127.0.0.1:8181';
const realm = 'aurora';
const redirect = 'http://127.0.0.1:8799/callback';
const admin = process.env.AURORA_KEYCLOAK_ADMIN_USERNAME;
const adminPassword = process.env.AURORA_KEYCLOAK_ADMIN_PASSWORD;
const timeout = 15000;
const encoded = (v) => new URLSearchParams(v);
const random = (n) => crypto.randomBytes(n || 24).toString('base64url');
const makeVerifier = () => random(32);
const makeChallenge = (v) => crypto.createHash('sha256').update(v).digest('base64url');
const totp = (secret, now = Date.now()) => {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  const normalized = secret.replace(/\s/g, '').toUpperCase();
  if (!/^[A-Z2-7]+={0,6}$/.test(normalized) || normalized.replace(/=+$/, '').length < 16) throw Error('Keycloak returned invalid TOTP Base32 data');
  const unpadded = normalized.replace(/=+$/, '');
  const bits = unpadded.split('').map((c) => alphabet.indexOf(c).toString(2).padStart(5,'0')).join('');
  const bytes = bits.match(/.{8}/g);
  if (!bytes) throw Error('Keycloak returned incomplete TOTP Base32 data');
  const key = Buffer.from(bytes.map((b) => parseInt(b, 2)));
  const counter = Math.floor(now / 1000 / 30);
  const counterBuffer = Buffer.alloc(8); counterBuffer.writeBigUInt64BE(BigInt(counter));
  const digest = crypto.createHmac('sha1', key).update(counterBuffer).digest();
  const offset = digest[digest.length - 1] & 15;
  return String((digest.readUInt32BE(offset) & 0x7fffffff) % 1000000).padStart(6, '0');
};

async function adminToken() {
  let r;
  for (let attempt = 0; attempt < 60; attempt += 1) {
    try { r = await fetch(kc + '/realms/master/protocol/openid-connect/token', {method:'POST', headers:{'content-type':'application/x-www-form-urlencoded'}, body:encoded({grant_type:'password',client_id:'admin-cli',username:admin,password:adminPassword})}); break; } catch (error) { if (attempt === 59) throw Error('admin token request failed: ' + error.message); await new Promise((resolve) => setTimeout(resolve, 1000)); }
  }
  if (!r.ok) throw Error('admin token HTTP ' + r.status);
  return (await r.json()).access_token;
}

async function provision(token) {
  const username = 'browser-admin-' + random(6);
  const password = random(18);
  const user = {username, email:username + '@example.invalid', firstName:'Aurora', lastName:'Integration', enabled:true, emailVerified:true, requiredActions:['CONFIGURE_TOTP'], credentials:[{type:'password',value:password,temporary:false}]};
  const create = await fetch(kc + '/admin/realms/' + realm + '/users', {method:'POST',headers:{'content-type':'application/json',authorization:'Bearer ' + token},body:JSON.stringify(user)});
  if (create.status !== 201) throw Error('user creation HTTP ' + create.status);
  const lookup = await fetch(kc + '/admin/realms/' + realm + '/users?username=' + encodeURIComponent(username), {headers:{authorization:'Bearer ' + token}});
  const id = (await lookup.json())[0].id;
  const role = await fetch(kc + '/admin/realms/' + realm + '/roles/admin', {headers:{authorization:'Bearer ' + token}});
  const map = await fetch(kc + '/admin/realms/' + realm + '/users/' + id + '/role-mappings/realm', {method:'POST',headers:{'content-type':'application/json',authorization:'Bearer ' + token},body:JSON.stringify([await role.json()])});
  if (map.status !== 204) throw Error('role mapping HTTP ' + map.status);
  return {username, password};
}

function callback() {
  let resolve;
  const received = new Promise((done) => { resolve = done; });
  const server = http.createServer((request, response) => {
    resolve(new URL(request.url, redirect));
    const body = 'callback received';
    response.writeHead(200, {'content-type':'text/plain','content-length':String(body.length),'connection':'close'});
    response.end(body);
  });
  return {server, received};
}

function waitForCallback(listener) {
  return Promise.race([listener.received, new Promise((_, reject) => setTimeout(() => reject(Error('callback timeout')), timeout))]);
}

async function closeCallback(listener) {
  await new Promise((resolve, reject) => listener.server.close((error) => error ? reject(error) : resolve()));
}

async function formError(page) {
  const error = page.locator('#input-error:visible, .alert-error:visible, .pf-m-danger:visible, .pf-m-error:visible, [aria-invalid="true"] ~ .kc-feedback-text:visible');
  if (!await error.count()) return null;
  const text = (await error.first().innerText()).trim();
  return text || null;
}

async function waitForStage(page, selector, name) {
  try {
    await page.locator(selector).first().waitFor({state:'visible', timeout});
    return true;
  } catch (error) {
    const message = await formError(page);
    if (message) throw Error(`Keycloak ${name} failed: ${message}`);
    return false;
  }
}

async function authenticate(page, user, verifier, forceLogin = false) {
  const state = random(24);
  const query = new URLSearchParams({client_id:'aurora-web',response_type:'code',scope:'openid',redirect_uri:redirect,state,code_challenge:makeChallenge(verifier),code_challenge_method:'S256'});
  if (forceLogin) query.set('prompt', 'login');
  await page.goto(kc + '/realms/' + realm + '/protocol/openid-connect/auth?' + query, {waitUntil:'domcontentloaded',timeout});
  await page.locator('input[name="username"]').waitFor({state:'visible', timeout});
  console.log('PASS Keycloak login form loaded');
  await page.locator('input[name="username"]').fill(user.username);
  await page.locator('input[name="password"]').fill(user.password);
  await page.locator('button[type="submit"], input[type="submit"]').first().click();
  await page.waitForLoadState('domcontentloaded', {timeout}).catch(() => {});
  if (!user.totpSecret && await waitForStage(page, 'input[name="totp"]', 'TOTP enrollment')) {
    await page.locator('#mode-manual').click();
    await page.locator('#kc-totp-secret-key').waitFor({state:'visible', timeout});
    user.totpSecret = (await page.locator('#kc-totp-secret-key').textContent()).trim();
    if (!user.totpSecret) throw Error('Keycloak TOTP enrollment did not expose a secret');
    const label = page.locator('input[name="userLabel"]');
    if (await label.count()) await label.fill('Aurora browser integration');
    user.lastOtpStep = Math.floor(Date.now() / 30000);
    await page.locator('input[name="totp"]').fill(
      totp(user.totpSecret, user.lastOtpStep * 30000)
    );
    await page.locator('button[type="submit"], input[type="submit"]').first().click();
    await page.waitForLoadState('domcontentloaded', {timeout}).catch(() => {});
    const enrollmentError = await formError(page);
    if (enrollmentError) throw Error(`Keycloak TOTP enrollment failed: ${enrollmentError}`);
    console.log('PASS real Keycloak TOTP enrollment confirmed');
  }
  else if (user.totpSecret && await waitForStage(page, 'input[name="otp"]', 'OTP challenge')) {
    while (Math.floor(Date.now() / 30000) <= user.lastOtpStep) {
      await new Promise(resolve => setTimeout(resolve, 500));
    }
    user.lastOtpStep = Math.floor(Date.now() / 30000);
    await page.locator('input[name="otp"]').fill(
      totp(user.totpSecret, user.lastOtpStep * 30000)
    );
    await page.locator('button[type="submit"], input[type="submit"]').first().click();
    await page.waitForLoadState('domcontentloaded', {timeout}).catch(() => {});
    const otpError = await formError(page);
    if (otpError) throw Error(`Keycloak OTP challenge failed: ${otpError}`);
    console.log('PASS Keycloak OTP challenge completed');
  }
  return state;
}

async function exchange(code, verifier) {
  return fetch(kc + '/realms/' + realm + '/protocol/openid-connect/token', {method:'POST',headers:{'content-type':'application/x-www-form-urlencoded'},body:encoded({grant_type:'authorization_code',client_id:'aurora-web',code,redirect_uri:redirect,code_verifier:verifier})});
}

async function refresh(refreshToken) {
  return fetch(kc + '/realms/' + realm + '/protocol/openid-connect/token', {method:'POST',headers:{'content-type':'application/x-www-form-urlencoded'},body:encoded({grant_type:'refresh_token',client_id:'aurora-web',refresh_token:refreshToken})});
}

async function logout(refreshToken) {
  return fetch(kc + '/realms/' + realm + '/protocol/openid-connect/logout', {method:'POST',headers:{'content-type':'application/x-www-form-urlencoded'},body:encoded({client_id:'aurora-web',refresh_token:refreshToken})});
}

(async () => {
  if (!admin || !adminPassword) throw Error('ephemeral bootstrap credentials are required');
  const user = await provision(await adminToken());
  const browser = await chromium.launch({channel:process.env.PLAYWRIGHT_BROWSER_CHANNEL || undefined,executablePath:process.env.PLAYWRIGHT_EXECUTABLE_PATH || undefined,headless:true,timeout});
  const context = await browser.newContext();
  const page = await context.newPage();
  let listener = callback();
  await new Promise((resolve,reject) => listener.server.listen(8799,'127.0.0.1',(e) => e ? reject(e) : resolve()));
  try {
    const enrollmentVerifier = makeVerifier();
    const enrollmentState = await authenticate(page,user,enrollmentVerifier);
    const enrollmentCallback = await waitForCallback(listener);

    if (enrollmentCallback.searchParams.get('state') !== enrollmentState)
      throw Error('enrollment callback state mismatch');

    const enrollmentCode = enrollmentCallback.searchParams.get('code');
    if (!enrollmentCode) throw Error('enrollment callback lacked code');

    const enrollment = await exchange(enrollmentCode,enrollmentVerifier);
    if (!enrollment.ok)
      throw Error('enrollment exchange HTTP ' + enrollment.status);

    await closeCallback(listener);
    await context.close();

    listener = callback();
    await new Promise((resolve,reject) =>
      listener.server.listen(8799,'127.0.0.1',(e) =>
        e ? reject(e) : resolve()));

    const mfaContext = await browser.newContext();
    const mfaPage = await mfaContext.newPage();

    const validVerifier = makeVerifier();
    const validState = await authenticate(mfaPage,user,validVerifier,true);
    const validCallback = await waitForCallback(listener);
    if (validCallback.searchParams.get('state') !== validState) throw Error('positive callback state mismatch');
    const validCode = validCallback.searchParams.get('code');
    if (!validCode) throw Error('positive callback lacked code');
    const valid = await exchange(validCode,validVerifier);
    if (!valid.ok) throw Error('positive exchange HTTP ' + valid.status);
    const tokenSet = await valid.json();
    const accessToken = tokenSet.access_token;
    if (!tokenSet.refresh_token) throw Error('authorization response lacked refresh token');
    const rotated = await refresh(tokenSet.refresh_token);
    if (!rotated.ok) throw Error('refresh rotation HTTP ' + rotated.status);
    const rotatedSet = await rotated.json();
    if (!rotatedSet.refresh_token || rotatedSet.refresh_token === tokenSet.refresh_token) throw Error('refresh token was not rotated');
    const reused = await refresh(tokenSet.refresh_token);
    if (reused.status !== 400) throw Error('reused refresh token returned HTTP ' + reused.status);
    console.log('PASS refresh token rotation and reuse rejection');
    const logoutResponse = await logout(rotatedSet.refresh_token);
    if (!logoutResponse.ok) throw Error('Keycloak logout HTTP ' + logoutResponse.status);
    const afterLogout = await refresh(rotatedSet.refresh_token);
    if (afterLogout.status !== 400) throw Error('refresh token survived logout with HTTP ' + afterLogout.status);
    console.log('PASS Keycloak logout revoked refresh token');
    const claims = JSON.parse(Buffer.from(accessToken.split('.')[1], 'base64url').toString());
    console.log('OIDC assurance:', JSON.stringify({
      amr: claims.amr ?? null,
      acr: claims.acr ?? null,
      roles: claims.realm_access?.roles ?? []
    }));
    const protectedResponse = await fetch(api + '/api/admin/demo/status',{headers:{authorization:'Bearer ' + accessToken}});
    if (protectedResponse.status !== 200) throw Error('protected endpoint HTTP ' + protectedResponse.status + ': ' + await protectedResponse.text());
    console.log('PASS positive PKCE exchange and protected endpoint HTTP 200');
    await closeCallback(listener);
    listener = callback();
    await new Promise((resolve,reject) => listener.server.listen(8799,'127.0.0.1',(e) => e ? reject(e) : resolve()));
    const expectedVerifier = makeVerifier();
    const negativeContext = await browser.newContext();
    const negativePage = await negativeContext.newPage();
    const negativeState = await authenticate(negativePage,user,expectedVerifier,true);
    const negativeCallback = await waitForCallback(listener);
    if (negativeCallback.searchParams.get('state') !== negativeState) throw Error('negative callback state mismatch');
    const negativeCode = negativeCallback.searchParams.get('code');
    const rejected = await exchange(negativeCode,makeVerifier());
    if (rejected.status !== 400) throw Error('incorrect verifier returned HTTP ' + rejected.status);
    console.log('PASS incorrect PKCE verifier rejected with HTTP 400');
    await negativeContext.close();
  } finally {
    await closeCallback(listener).catch(() => {});
    await browser.close();
  }
})().catch((e) => { console.error('FAIL browser OIDC integration: ' + e.message); process.exitCode = 1; });
