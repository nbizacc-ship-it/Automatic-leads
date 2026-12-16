export function parseLinkedInScopes(rawScopes: string | undefined): string[] {
  const raw = (rawScopes || 'openid profile email').trim();
  const list = raw
    .replace(/,/g, ' ')
    .split(/\s+/)
    .map((s) => s.trim())
    .filter(Boolean);
  return list.length ? list : ['openid', 'profile', 'email'];
}

export function hasLinkedInProfileScope(grantedScopes: string[]): boolean {
  const set = new Set(grantedScopes);
  return set.has('openid') || set.has('profile') || set.has('r_liteprofile');
}

export function isTrustedOAuthOrigin(origin: string, currentOrigin: string): boolean {
  return Boolean(origin && currentOrigin && origin === currentOrigin);
}
