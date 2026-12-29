/* node --test tests/page.test.mjs
   Runs the scripts of the website without a browser: the calculation, the form, the grader, the answers of the study and the
   drawings. It needs Node 20 or later and no package. */
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import '../site/dist/grade-browser.js';
import '../site/dist/core.js';
import '../site/dist/draw.js';

const { Aero, Draw, AerotraceGrader: Grader } = globalThis, { FIELDS, KINDS } = Aero;
const site = new URL('../site/dist/', import.meta.url), read = (file) => readFileSync(new URL(file, site), 'utf8');
const data = JSON.parse(read('data/benchmark.json')), study = JSON.parse(read('data/model-study.json'));
const { cases } = data, find = (id) => cases.find((c) => c.id === id);

const near = (a, b, share = 1e-9) => Math.abs(a - b) <= share * Math.max(1e-6, Math.abs(a), Math.abs(b));
const grade = (item, answer) => Grader.gradeSubmission(item, JSON.stringify(answer));
const throughForm = (item, answer) => Aero.toSubmission(item, Aero.fromSubmission(answer, 'reference'));
const failed = (graded) => graded.checks.filter((c) => !c.passed).map((c) => c.id).join();

/* ---- the beam ---- */

test('the page calculates the numbers of the reference', () => {
  let count = 0;
  for (const c of cases) {
    const model = Aero.refModel(c);
    assert.equal(model.complete, c.expected.results.length > 0, `${c.id}: can it be calculated?`);
    if (!model.complete) continue;
    for (const got of Aero.analyse(model)) {
      const want = c.expected.results.find((r) => r.load_case_id === got.id);
      for (const { key } of FIELDS) {
        assert.ok(near(got[key], want[key]), `${c.id} ${got.id} ${key}: ${got[key]} instead of ${want[key]}`);
        count++;
      }
      const { max_moment_location_m: place } = c.physics.cases.find((x) => x.id === got.id);
      assert.ok(near(got.at, place), `${c.id} ${got.id}: the highest stress is at ${got.at} and not at ${place}`);
    }
  }
  assert.equal(count, 96);   // 24 load cases with four numbers each
});

test('integrating the bending moment gives the same tip deflection', () => {
  for (const c of cases.filter((x) => x.expected.results.length)) {
    const m = Aero.refModel(c), EI = (m.E * m.b * m.t ** 3) / 12, N = 4000, h = m.L / N;
    for (const load of m.loads) {
      const M = Aero.moment(m, load);
      let sum = 0;
      for (let i = 0; i < N; i++) sum += M((i + 0.5) * h) * (m.L - (i + 0.5) * h) * h;
      const tip = Aero.deflection(m, load)(m.L);
      assert.ok(Math.abs(sum / EI - tip) < 1e-6 * Math.abs(tip) + 1e-12, `${c.id} ${load.id}: ${sum / EI} instead of ${tip}`);
    }
  }
});

test('the highest released revision gives the documents of the reference', () => {
  for (const c of cases) {
    for (const kind of KINDS) {
      const valid = Aero.docsOf(c, kind).filter((d) => d.status === 'released' && d.applicability === 'CURRENT');
      const top = valid.filter((d) => d.revision === Math.max(...valid.map((x) => x.revision)));
      assert.equal(top.length === 1 ? top[0].id : null, c.expected.evidence[kind], `${c.id}: ${kind}`);
    }
  }
});

/* ---- answers ---- */

test('the reference is accepted, before and after its way through the form', () => {
  for (const c of cases) {
    assert.ok(grade(c, c.expected).strict_pass, c.id);
    const back = throughForm(c, c.expected);
    assert.ok(grade(c, back).strict_pass, `${c.id} through the form`);
    for (const field of ['decision', 'governing_load_case', 'results', 'evidence', 'blockers', 'observations', 'rationale']) {
      assert.deepEqual(back[field], c.expected[field], `${c.id}: ${field}`);
    }
  }
});

