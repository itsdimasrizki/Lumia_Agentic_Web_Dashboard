import { NextRequest, NextResponse } from 'next/server';
import { createSessionToken, SESSION_COOKIE } from '@/lib/auth';

export async function GET(req: NextRequest) {
  const code = req.nextUrl.searchParams.get('code');
  const clientId = process.env.GITHUB_CLIENT_ID;
  const clientSecret = process.env.GITHUB_CLIENT_SECRET;
  const origin = req.nextUrl.origin;

  if (!code || !clientId || !clientSecret) {
    return NextResponse.redirect(`${origin}/?auth_error=missing_code`);
  }

  const tokenRes = await fetch('https://github.com/login/oauth/access_token', {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify({ client_id: clientId, client_secret: clientSecret, code }),
  });
  const tokenData = await tokenRes.json().catch(() => ({}));
  const accessToken = tokenData.access_token;
  if (!accessToken) {
    return NextResponse.redirect(`${origin}/?auth_error=token_failed`);
  }

  const userRes = await fetch('https://api.github.com/user', {
    headers: { Authorization: `Bearer ${accessToken}`, 'User-Agent': 'Lumia-Dashboard' },
  });
  const userData = await userRes.json().catch(() => ({}));
  const username = String(userData.login || '').trim();
  const allowed = (process.env.ALLOWED_GITHUB_USERNAME || '').trim().toLowerCase();

  if (!username || (allowed && username.toLowerCase() !== allowed)) {
    return NextResponse.redirect(`${origin}/?auth_error=forbidden`);
  }

  const sessionToken = await createSessionToken(username);
  const res = NextResponse.redirect(`${origin}/`);
  res.cookies.set(SESSION_COOKIE, sessionToken, {
    httpOnly: true,
    sameSite: 'lax',
    secure: origin.startsWith('https://'),
    path: '/',
    maxAge: 7 * 24 * 60 * 60,
  });
  return res;
}
