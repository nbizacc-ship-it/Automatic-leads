import test from 'node:test';
import assert from 'node:assert/strict';
import {
  DisallowedResearchUrlError,
  extractCanonicalUrlFromHtml,
  extractEmailsFromText,
  extractLinkedInLinksFromHtml,
  isLinkedInUrl,
  validateCompanyWebsiteUrl,
} from './researchPolicy';

test('blocks LinkedIn URLs and shortlinks before network access', () => {
  for (const url of [
    'https://www.linkedin.com/in/jane-doe',
    'https://linkedin.com/company/acme',
    'https://uk.linkedin.com/in/founder',
    'http://lnkd.in/abc123',
  ]) {
    assert.equal(isLinkedInUrl(url), true);
    assert.throws(() => validateCompanyWebsiteUrl(url), DisallowedResearchUrlError);
  }
});

test('blocks private, loopback, metadata, and unsafe schemes', () => {
  for (const url of [
    'http://127.0.0.1:8000/',
    'http://localhost:3000/',
    'http://169.254.169.254/latest/meta-data/',
    'http://192.168.1.10/',
    'javascript:alert(1)',
    'file:///etc/passwd',
  ]) {
    assert.throws(() => validateCompanyWebsiteUrl(url), DisallowedResearchUrlError);
  }
});

test('normalizes valid company websites and extracts canonical + outbound LinkedIn links', () => {
  assert.equal(validateCompanyWebsiteUrl('acme-robotics.com/about#team'), 'https://acme-robotics.com/about');

  const html = `
    <html>
      <head>
        <link rel="canonical" href="https://acme-robotics.com/" />
      </head>
      <body>
        <a href="https://www.linkedin.com/company/acme-robotics/?trk=footer">LI</a>
        <a href="https://www.linkedin.com/in/jane-founder?lipi=abc">Founder</a>
        <a href="https://www.linkedin.com/feed/">Feed</a>
        <p>Contact hello@acme-robotics.com</p>
      </body>
    </html>
  `;
  assert.equal(extractCanonicalUrlFromHtml(html, 'https://www.acme-robotics.com/home'), 'https://acme-robotics.com/');
  assert.deepEqual(extractLinkedInLinksFromHtml(html, 'https://acme-robotics.com'), [
    'https://www.linkedin.com/company/acme-robotics',
    'https://www.linkedin.com/in/jane-founder',
  ]);
  assert.deepEqual(extractEmailsFromText(html), ['hello@acme-robotics.com']);
});
