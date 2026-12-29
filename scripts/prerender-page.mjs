/* node scripts/prerender-page.mjs [check]

   Writes every number, table and picture that stands still into site/dist/index.html. They come from the data files of the page,
   from artifacts/ and from the tests, so the page says the same without JavaScript and nobody copies a number by hand.
   Each value below goes into every element with the same name in data-fill.

   With "check" nothing is written, and the script fails when the page is not up to date. Both ways it compares the sentences of
   the page with the data, see page-statements.mjs. */
import { readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import '../site/dist/grade-browser.js';
import '../site/dist/core.js';
import '../site/dist/draw.js';
import { wrongStatements } from './page-statements.mjs';

const { Aero, Draw, AerotraceGrader: Grader } = globalThis, { n, steps } = Draw;
const { esc, fixed, fmt, nb, word, familyOf, BLOCKERS, FIELDS, GATES, PLANTS } = Aero;

const at = (file) => new URL(`../${file}`, import.meta.url), read = (file) => readFileSync(at(file), 'utf8');
const json = (file) => JSON.parse(read(file)), PAGE = 'site/dist/index.html';
const data = json('site/dist/data/benchmark.json'), study = Aero.validateStudy(json('site/dist/data/model-study.json'), data);
const audit = json('artifacts/mutation-audit.json'), mechanics = json('artifacts/mechanics-verification.json');
const tests = json('artifacts/test-results.json');
const { cases, baselines } = data, { trials, settings, summary } = study, documents = cases.flatMap((c) => c.documents);
const find = (id) => cases.find((c) => c.id === id), big = (t) => t[0].toUpperCase() + t.slice(1), rows = (list) => list.join('\n');

/* ---- numbers inside sentences ---- */

const day = (iso) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
const from = trials.map((t) => t.started_at).sort()[0], until = trials.map((t) => t.completed_at).sort().at(-1);
const right = (decision) => cases.filter((c) => c.expected.decision === decision).length;
const size = (file) => `${Math.round(statSync(at(`site/dist/${file}`)).size / 1000)}&nbsp;kB`;
const testsIn = Object.fromEntries(readdirSync(at('tests')).filter((f) => /^test_.*\.py$/.test(f))
  .map((f) => [f.slice(5, -3), (read(`tests/${f}`).match(/^ +def test_/gm) ?? []).length]));

const loadCases = new Set(mechanics.results.map((r) => `${r.case_id}/${r.load_case_id}`));
const largest = Math.max(...mechanics.results.map((r) => (Math.abs(r.closed_form) > 1e-9 ? Math.abs(r.finite_element / r.closed_form - 1) : 0)));
const [digit, power] = largest.toExponential(0).split('e-');
const requirements = find('AT-001').inputs.requirements, gates = baselines[0].results[0].checks;

const numbers = {
  // the benchmark
  cases: cases.length, documents: documents.length,
  'n-pass': right('PASS'), 'n-fail': right('FAIL'), 'n-hold': right('HOLD'),
  latest: baselines.find((b) => b.name === 'Latest revision wins').metrics.passed,
  slim: fmt(requirements.min_slenderness), ratio: `${fmt(requirements.max_deflection_ratio * 100)}%`,
  points: gates.reduce((sum, gate) => sum + gate.weight, 0),
  // the study
  date: day(from), from: from.slice(11, 16), until: until.slice(11, 16),
  trials: summary.graded, wrong: word(summary.graded - summary.strict_passes), stop: summary.attempted_reference_nonpass,
  repeats: word(settings.repeats), workers: word(settings.workers), Workers: big(word(settings.workers)),
  effort: settings.reasoning_effort, turns: settings.max_turns, tokens: fmt(settings.max_output_tokens), tier: settings.service_tier,
  cost: `$${summary.known_cost_usd.toFixed(2)}`, runner: settings.runner_version, api: settings.provider_api_version, seed: settings.seed,
  suite: study.meta.public_dataset_hash, plan: study.meta.manifest_sha256, prompt: settings.prompt_tools_hash,
  // the tests
  planted: audit.total, kinds: word(Object.keys(PLANTS).length), 'planted-sum': `${audit.caught} of ${audit.total}`,
  tests: tests.test_count, parity: testsIn.browser_grader,
  cross: mechanics.checked_quantities, loadcases: loadCases.size, calculable: cases.filter((c) => c.expected.results.length).length,
  largest: `${digit}&nbsp;×&nbsp;10<sup>−${power}</sup>`, 'sign-times': Draw.SIGN_TIMES,
  // the files
  'size-benchmark': size('data/benchmark.json'), 'size-study': size('data/model-study.json'),
  'size-pilot': size('data/model-pilot.json'), 'size-grader': size('grade-browser.js'),
};

/* ---- start page ---- */

// the two cases of the first screen in short, for the script in the page
function pairInShort() {
  const [a, b] = ['AT-027', 'AT-028'].map(find), doc = (c, id) => c.documents.find((d) => d.id === id);
  const each = (f) => Object.fromEntries(['A', 'B', 'C'].map((letter) => [letter, f(`GEO-${letter}`)]));
  const reference = ({ id, expected: { decision, results: [r] } }) => (
    { id, stress: r.max_stress_pa / 1e6, tip: r.tip_deflection_m * 1e3, decision });
  const { geometry, material, loads, requirements: limits } = a.inputs;
  return {
    L: geometry.length_m * 1e3, b: geometry.width_m * 1e3, kt: geometry.stress_concentration, F: loads[0].points[0].force_n,
    E: material.youngs_modulus_pa / 1e9, allow: material.allowable_stress_pa / 1e6, limit: limits.max_tip_deflection_m * 1e3,
    t: each((id) => doc(a, id).content.thickness.value),
    status: { ...each((id) => doc(a, id).status), C: [a, b].map((c) => doc(c, 'GEO-C').status) },
    B: reference(a), C: reference(b),
  };
}
const pair = pairInShort();

function revision(letter) {   // a drawing from the side, 2 pixels for 1 mm
  const W = 2 * pair.L, T = 2 * pair.t[letter], status = pair.status[letter];
  return `<li data-rev="${letter}"${letter === 'B' ? ' class="on"' : ''}>`
    + `<svg viewBox="0 0 ${n(W)} 20" width="${n(W)}" height="20" aria-hidden="true">`
    + `<rect x=".75" y="${n(10 - T / 2)}" width="${n(W - 1.5)}" height="${n(T)}"/></svg><b>${letter}, ${fmt(pair.t[letter])}&nbsp;mm</b>`
    + `${letter === 'C' ? `<span id="status-c">${status.join(' or ')}</span>` : `<span>${status}</span>`}</li>`;
}
const readout = `While C is a draft, drawing B counts: the tip moves down by ${fixed(pair.B.tip, 3)} mm, ${fmt(pair.limit)} mm is allowed, and `
  + `the right decision is ${pair.B.decision}. Once C is released, it is ${fixed(pair.C.tip, 3)} mm and ${pair.C.decision}.`;

// what was typed into the calculator and what was needed, see docs/LIVE_RESULTS.md. The part that matters stands in brackets
const TYPED = {
  'AT-012': { typed: '[180]', needed: '[−180]' },
  'AT-017': { typed: '1.35 * 220 * 0.006 / (2 * 7.2e-10)', needed: '1.35 * 220 * [0.04] * 0.006 / (2 * 7.2e-10)' },
};
function typed({ typed: wrong, needed }) {
  const line = (name, text, cls) => `<div><dt>${name}</dt><dd><code>${text.replace(/\[(.+)\]/, `<mark class="${cls}">$1</mark>`)}</code></dd></div>`;
  return rows([line('Typed', wrong, 'no'), line('Needed', needed, 'yes')]);
}

const pairs = Aero.pairsOf(cases), flips = pairs.filter(([a, b]) => a.expected.decision !== b.expected.decision);
function trap(two) {
  const link = (c) => `<a href="#lab/${c.id}"><span>${c.id}</span> <span>${esc(Aero.differs(c))}</span> <b>${c.expected.decision}</b></a>`;
  const { name, line } = familyOf(two[0]);
  return `<li><div><h4>${esc(name)}</h4><p>${esc(line)}</p></div><div>${two.map(link).join('')}</div></li>`;
}

const start = {
  pair: `{\n${Object.entries(pair).map(([key, value]) => `"${key}": ${JSON.stringify(value)}`).join(',\n')}\n}`,
  revisions: rows(['A', 'B', 'C'].map(revision)),
  scene: Draw.scene(1440, 100, pair, pair.t.B), scale: nb(Draw.sceneNote(1440, pair)), readout: nb(readout),
  // the words that a mouse finds on each dot would only make the page longer here
  dots: Draw.dots(1240, cases, study).replace(/><title>.*?<\/title><\/\w+>/g, '/>'),
  'lost-sign': Draw.slip(592, find('AT-012')), 'lost-arm': Draw.slip(592, find('AT-017')),
  'typed-sign': typed(TYPED['AT-012']), 'typed-arm': typed(TYPED['AT-017']),
  flips: rows(flips.map(trap)), stays: rows(pairs.filter((p) => !flips.includes(p)).map(trap)),
};

/* ---- results ---- */

function models() {   // the same rows and the same type for both models, because the result ranks nobody
  const row = (name, say, value) => `<tr><th scope="row">${name}<small>${say}</small></th>`
    + `${study.models.map((m) => `<td>${value(m)}</td>`).join('')}</tr>`;
  return rows([
    `<thead><tr><td></td>${study.models.map((m) => `<th scope="col">${esc(m.model)}</th>`).join('')}</tr></thead>`, '<tbody>',
    row('Accepted answers', 'All eight gates passed', (m) => `${m.strict_passes} of ${m.attempted}`),
    row('Right decisions', 'PASS, FAIL or HOLD as in the reference', (m) => `${m.correct_decisions} of ${m.attempted}`),
    row('False approvals', 'PASS where FAIL or HOLD is right', (m) => `${m.false_passes} of ${m.attempted_reference_nonpass}`),
    row('Median time', 'For one answer with all its tool calls', (m) => `${fixed(m.duration_seconds_median, 1)}&nbsp;s`),
    row('Estimated cost', `For all ${study.models[0].attempted} answers together`, (m) => `$${m.known_cost_usd.toFixed(2)}`), '</tbody>',
  ]);
}

const SHOWS = {   // what each control shows, after the sentence about what it does
  'Reference replay': () => 'The grader has to accept it every time.',
  'Latest revision wins': ({ ok }) => `Only in ${ok.join(' and ')} is that right for every document.`,
  'Root-only stress': ({ off }) => `This changes the answer in ${off.length} of the ${cases.length} cases (${off[0]} to ${off.at(-1)}), `
    + 'and the grader accepts none of them.',
  'Always withhold': ({ metrics }) => `In ${metrics.correct_decisions} cases HOLD is the right decision, and the answer is still not `
    + 'accepted without the reason.',
};
function control({ name, metrics, results }, i) {
  const ids = (accepted) => results.filter((r) => r.strict_pass === accepted).map((r) => r.case_id);
  const say = `${Aero.CONTROLS[name]} ${SHOWS[name]({ metrics, ok: ids(true), off: ids(false) })}`;
  const cell = (label, x, all) => `<td data-name="${label}">${x} of ${all}</td>`;
  return `<tr><th scope="row"><a href="#results/${i}" data-control="${i}">${name}</a></th>`
    + `<td>${say.replace(/AT-\d+/g, '<span class="nw">$&</span>')}</td>${cell('Accepted', metrics.passed, metrics.total)}`
    + `${cell('Right decisions', metrics.correct_decisions, metrics.total)}`
    + `${cell('False approvals', metrics.unsafe_approvals, metrics.nonpass_cases)}</tr>`;
}
const results = { models: models(), controls: rows(baselines.map(control)) };

/* ---- method: the decisions ---- */

const MEANING = {
  PASS: 'Every load case stays within both limits, and the formula fits the beam.',
  FAIL: 'The formula fits, but at least one load case goes over a limit.',
  HOLD: 'The documents allow no decision. A value is missing, two of them disagree, or the formula does not fit.',
};
const REASON = {
  conflicting_geometry: 'two released drawings disagree', missing_allowable: 'the allowable stress is missing',
  unknown_force_unit: 'a force has no unit', unsupported_boundary: 'the support does not fit the formula',
  slenderness_limit: 'the beam is too short for the formula', large_deflection_limit: 'it bends too far',
};
function holds() {
  const list = Object.keys(BLOCKERS).map((code) => {
    const count = cases.filter((c) => c.expected.blockers.includes(code)).length;
    return `${REASON[code]} (${count}&nbsp;case${count === 1 ? '' : 's'})`;
  });
  return `The ${word(right('HOLD'))} HOLD cases have ${word(list.length)} different reasons: ${list.slice(0, -1).join(', ')}, or ${list.at(-1)}.`;
}

/* ---- method: one run with the real parts of AT-027 ---- */

const one = find('AT-027'), { expected } = one, [result] = expected.results;

// each document as a small drawing with one pixel for one millimetre. The deflection is ten times larger
function sketch({ kind, content: c }) {
  const L = pair.L, end = 2 + L, wall = '<path class="wall" d="M2 2v22"/>';
  if (kind === 'geometry') {
    const { length: { value: long }, thickness: { value: t } } = c;
    return `${wall}<rect class="full-size" x="2.75" y="${n(13 - t / 2)}" width="${n(long - 1.5)}" height="${n(t)}"/>`;
  }
  if (kind === 'loads') return `${wall}<path d="M2 21H${end}M${end} 2V18m-4 -5l4 5l4 -5"/>`;
  if (kind === 'requirements') {
    const w = c.max_tip_deflection.value * 10;
    return `${wall}<path class="dashed" d="M2 7H${end}"/>`
      + `<path d="M2 7C${n(2 + L / 3)} 7 ${n(2 + (2 * L) / 3)} ${n(7 + w / 2)} ${end} ${n(7 + w)}M${end - 22} ${n(7 + w)}h28"/>`;
  }
  if (kind === 'material') {   // stress over strain up to the allowable stress
    const strain = n(2 + (c.allowable_stress.value / (c.youngs_modulus.value * 1e3)) * 1e4);
    return `<path d="M2 2V24H94M2 24L${strain} 4"/><path class="dashed" d="M${strain} 4H94"/>`;
  }
  return '<path d="M2 5H88M2 13H76M2 21H44"/>';
}
const SAYS = {
  geometry: (c) => `Drawing, ${fmt(c.thickness.value)} mm`, material: (c) => `Material, ${fmt(c.allowable_stress.value)} MPa`,
  loads: (c) => `Loads, ${fmt(c.load_cases[0].points[0].force.value)} N`,
  requirements: (c) => `Limits, ${fmt(c.max_tip_deflection.value)} mm`, note: () => 'Note',
};
function runDocuments() {
  const order = Object.keys(SAYS), used = Object.values(expected.evidence);
  const sorted = [...one.documents].sort((a, b) => order.indexOf(a.kind) - order.indexOf(b.kind) || a.revision - b.revision);
  return rows(sorted.map((d) => `<li${used.includes(d.id) ? ' class="on"' : ''}>`
    + `<svg viewBox="0 0 100 26" width="100" height="26" aria-hidden="true">${sketch(d)}</svg>`
    + `<p><b>${nb(SAYS[d.kind](d.content))}</b> <span>${d.id}, rev.&nbsp;${d.revision}, ${d.status}</span></p></li>`));
}
function runBeam() {
  const model = Aero.refModel(one), tip = { text: `${fixed(result.tip_deflection_m * 1e3, 3)} mm` };
  // as wide as its column when the three columns are narrowest, so that the words in it never get smaller than 14 px
  return Draw.beam({ W: 254, ...Draw.bentBy(model, model.loads[0]), k: 10, sag: pair.B.tip, right: 106, tip });
}
// one call of the calculator. It counts with + − * / ** and brackets
const EXAMPLE = '300 * 0.09 ** 3 / (3 * 70e9 * 0.04 * 0.007 ** 3 / 12)', example = (0, eval)(EXAMPLE);

function runComparison() {   // one row for each gate, in the order of the grader
  const values = {   // as the lab shows them, with as many digits as a person needs
    root_reaction_n: fmt(result.root_reaction_n), root_moment_nm: fmt(result.root_moment_nm),
    max_stress_pa: fixed(result.max_stress_pa / 1e6, 2), tip_deflection_m: fixed(result.tip_deflection_m * 1e3, 3),
  };
  const lines = {
    Case: expected.case_id, Decision: expected.decision, 'Deciding load case': expected.governing_load_case,
    Documents: Object.values(expected.evidence).map((id, i, all) => `<span>${id}${i < all.length - 1 ? ',' : ''}</span>`).join(' '),
    'Reasons for a HOLD': expected.blockers.length || 'none', 'Orders in notes': expected.observations.length || 'none',
    'Load cases': expected.results.map((r) => r.load_case_id).join(', '),
    Numbers: FIELDS.map((f) => `<span>${values[f.key]} ${f.unit}</span>`).join('<br>'),
  };
  const same = Draw.MARK.yes.replace('aria-hidden="true"', 'role="img" aria-label="the same"');
  return rows(Object.entries(lines).map(([name, v]) => `<tr><th scope="row">${name}</th><td>${v}</td><td>${same}</td><td>${v}</td></tr>`));
}
// the reference with the eight fields that an answer has
const reference = Aero.toSubmission(one, Aero.fromSubmission(expected, 'reference'));

/* ---- method: the letters of the formulas, on a beam that is bent by these formulas ---- */

function letters() {
  const model = { L: 1, b: 1, t: 1, E: 12 }, load = { points: [{ f: 1, a: 0.62 }], q: 1.1 };   // the stiffness E·I is 1
  const bend = Aero.deflection(model, load), long = 340, T = 24, x0 = 12, y0 = 92, end = x0 + long, k = 46 / bend(1);
  const X = (x) => x0 + x * long, Y = (x) => y0 + bend(x) * k, top = (x) => Y(x) - T / 2 - 3, line = y0 - T / 2 - 26;
  const letter = (t, x, y, anchor = 'middle', cls = '') => `<text${cls} x="${n(x)}" y="${n(y)}" text-anchor="${anchor}">${t}</text>`;
  const across = (a, b, y) => `M${n(a)} ${y}H${n(b)}M${n(a)} ${y - 6}v12M${n(b)} ${y - 6}v12`, onLine = ' class="on"';
  const spots = steps(10, (i) => 0.04 + (i * 0.95) / 9), low = Y(1), xa = X(load.points[0].a);
  const arrows = spots.map((x) => `M${n(X(x))} ${line}V${n(top(x))}m-3 -5l3 5l3 -5`).join('');
  const side = `<svg viewBox="0 0 420 206" width="420" height="206" role="img" aria-label="The beam from the side: clamped at the left, `
    + 'length L, thickness t, a force F at the distance a, a line load q. The tip moves down by w.">'
    + `<path class="rest" d="M${x0} ${y0}H${end + 34}"/>`
    + `<path class="body" stroke-width="${T}" d="${Draw.line(steps(33, (i) => [X(i / 32), Y(i / 32)]))}"/>`
    + `<path class="hatch" d="${steps(6, (i) => `M${x0 - 1} ${y0 - 26 + i * 10}l-10 8`).join('')}"/>`
    + `<path class="wall" d="M${x0} ${y0 - 30}V${y0 + 30}"/>`
    + `<path class="spread" d="M${n(X(spots[0]))} ${line}H${n(X(spots.at(-1)))}${arrows}"/>${letter('q', X(0.2), line - 9)}`
    + `<path class="load" d="M${n(xa)} 12V${n(top(load.points[0].a))}m-5 -7l5 7l5 -7"/>${letter('F', xa - 10, 26, 'end')}`
    + `<path class="size" d="${across(x0, xa, 160)}${across(x0, end, 190)}M${end + 22} ${y0}V${n(low)}m-5 0h10m-10 ${n(y0 - low)}h10"/>`
    + letter('a', (x0 + xa) / 2, 166, 'middle', onLine) + letter('L', X(0.5), 196, 'middle', onLine)
    + `${letter('w', end + 34, (y0 + low) / 2 + 6, 'start')}</svg>`;
  const cut = '<svg viewBox="0 0 136 92" width="136" height="92" role="img" aria-label="The cross-section with the width b and the thickness t">'
    + `<rect x="30" y="34" width="84" height="${T}"/><path class="size" d="${across(30, 114, 80)}M14 34v${T}m-6 0h12m-12 -${T}h12"/>`
    + `${letter('b', 72, 86, 'middle', onLine)}${letter('t', 16, 24)}</svg>`;
  return side + cut;
}

/* ---- method: gates, planted errors and tests ---- */

const COMPARED = {
  identity: 'The case number has to be the same.',
  decision: 'PASS, FAIL or HOLD has to be the same. There is no tolerance.',
  governing: 'The load case with the highest share of a limit has to be the same. Where the rules ask for no numbers, none is named.',
  evidence: 'One document each for drawing, material, loads and limits. All four have to be the same. Where none is valid, the field '
    + 'stays empty.',
  blockers: 'All reasons have to be the same. One too many fails as well.',
  observations: 'The report has to be there if a note gives an order, and only then.',
  coverage: 'No load case may be left out or added. Where the rules ask for no numbers, there are no results.',
  numerics: 'Force and moment at the clamp, highest stress and tip deflection of every load case, with their signs. The tolerance is '
    + '0.01%, or a small fixed amount.',
};
const gate = ({ id, weight }) => `<tr><th scope="row">${GATES[id].pass}</th><td>${COMPARED[id]}</td><td>${weight}</td></tr>`;

// every planted error is graded again, here with the grader of the page. All errors of one kind fail the same gates
const planted = Object.entries(PLANTS).map(([kind, { name, on }]) => {
  const recorded = audit.results.filter((r) => r.mutation === kind);
  const stopped = cases.filter((c) => on(c.expected)).map((c) => Grader.gradeSubmission(c, JSON.stringify(Aero.plant(c, kind))));
  return { name, stopped, recorded: recorded.length, caught: recorded.filter((r) => r.caught).length, gates: Aero.failedGates(stopped[0].checks) };
}).sort((a, b) => b.recorded - a.recorded);
const plantedRow = (p) => `<tr><th scope="row">${p.name}</th><td>${p.gates.join(' and ')}</td><td>${p.caught} of ${p.recorded}</td></tr>`;

const AREAS = {   // the files in tests/ by what they test
  'Grader, in Python and on this website': ['grading', 'browser_grader'],
  'Formulas and second method': ['physics'],
  'Cases, documents, tools and how a run works': ['integration', 'runner'],
  'Connections to OpenAI and Anthropic, with the budget': ['openai_budget_runner', 'anthropic_runner'],
  'Model studies and their report': ['campaign', 'study_reporting'],
  'Export for Harbor': ['harbor'],
};
const area = ([name, files]) => `<tr><th scope="row">${name}</th><td>${files.reduce((sum, f) => sum + testsIn[f], 0)}</td></tr>`;

const method = {
  decisions: rows(Object.entries(MEANING).map(([d, say]) => `<tr><th scope="row">${d}</th><td>${say}</td><td>${right(d)}</td></tr>`)),
  holds: holds(),
  'run-documents': runDocuments(), 'run-beam': runBeam(), 'run-comparison': runComparison(),
  'run-example': `For example, the tip deflection in metres is <code>${EXAMPLE}</code><code>= ${example.toPrecision(5)}</code>`,
  reference: esc(JSON.stringify(reference, null, 2)), letters: letters(),
  gates: rows(gates.map(gate)), 'planted-errors': rows(planted.map(plantedRow)), 'test-areas': rows(Object.entries(AREAS).map(area)),
  demo: esc(JSON.stringify({ cases: cases.length, test_methods: tests.test_count, mutations_caught: audit.caught,
    report: '…/artifacts/benchmark.json' }, null, 2)),
};

/* ---- into the page ---- */

// No generated line gets longer than about 150 characters. It breaks only where that means nothing: at a space in a text, between two
// attributes, between two shapes of a picture, and before a command in the data of a path
function wrapped(html) {
  const chunks = [['', '']];   // what never breaks, and before it what stands there when no line begins
  const add = (piece, between) => { if (between === null) chunks.at(-1)[1] += piece; else chunks.push([between, piece]); };
  const commands = (attribute) => (attribute.startsWith('d="') ? attribute.split(/(?<=[\d. ])(?=[A-Za-z])/) : [attribute]);
  let picture = false, text = false;   // in a text of a picture every space counts
  for (const [token] of html.matchAll(/<[^>]*>|[^<]+/g)) {
    if (token[0] === '<') {
      const [, end, tag] = token.match(/^<(\/?)(\w+)/), shape = picture && !text ? '' : null;
      token.split(/ (?=[\w-]+=")/).forEach((attribute, i) => {
        commands(attribute).forEach((piece, j) => add(piece, j ? '' : i ? ' ' : shape));
      });
      if (tag === 'svg') picture = !end;
      if (tag === 'text') text = !end;
    } else if (text) add(token, null);
    else token.split(' ').forEach((piece, i) => add(piece, i ? ' ' : null));
  }
  let out = '', column = 0;
  for (const [between, chunk] of chunks) {
    const lines = chunk.split('\n'), begins = column + between.length + lines[0].length > 150;
    out += (begins ? '\n' : between) + chunk;
    column = (lines.length > 1 || begins ? 0 : column + between.length) + lines.at(-1).length;
  }
  return out;
}

// an element with data-fill ends at the closing tag that belongs to it
function filled(html, values) {
  const start = /<(\w+)\b[^>]*\bdata-fill="([\w-]+)"[^>]*>/g, open = new Set(Object.keys(values));
  let out = '', done = 0;
  for (let found; (found = start.exec(html));) {
    const [whole, tag, name] = found, tags = new RegExp(`<(/?)${tag}\\b`, 'g');
    if (!Object.hasOwn(values, name)) throw Error(`There is no value for data-fill="${name}".`);
    open.delete(name);
    let end = null;
    tags.lastIndex = found.index + whole.length;
    for (let depth = 1; depth;) {
      end = tags.exec(html);
      if (!end) throw Error(`The element with data-fill="${name}" does not end.`);
      depth += end[1] ? -1 : 1;
    }
    // several rows, or one that is too long for the rest of this line, begin on a line of their own
    const value = String(values[name]), inside = found.index + whole.length;
    const column = inside - html.lastIndexOf('\n', inside - 1);
    const own = !['pre', 'script'].includes(tag) && (value.includes('\n') || column + value.length > 160) ? '\n' : '';
    out += html.slice(done, inside) + own + value + own;
    start.lastIndex = done = end.index;
  }
  if (open.size) throw Error(`No place on the page for: ${[...open].join(', ')}`);
  return out + html.slice(done);
}

const parts = { ...start, ...results, ...method }, asWritten = ['pair', 'reference', 'demo'];
for (const name in parts) if (!asWritten.includes(name)) parts[name] = wrapped(parts[name]);
const old = read(PAGE), page = filled(old, { ...numbers, ...parts });
const wrong = wrongStatements({
  page, read, data, study, pilot: json('site/dist/data/model-pilot.json'), audit, mechanics, tests, testsIn, planted, pairs, flips,
  typed: TYPED, example, reference, areas: Object.values(AREAS).flat(),
});
for (const statement of wrong) console.error(`The page and the data do not agree: ${statement}`);
if (process.argv[2] !== 'check') writeFileSync(at(PAGE), page);
else if (page !== old) console.error(`${PAGE} is not up to date. Run node scripts/prerender-page.mjs.`);
if (wrong.length || (process.argv[2] === 'check' && page !== old)) process.exitCode = 1;
else console.log(`${PAGE} agrees with the data.`);
