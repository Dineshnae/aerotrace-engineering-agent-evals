#!/usr/bin/env node
/** Pure Node bridge for cross-language grader regression tests; no browser I/O. */
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
await import(pathToFileURL(resolve(root, 'site/dist/grade-browser.js')).href);
const requests = JSON.parse(readFileSync(0, 'utf8'));
const results = requests.map(({ case: reviewCase, submission, specialNumbers = [] }) => {
  try {
    // JSON cannot transport NaN/Infinity as object values. Recreate those test
    // inputs explicitly so the public decoded-object entry point is exercised.
    for (const { path, value } of specialNumbers) {
      const owner = path.slice(0, -1).reduce((object, key) => object[key], submission);
      owner[path.at(-1)] = { NaN, Infinity, '-Infinity': -Infinity }[value];
    }
    const result = globalThis.AerotraceGrader.gradeSubmission(reviewCase, submission);
    return {
      case_id: result.case_id,
      decision: result.decision,
      strict_pass: result.strict_pass,
      score: result.score,
      schema_valid: result.schema_valid,
      checks: result.checks.map(({ id, passed, weight }) => ({ id, passed, weight })),
    };
  } catch (error) {
    return { unexpected_error: error.name + ': ' + error.message };
  }
});
process.stdout.write(JSON.stringify(results));
