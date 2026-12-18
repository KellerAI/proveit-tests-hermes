import { createHmac, timingSafeEqual } from 'node:crypto';

const permissions = new Map([
  ['admin', ['read', 'audit', 'deploy', 'manage']],
  ['auditor', ['read', 'audit']],
  ['operator', ['read', 'deploy']],
  ['viewer', ['read']],
]);

const encode = value => Buffer.from(JSON.stringify(value)).toString('base64url');
const decode = part => JSON.parse(Buffer.from(part, 'base64url').toString('utf8'));
const mac = (input, key) => createHmac('sha256', key).update(input).digest('base64url');

export function signSession(claims, key) {
  const input = encode({ alg: 'HS256', typ: 'JWT' }) + '.' + encode(claims);
  return input + '.' + mac(input, key);
}

export function authorize(token, action, key, now = Math.floor(Date.now() / 1000)) {
  const deny = reason => ({ status: 'DENY', reason, role: null, subject: null });
  try {
    if (!/^[\w-]+\.[\w-]+\.[\w-]+$/.test(token)) return deny('malformed');
    const [header, body, signature] = token.split('.');
    const expected = mac(header + '.' + body, key);
    if (signature.length !== expected.length) return deny('signature');
    if (!timingSafeEqual(Buffer.from(signature), Buffer.from(expected))) return deny('signature');
    if (decode(header).alg !== 'HS256') return deny('algorithm');
    const { exp, iss, aud, sub, role, scopes } = decode(body);
    if (!Number.isSafeInteger(exp) || exp <= now) return deny('expired');
    if (iss !== 'sessions' || aud !== 'console') return deny('origin');
    if (typeof sub !== 'string' || !sub.trim()) return deny('subject');
    if (!permissions.get(role)?.includes(action)) {
      return { status: 'DENY', reason: 'role', role, subject: sub };
    }
    if (!Array.isArray(scopes) || !scopes.includes(action)) return deny('scope');
    return { status: 'ALLOW', reason: 'granted', role, subject: sub };
  } catch {
    return deny('malformed');
  }
}