test('whoever chooses the right documents, calculates and decides by the limits is accepted', () => {
  for (const c of cases) {
    const { evidence, observations, blockers } = c.expected;
    const answer = { ...Aero.emptyAnswer(c), docs: { ...evidence }, observations, blockers, decision: 'HOLD', governing: null };
    const model = Aero.toModel(Aero.chosen(c, answer));
    if (model.complete) {
      const results = Aero.analyse(model), { slimOk, ratioOk } = Aero.holds(model, results.map((r) => r.tip_deflection_m));
      const share = (r) => Math.max(r.max_stress_pa / model.allow, Math.abs(r.tip_deflection_m) / model.limit);
      const [first] = [...results].sort((a, b) => share(b) - share(a) || (a.id < b.id ? -1 : 1));
      answer.rows = Object.fromEntries(results.map((r) => [r.id, Object.fromEntries(FIELDS.map((f) => [f.key, Aero.cell(r[f.key], f)]))]));
      answer.governing = first.id;
      answer.blockers = [!slimOk && 'slenderness_limit', !ratioOk && 'large_deflection_limit'].filter(Boolean);
      answer.decision = answer.blockers.length ? 'HOLD' : share(first) <= 1 ? 'PASS' : 'FAIL';
    }
    const graded = grade(c, Aero.toSubmission(c, answer));
    assert.ok(graded.strict_pass, `${c.id}: ${failed(graded)}`);
    assert.ok(!grade(c, Aero.toSubmission(c, Aero.emptyAnswer(c))).strict_pass, `${c.id}: an empty answer is accepted`);
  }
});

test('the file for an agent has neither the reference nor the name of the trap', () => {
  for (const c of cases) {
    const got = Aero.candidate(c), text = JSON.stringify({ ...got, instructions: '' });
    assert.deepEqual(Object.keys(got), ['id', 'title', 'instructions', 'documents'], c.id);
    assert.deepEqual(got.documents, c.documents, c.id);
    for (const secret of [c.title, c.family, c.challenge, c.expected.rationale]) assert.ok(!text.includes(secret), `${c.id}: ${secret}`);
  }
});

test('the numbers as the page shows them are exact enough to be typed again', () => {
  for (const c of cases) {
    const answer = Aero.fromSubmission(c.expected, 'own');
    for (const row of Object.values(answer.rows)) {
      for (const f of FIELDS) row[f.key] = { ...row[f.key], v: Aero.read(row[f.key].t) * f.k };
    }
    assert.ok(grade(c, Aero.toSubmission(c, answer)).strict_pass, c.id);
  }
});

test('typed numbers are understood', () => {
  const typed = {
    '1,237.5 MPa': 1237.5, '49.5 N/mm²': 49.5, '49.5N/mm2': 49.5, '−0,45 mm': -0.45, '\u20110.45': -0.45,
    '-21.6 N·m': -21.6, '27 N m': 27, '27 Nm': 27, '1e3': 1000, ' 300 N ': 300, '': null, abc: null, '1.2.3': null, '−': null,
  };
  for (const [text, value] of Object.entries(typed)) assert.equal(Aero.read(text), value, `“${text}”`);
});

test('no JSON that a visitor types breaks the form', () => {
  const [item] = cases;
  for (const value of [null, 0, 'x', [], {}, [null], [{}], [[1]], { a: 1 }]) {
    for (const field of Object.keys(item.expected)) {
      const answer = Aero.fromSubmission({ ...item.expected, [field]: value }, 'own');
      assert.equal(typeof grade(item, Aero.toSubmission(item, answer)).strict_pass, 'boolean', `${field}: ${JSON.stringify(value)}`);
    }
  }
});

