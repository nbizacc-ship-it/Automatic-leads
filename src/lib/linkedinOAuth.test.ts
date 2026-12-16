import test from 'node:test';
import assert from 'node:assert/strict';
import {
  hasLinkedInProfileScope,
  isTrustedOAuthOrigin,
  parseLinkedInScopes,
} from './linkedinOAuth.ts';

test('LinkedIn scope parsing, profile scope gating, and OAuth origin trust checks', () => {
  assert.deepEqual(parseLinkedInScopes(undefined), ['openid', 'profile', 'email']);
  assert.deepEqual(parseLinkedInScopes('openid, profile'), ['openid', 'profile']);
  assert.equal(hasLinkedInProfileScope(['openid', 'email']), true);
  assert.equal(hasLinkedInProfileScope(['email']), false);

  assert.equal(isTrustedOAuthOrigin('https://app.example.com', 'https://app.example.com'), true);
  assert.equal(isTrustedOAuthOrigin('https://evil.example.com', 'https://app.example.com'), false);
  assert.equal(isTrustedOAuthOrigin('', 'https://app.example.com'), false);
});
