export class DisallowedResearchUrlError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'DisallowedResearchUrlError';
  }
}

const LINKEDIN_HOSTS = ['linkedin.com', 'lnkd.in'];
const LOCAL_HOSTNAMES = new Set([
  'localhost',
  'localhost.localdomain',
  'ip6-localhost',
  'ip6-loopback',
  'metadata.google.internal',
  'metadata',
]);
const TRACKING_PARAMS = new Set([
  'utm_source',
  'utm_medium',
  'utm_campaign',
  'utm_term',
  'utm_content',
  'trk',
  'trkinfo',
  'original_referer',
  'lipi',
]);
const IGNORED_EMAIL_FRAGMENTS = ['.png', '.jpg', '.jpeg', '.svg', '.webp', '.gif', 'sentry', 'example', 'wixpress'];

function stripPort(netloc: string): string {
  let host = netloc.trim().toLowerCase();
  if (host.includes('@')) {
    host = host.split('@').pop() || '';
  }
  if (host.startsWith('[')) {
    const idx = host.indexOf(']');
    if (idx !== -1) return host.slice(1, idx);
  }
  const colonIdx = host.indexOf(':');
  if (colonIdx !== -1) host = host.slice(0, colonIdx);
  return host.replace(/\.+$/, '');
}

function baseDomain(host: string): string {
  const clean = host.toLowerCase().replace(/^\.+|\.+$/g, '');
  return clean.startsWith('www.') ? clean.slice(4) : clean;
}

export function isLinkedInUrl(rawUrl: string): boolean {
  if (!rawUrl) return false;
  try {
    const parsed = new URL(rawUrl.includes('://') ? rawUrl : `https://${rawUrl}`);
    const host = stripPort(parsed.host);
    if (!host) return false;
    return LINKEDIN_HOSTS.some((d) => host === d || host.endsWith(`.${d}`));
  } catch {
    return false;
  }
}

function isPrivateIpv4(host: string): boolean {
  const parts = host.split('.');
  if (parts.length !== 4 || parts.some((p) => !/^\d+$/.test(p))) return false;
  const nums = parts.map((p) => Number(p));
  if (nums.some((n) => n < 0 || n > 255)) return false;
  const [a, b] = nums;
  if (a === 0 || a === 10 || a === 127) return true;
  if (a === 169 && b === 254) return true;
  if (a === 172 && b >= 16 && b <= 31) return true;
  if (a === 192 && b === 168) return true;
  if (a === 100 && b >= 64 && b <= 127) return true;
  return false;
}

export function isPrivateOrLocalHost(host: string): boolean {
  if (!host) return true;
  const h = host.toLowerCase().replace(/\.+$/, '');
  if (
    LOCAL_HOSTNAMES.has(h) ||
    h.endsWith('.local') ||
    h.endsWith('.internal') ||
    h.endsWith('.localhost')
  ) {
    return true;
  }
  if (h === '::1' || h === '::' || h.startsWith('fe80:') || h.startsWith('fc') || h.startsWith('fd')) {
    return true;
  }
  if (isPrivateIpv4(h)) return true;
  if (!h.includes('.')) return true;
  return false;
}

export function validateCompanyWebsiteUrl(rawUrl: string): string {
  const trimmed = (rawUrl || '').trim();
  if (!trimmed) {
    throw new DisallowedResearchUrlError('Company website URL is required.');
  }

  const schemeMatch = trimmed.match(/^([a-zA-Z][a-zA-Z0-9+.-]*):/);
  if (schemeMatch) {
    const scheme = schemeMatch[1].toLowerCase();
    if (scheme !== 'http' && scheme !== 'https') {
      throw new DisallowedResearchUrlError(`Unsupported URL scheme '${scheme}'. Only HTTP(S) is allowed.`);
    }
  }

  const withScheme = schemeMatch ? trimmed : `https://${trimmed}`;
  let parsed: URL;
  try {
    parsed = new URL(withScheme);
  } catch {
    throw new DisallowedResearchUrlError('Invalid company website URL format.');
  }

  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new DisallowedResearchUrlError('Only HTTP and HTTPS company website URLs are allowed.');
  }
  if (parsed.username || parsed.password) {
    throw new DisallowedResearchUrlError('URLs containing embedded credentials are not allowed.');
  }

  const host = stripPort(parsed.host);
  if (isLinkedInUrl(parsed.toString())) {
    throw new DisallowedResearchUrlError(
      'LinkedIn URLs cannot be scraped. Open LinkedIn externally for manual review.',
    );
  }
  if (isPrivateOrLocalHost(host)) {
    throw new DisallowedResearchUrlError(
      `Local, private, or internal host '${host}' is not allowed for website research.`,
    );
  }

  parsed.hash = '';
  return parsed.toString();
}