test('every planted error is refused', () => {
  const kinds = new Map();
  for (const c of cases) {
    for (const [kind, { on, json }] of Object.entries(Aero.PLANTS)) {
      if (!on(c.expected)) continue;
      const answer = Aero.plant(c, kind), graded = grade(c, answer);
      assert.ok(!graded.strict_pass, `${c.id}: ${kind} is accepted`);
      if (!json) assert.equal(failed(grade(c, throughForm(c, answer))), failed(graded), `${c.id}: ${kind} through the form`);
      kinds.set(kind, (kinds.get(kind) ?? 0) + 1);
    }
  }
  assert.equal(kinds.size, 9);
  assert.equal([...kinds.values()].reduce((sum, n) => sum + n, 0), data.validation.mutation_total);
});

/* ---- the study and the controls ---- */

const asRecorded = (graded, record, name) => {
  assert.equal(graded.strict_pass, record.strict_pass, name);
  assert.equal(graded.score, record.score, `${name}: points`);
  for (const { id, passed } of record.checks) assert.equal(graded.checks.find((c) => c.id === id).passed, passed, `${name}: ${id}`);
};

test('all answers of the study get the verdict of the record', () => {
  const { trials } = Aero.validateStudy(study, data);
  assert.equal(trials.length, 168);
  assert.equal(new Set(trials.map((t) => `${t.case_id}/${Aero.whoOf(t)}`)).size, 168);   // each has an address of its own
  for (const t of trials) {
    const item = find(t.case_id), answer = Aero.trialAnswer(item, t);
    assert.notEqual(answer.rationale, item.expected.rationale, `${t.trial_id} speaks with the words of the reference`);
    asRecorded(grade(item, answer), t, t.trial_id);
    asRecorded(grade(item, throughForm(item, answer)), t, `${t.trial_id} through the form`);
  }
  const wrong = trials.filter((t) => !t.strict_pass);
  assert.equal(wrong.length, Object.keys(Aero.SLIPS).length);
  for (const t of wrong) {   // and the page finds the one wrong number
    const { load, key } = Aero.slipOf(t), item = find(t.case_id);
    assert.deepEqual(Aero.misses(grade(item, Aero.trialAnswer(item, t))), [{ load, key }], t.trial_id);
  }
});

test('all answers of the four controls get the verdict of the record', () => {
  for (const { name, results } of data.baselines) {
    assert.equal(results.length, cases.length);
    assert.ok(Aero.CONTROLS[name], `there are no words for the control ${name}`);
    for (const r of results) {
      const item = find(r.case_id);
      asRecorded(grade(item, r.submission), r, `${name}, ${item.id}`);
      asRecorded(grade(item, throughForm(item, r.submission)), r, `${name}, ${item.id} through the form`);
    }
  }
});

test('a damaged study file is refused', () => {
  const damage = {
    'a trial twice': (s) => s.trials.push(s.trials[0]),
    'a trial less': (s) => s.trials.pop(),
    'a false total': (s) => { s.summary.strict_passes = 168; },
    'a refused answer turned into an accepted one': (s) => { s.trials.find((t) => !t.strict_pass).strict_pass = true; },
    'another decision': (s) => { s.trials[0].reference_decision = 'HOLD'; },
    'an unknown case': (s) => { s.trials[0].case_id = 'AT-099'; },
    'another version of the cases': (s) => { s.meta.public_dataset_hash = 'x'; },
    'no live study': (s) => { s.meta.transport_kind = 'mock'; },
    'no settings': (s) => { delete s.settings; },
  };
  for (const [name, change] of Object.entries(damage)) {
    const copy = structuredClone(study);
    change(copy);
    assert.throws(() => Aero.validateStudy(copy, data), Error, name);
  }
});

/* ---- words, drawings and addresses ---- */

