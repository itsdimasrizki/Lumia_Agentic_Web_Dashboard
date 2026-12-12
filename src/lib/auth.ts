export const SESSION_COOKIE = 'lumia_session';

function getSecret(): string {
  return (
    process.env.AUTH_COOKIE_SECRET ||
    process.env.GITHUB_CLIENT_SECRET ||
    process.env.HERMES_BRIDGE_SECRET ||
    'lumia-dev-fallback-secret'
  );
}

async function hmacSign(payload: string): Promise<string> {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey(
    'raw',
    enc.encode(getSecret()),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign']
  );
  const sig = await crypto.subtle.sign('HMAC', key, enc.encode(payload));
  return Array.from(new Uint8Array(sig))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

export async function createSessionToken(username: string): Promise<string> {
  const exp = Date.now() + 7 * 24 * 60 * 60 * 1000;
  const payload = `${username}|${exp}`;
  const sig = await hmacSign(payload);
  return `${payload}|${sig}`;
}

export async function verifySessionToken(token: string | undefined | null): Promise<string | null> {
  if (!token) return null;
  const parts = token.split('|');
  if (parts.length !== 3) return null;
  const [username, expStr, sig] = parts;
  const exp = Number(expStr);
  if (!username || !Number.isFinite(exp) || Date.now() > exp) return null;
  const expected = await hmacSign(`${username}|${expStr}`);
  if (sig !== expected) return null;
  const allowed = (process.env.ALLOWED_GITHUB_USERNAME || '').trim().toLowerCase();
  if (allowed && username.toLowerCase() !== allowed) return null;
  return username;
}