export function extractEmailsFromText(text: string): string[] {
  const matches = (text || '').match(/[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+/g) || [];
  const valid = new Set<string>();
  for (const m of matches) {
    const lower = m.toLowerCase();
    if (!IGNORED_EMAIL_FRAGMENTS.some((bad) => lower.includes(bad))) {
      valid.add(lower);
    }
  }
  return Array.from(valid).sort();
}

export function extractCanonicalUrlFromHtml(html: string, pageUrl: string): string | null {
  if (!html) return null;
  const linkMatch =
    html.match(/<link[^>]*rel=["'][^"']*\bcanonical\b[^"']*["'][^>]*href=["']([^"']+)["'][^>]*>/i) ||
    html.match(/<link[^>]*href=["']([^"']+)["'][^>]*rel=["'][^"']*\bcanonical\b[^"']*["'][^>]*>/i) ||
    html.match(/<meta[^>]*property=["']og:url["'][^>]*content=["']([^"']+)["'][^>]*>/i);

  const rawHref = linkMatch?.[1]?.trim();
  if (!rawHref) return null;

  try {
    const resolved = new URL(rawHref, pageUrl).toString();
    const validated = validateCompanyWebsiteUrl(resolved);
    const pageHost = baseDomain(stripPort(new URL(pageUrl).host));
    const canonHost = baseDomain(stripPort(new URL(validated).host));
    if (canonHost === pageHost || canonHost.endsWith(`.${pageHost}`) || pageHost.endsWith(`.${canonHost}`)) {
      return validated;
    }
    return null;
  } catch {
    return null;
  }
}

export function extractLinkedInLinksFromHtml(html: string, baseUrl: string, maxLinks = 20): string[] {
  if (!html) return [];
  const links: string[] = [];
  const seen = new Set<string>();
  const anchorRe = /<a\b[^>]*href=["']([^"']+)["'][^>]*>/gi;
  let match: RegExpExecArray | null;

  while ((match = anchorRe.exec(html)) !== null) {
    const rawHref = match[1].trim();
    if (!rawHref || /^(mailto:|tel:|javascript:|#)/i.test(rawHref)) continue;
    try {
      const resolved = new URL(rawHref, baseUrl);
      if (resolved.protocol !== 'http:' && resolved.protocol !== 'https:') continue;
      if (!isLinkedInUrl(resolved.toString())) continue;
      const path = resolved.pathname.replace(/\/+$/, '');
      if (!path || !['/in/', '/company/', '/pub/', '/school/'].some((seg) => path.toLowerCase().includes(seg))) {
        continue;
      }
      const cleanParams = new URLSearchParams();
      resolved.searchParams.forEach((v, k) => {
        if (!TRACKING_PARAMS.has(k.toLowerCase())) cleanParams.append(k, v);
      });
      const q = cleanParams.toString();
      const cleaned = `https://${resolved.host.toLowerCase()}${path}${q ? `?${q}` : ''}`;
      if (!seen.has(cleaned)) {
        seen.add(cleaned);
        links.push(cleaned);
        if (links.length >= maxLinks) break;
      }
    } catch {
      continue;
    }
  }
  return links;
}

export function extractHtmlSummary(html: string, fallbackUrl: string): {
  title: string;
  description: string;
  contentSummary: string;
  canonicalUrl: string | null;
  foundEmails: string[];
  linkedinLinks: string[];
} {
  const titleMatch = html.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
  const title = titleMatch ? titleMatch[1].replace(/\s+/g, ' ').trim() : '';

  const descMatch =
    html.match(/<meta[^>]*name=["']description["'][^>]*content=["']([^"']*)["'][^>]*>/i) ||
    html.match(/<meta[^>]*content=["']([^"']*)["'][^>]*name=["']description["'][^>]*>/i) ||
    html.match(/<meta[^>]*property=["']og:description["'][^>]*content=["']([^"']*)["'][^>]*>/i);
  const description = descMatch ? descMatch[1].replace(/\s+/g, ' ').trim() : '';

  const stripped = html
    .replace(/<script[\s\S]*?<\/script>/gi, ' ')
    .replace(/<style[\s\S]*?<\/style>/gi, ' ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();

  return {
    title,
    description,
    contentSummary: stripped.slice(0, 3500),
    canonicalUrl: extractCanonicalUrlFromHtml(html, fallbackUrl),
    foundEmails: extractEmailsFromText(html),
    linkedinLinks: extractLinkedInLinksFromHtml(html, fallbackUrl),
  };
}
