import { NextRequest, NextResponse } from 'next/server';
import { SESSION_COOKIE, verifySessionToken } from '@/lib/auth';

export async function GET(req: NextRequest) {
  const githubConfigured = Boolean(process.env.GITHUB_CLIENT_ID && process.env.GITHUB_CLIENT_SECRET);
  if (!githubConfigured) {
    return NextResponse.json({ authenticated: true, username: null, githubConfigured: false });
  }
  const token = req.cookies.get(SESSION_COOKIE)?.value;
  const username = await verifySessionToken(token);
  return NextResponse.json({
    authenticated: Boolean(username),
    username,
    githubConfigured: true,
  });
}