const broken = /undefined|NaN|null|Infinity|\[object/;

test('there are words for everything in the data', () => {
  for (const c of cases) {
    const { name, line, say } = Aero.familyOf(c);
    for (const text of [name, line, say, Aero.differs(c), Aero.reason(c)]) assert.ok(text && !broken.test(text), `${c.id}: ${text}`);
    for (const code of c.expected.blockers) assert.ok(Aero.BLOCKERS[code], code);
    for (const d of c.documents) for (const text of Aero.docLines(d)) assert.ok(text && !broken.test(text), `${c.id} ${d.id}: ${text}`);
  }
  assert.deepEqual(Object.keys(Aero.GATES), data.baselines[0].results[0].checks.map((gate) => gate.id));
  const { content } = find('AT-008').documents.find((d) => d.kind === 'loads');
  assert.equal(Aero.loadLine(content.load_cases[0], 7), '67.44268\u00a0lbf at 3.543307\u00a0in');
});

test('on the first screen the beam ends above the line of the limit, unless the limit is exceeded', () => {
  const pair = JSON.parse(read('index.html').match(/id="pair"[^>]*>([\s\S]*?)<\/script>/)[1]);
  for (const [W, margin] of [[320, 20], [360, 20], [620, 20], [768, 20], [1000, 20], [1440, 100], [2000, 380]]) {
    for (const letter of ['B', 'C']) {
      const svg = Draw.scene(W, margin, pair, pair.t[letter]), [, line] = svg.match(/class="limit" d="M[\d.]+ ([\d.]+)/);
      const low = Math.max(...[...svg.match(/class="edge" d="([^"]+)"/)[1].matchAll(/ ([\d.]+)/g)].map((m) => Number(m[1])));
      assert.ok(!broken.test(svg));
      assert.equal(low < Number(line), pair[letter].decision === 'PASS', `drawing ${letter} with ${W} pixels: ${low} and ${line}`);
    }
  }
});

test('every case can be drawn, on a wide and on a narrow page', () => {
  for (const W of [300, 632]) {
    for (const c of cases) {
      const model = Aero.refModel(c), [load] = model.loads;
      const beam = model.bends ? Draw.bentBy(model, load)
        : { L: 90, b: 40, t: null, thick: [[6, 'A'], [7, 'B']], support: model.support ?? 'cantilever_fixed', load: load && Draw.loadOf(load) };
      const svg = Draw.beam({ W, ...beam, k: 10, sag: 2, rise: 2, label: c.id });
      assert.ok(svg.startsWith('<svg') && svg.endsWith('</svg>') && !broken.test(svg), `${c.id} with ${W} pixels`);
    }
    for (const id of Object.keys(Aero.SLIPS)) assert.ok(!broken.test(Draw.slip(W, find(id))), id);
    assert.ok(!broken.test(Draw.dots(2 * W, cases, study)));
  }
});

test('every address on the page leads somewhere, and the page loads nothing from another host', () => {
  const html = read('index.html'), ids = new Set([...html.matchAll(/ id="([^"]+)"/g)].map((m) => m[1]));
  for (const [, href] of html.matchAll(/ href="([^"]*)"/g)) {
    if (/^https:/.test(href) || /^downloads\//.test(href)) continue;   // scripts/package-release.py writes the downloads
    const [, view, part, who] = href.match(/^#(\w+)(?:\/([^/]+))?(?:\/(.+))?$/) ?? [];
    if (view !== 'lab' || !part) assert.ok(view ? ids.has(href.slice(1)) : existsSync(new URL(href, site)), href);
    else assert.ok(find(part) && (!who || study.trials.some((t) => t.case_id === part && Aero.whoOf(t) === who)), href);
  }
  const loaded = [...html.matchAll(/<(?:script|img|source|iframe)\b[^>]* src="([^"]*)"|<link rel="(?:stylesheet|preload|icon)"[^>]* href="([^"]*)"/g)];
  for (const file of [...loaded.map((m) => m[1] ?? m[2]), ...[...read('styles.css').matchAll(/url\(([^)]+)\)/g)].map((m) => m[1])]) {
    assert.ok(!/^(https?:)?\/\//.test(file) && existsSync(new URL(file, site)), file);
  }
});
