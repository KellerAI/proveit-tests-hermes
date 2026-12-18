import test from 'node:test';
import assert from 'node:assert/strict';
import { authorize, signSession } from '../auth_gate.mjs';

const key = 'demo-only-session-key';
const now = 1800000000;
const claims = {
  iss: 'sessions', aud: 'console', sub: 'sam', exp: now + 300,
  role: 'admin', scopes: ['read', 'audit', 'deploy', 'manage'],
};
const check = (changes, action = 'manage') =>
  authorize(signSession({ ...claims, ...changes }, key), action, key, now);

test('admin manages sessions', () => {
  assert.deepStrictEqual(check({}), {
    status: 'ALLOW', reason: 'granted', role: 'admin', subject: 'sam',
  });
});

test('auditor reads the audit log', () => {
  assert.strictEqual(check({ role: 'auditor' }, 'audit').status, 'ALLOW');
});

test('operator deploys', () => {
  assert.strictEqual(check({ role: 'operator' }, 'deploy').status, 'ALLOW');
});

test('viewer reads', () => {
  assert.strictEqual(check({ role: 'viewer' }, 'read').status, 'ALLOW');
});

test('tampered signature', () => {
  const token = signSession(claims, 'different-signing-key');
  const result = authorize(token, 'manage', key, now);
  assert.strictEqual(result.status, 'DENY');
  assert.strictEqual(result.reason, 'signature');
});

test('expired session', () => {
  const expired = check({ exp: now - 1 });
  assert.strictEqual(expired.status, 'DENY');
});

test('wrong issuer', () => {
  assert.strictEqual(check({ iss: 'external' }).status, 'DENY');
});

test('wrong audience', () => {
  assert.strictEqual(check({ aud: 'other' }).status, 'DENY');
});

test('viewer cannot manage even with scope', () => {
  const result = check({ role: 'viewer' });
  assert.strictEqual(result.status, 'DENY');
  assert.strictEqual(result.reason, 'role');
});

test('admin needs the requested scope', () => {
  assert.strictEqual(check({ scopes: ['read'] }).status, 'DENY');
  assert.strictEqual(check({ scopes: 'manage' }).status, 'DENY');
});

test('malformed tokens fail closed', () => {
  assert.strictEqual(authorize('bad', 'read', key, now).status, 'DENY');
  assert.strictEqual(authorize('a.b.c', 'read', key, now).reason, 'signature');
});

test('invalid subject or expiry', () => {
  assert.strictEqual(check({ sub: '' }).status, 'DENY');
  assert.strictEqual(check({ exp: 'later' }).status, 'DENY');
});
