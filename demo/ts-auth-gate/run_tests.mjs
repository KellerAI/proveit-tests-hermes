import { run } from 'node:test';
import { writeFileSync } from 'node:fs';

const [, , flag, path] = process.argv;
if (flag !== '--summary' || !path) throw new Error('Usage: node run_tests.mjs --summary FILE');

const summary = { exit_code: 0, passed: 0, failed: 0, errors: 0, skipped: 0, total: 0, test_cases: {} };
for await (const { type, data } of run({ isolation: 'none', files: ['test/auth_gate.test.mjs'] })) {
  if (type !== 'test:pass' && type !== 'test:fail') continue;
  const status = data.skip || data.todo ? 'skipped' : type === 'test:pass' ? 'passed' : 'failed';
  summary.test_cases[data.name] = status;
  summary[status]++;
  summary.total++;
  if (status === 'failed') console.error(data.name, data.details.error);
}
if (!summary.total) summary.errors++;
summary.exit_code = Number(Boolean(summary.failed || summary.errors));
writeFileSync(path, JSON.stringify(summary, null, 2) + '\n');
process.exitCode = summary.exit_code;
