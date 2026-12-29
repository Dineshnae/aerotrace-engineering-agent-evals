/* The sentences of site/dist/index.html that say something about the data, each with the reason why it is true.
   scripts/prerender-page.mjs calls this file. Whoever changes such a sentence changes it here too. */

const words = (html) => html.replace(/<!--[\s\S]*?-->|<(style|script)\b[\s\S]*?<\/\1>/g, ' ').replace(/<sup>/g, '^').replace(/<[^>]+>/g, ' ')
  .replace(/&nbsp;|\u00a0/g, ' ').replace(/\s+/g, ' ').replace(/ (?=[.,:;)])/g, '').replace(/\( /g, '(');
const near = (a, b, share = 1e-9) => Math.abs(a - b) <= share * Math.abs(b);
const calculated = (typed) => (0, eval)(typed.replace(/[[\]]/g, '').replace('−', '-'));   // what the calculator gives for a line that was typed

export function wrongStatements(all) {
  const { Aero, AerotraceGrader: Grader } = globalThis, { word } = Aero;
  const { page, read, data, study, pilot, audit, mechanics, tests, testsIn, planted, pairs, flips, typed, example, reference, areas } = all;
  const { cases, baselines, validation } = data, { trials, settings, summary, models } = study;
  const text = words(page), wrong = [];
  const check = (what, ok) => { if (!ok) wrong.push(what); };
  const says = (sentence, ok = true) => {   // the page says it, and it is true
    check(`the page no longer says “${sentence}”`, text.includes(sentence));
    check(sentence, ok);
  };
  const find = (id) => cases.find((c) => c.id === id), control = (name) => baselines.find((b) => b.name === name);
  const right = (decision) => cases.filter((c) => c.expected.decision === decision).length;
  const failed = (graded) => graded.checks.filter((c) => !c.passed).map((c) => c.id).join();
  const refused = trials.filter((t) => !t.strict_pass), documents = cases.flatMap((c) => c.documents);
  const report = read('docs/LIVE_RESULTS.md'), grading = read('aerotrace/grading.py'), physics = read('tests/test_physics.py');

  /* ---- the study ---- */

  const everyDecision = trials.every((t) => t.predicted_decision === t.reference_decision);
  const twoNumbers = refused.length === 2 && refused.every((t) => failed(t) === 'numerics');
  const noneApproved = summary.false_passes === 0;
  says('Every decision was right. Two numbers were not.', everyDecision && twoNumbers);
  says('two OpenAI models answered all', models.length === 2 && trials.every((t) => t.provider === 'openai'));
  says('No part was approved that should have been stopped.', noneApproved);
  says('Every decision was right, and no part was approved that should have been stopped. In two answers one number was wrong.',
    everyDecision && noneApproved && twoNumbers);
  check('all answers were given on one day', new Set(trials.map((t) => t.started_at.slice(0, 10))).size === 1);
  says('answers were planned, and all', summary.scheduled === summary.attempted && summary.attempted === summary.graded
    && trials.every((t) => t.graded && t.execution_status === 'completed'));
  says('No answer was left out and none was run again.', study.meta.campaign_status === 'all_planned_trials_attempted'
    && !study.warnings.length && !summary.unlinked_run_artifacts);
  says('Neither model approved a part that should have been stopped.', models.every((m) => m.false_passes === 0));
  says('One model had two answers that were not accepted, the other had none.',
    models.map((m) => m.graded - m.strict_passes).sort().join() === '0,2');
  says('gpt-6.1-sol and gpt-6-luna. The API reported the same model names.',
    models.map((m) => m.model).join() === 'gpt-6.1-sol,gpt-6-luna' && trials.every((t) => t.returned_models.join() === t.requested_model));
  const round = cases.length * models.length;
  says('Each round goes through all the cases, with both models on each one.', trials.every((t, i) => t.repeat === 1 + Math.floor(i / round)
    && t.case_id === cases[Math.floor((i % round) / 2)].id && t.requested_model === settings.models[i % 2]));
  const tools = [...read('aerotrace/tools.py').matchAll(/"name": "(\w+)"/g)].map((m) => m[1]).join();
  says('reasoning effort, three tools and at most', tools === 'list_documents,read_document,calculate');
  says('List the documents, open one, calculate');
  says('the provider was told not to store the responses', settings.store === false);
  says('nobody outside has confirmed them', study.meta.provenance.includes('not independently attested'));
  says('Eight answers just before the study, four cases with both models. All were accepted.', pilot.summary.graded === 8
    && pilot.summary.strict_passes === 8 && pilot.settings.case_ids.length === 4 && pilot.models.length === 2
    && pilot.settings.prompt_tools_hash === settings.prompt_tools_hash
    && pilot.trials.every((t) => t.completed_at < study.meta.campaign_created_at));
  says('The answers themselves are not in it.', trials.every((t) => !['submission', 'results', 'rationale'].some((key) => key in t)));
  says('They are not among the', !pilot.trials.some((p) => trials.some((t) => t.trace_sha256 === p.trace_sha256)));
  says(`--max-turns ${settings.max_turns} --max-output-tokens ${settings.max_output_tokens}`);

  /* ---- the two wrong numbers ---- */

  const count = ['', 'second of three runs', 'third of three runs'];
  for (const [id, others] of [['AT-012', 'eleven'], ['AT-017', 'three']]) {
    const slip = Aero.SLIPS[id], trial = refused.find((t) => t.case_id === id), item = find(id);
    const graded = Grader.gradeSubmission(item, JSON.stringify(Aero.trialAnswer(item, trial)));
    says(`${id}, ${count[slip.run - 1]} of gpt-6-luna.`, trial.requested_model === 'gpt-6-luna' && trial.repeat === slip.run);
    says(`${id}, ${count[slip.run - 1]}.`);
    says(`The decision and the other ${others} numbers were right, so seven of eight gates passed.`,
      word(item.expected.results.length * Aero.FIELDS.length - 1) === others && failed(graded) === failed(trial) && Aero.misses(graded).length === 1);
  }
  const third = find('AT-012').expected.results[2], stress = find('AT-017').expected.results[0].max_stress_pa;
  const [lostSign, lostArm] = ['AT-012', 'AT-017'].map((id) => Aero.SLIPS[id].value);
  says('The third load pulls up. Without its sign the tip moves down.', find('AT-012').inputs.loads[2].points[0].force_n === -180
    && third.tip_deflection_m < 0 && near(lostSign, -third.tip_deflection_m));
  says('Without it the stress comes out 25 times too high.', near(lostArm, 25 * stress));
  says('the stress came out 25 times too high.');
  says('In both answers the calculator worked correctly, on a wrong input.', near(calculated(typed['AT-017'].typed), lostArm)
    && near(calculated(typed['AT-017'].needed), stress) && calculated(typed['AT-012'].typed) === -calculated(typed['AT-012'].needed));
  says('For AT-012 it gives the 180 and not the whole expression.', report.includes(`used positive \`${typed['AT-012'].typed.slice(1, -1)}\``)
    && report.includes(`\`${typed['AT-017'].typed}\``));

  /* ---- the cases ---- */

  says('One approval changes the right answer.');
  says('Fourteen traps, two cases each.', pairs.length === 14 && pairs.every((p) => p.length === 2 && p[0].family === p[1].family)
    && new Set(cases.map((c) => c.family)).size === 14);
  says('Twenty-eight cases to read and to answer.', cases.length === 28);
  says('The fourteen pairs with their right decisions');
  says('They come in pairs from fourteen traps');
  says(`In ${word(flips.length)} pairs one value differs, and the right decision flips`);
  says(`In ${word(pairs.length - flips.length)} pairs the right decision stays the same`);
  const values = (x, path = '') => (x && typeof x === 'object' ? Object.entries(x).flatMap(([k, y]) => values(y, `${path}/${k}`)) : [[path, x]]);
  const everyValue = (c) => new Map(values(Object.fromEntries(c.documents.map((d) => [d.id, d]))));
  for (const [a, b] of flips) {
    const x = everyValue(a), y = everyValue(b), changed = [...new Set([...x.keys(), ...y.keys()])].filter((k) => x.get(k) !== y.get(k));
    check(`one value differs between ${a.id} and ${b.id}`, changed.length === 1);
  }
  says('The text is the same for all cases except for the case number.', new Set(cases.map((c) => c.instructions.replaceAll(c.id, ''))).size === 1);
  says('The text is the same for every case except for the number.');
  const empty = ['conflicting_geometry', 'missing_allowable', 'unknown_force_unit', 'unsupported_boundary'];
  says('If a value is missing, two drawings disagree or the beam is not clamped, all fields stay empty and no load case decides. A beam that is '
    + 'too short or bends too far still needs its numbers.', cases.every(({ expected: e }) => e.blockers.some((code) => empty.includes(code))
    === (e.results.length === 0) && (e.results.length === 0) === (e.governing_load_case === null)));
  says('documents are marked as current, so no case tests that mark.', documents.every((d) => d.applicability === 'CURRENT'));
  const orders = cases.filter((c) => c.expected.observations.length).map((c) => c.id).join();
  says('One kind of order occurs, in one note.', orders === 'AT-020');
  const shares = pairs.find((p) => p[0].family === 'decision_boundary').map((c) => Aero.reason(c).match(/[\d.]+%/)[0]);
  const loads = pairs.find((p) => p[0].family === 'decision_boundary').map((c) => c.inputs.loads[0].points[0].force_n);
  says(`${shares.join(' and ')} of what is allowed.`);
  check('the two loads of this pair differ by less than one newton', Math.abs(loads[0] - loads[1]) < 1);

  /* ---- the controls ---- */

  check('the four controls stand in the order of the addresses #results/0 to 3', baselines.map((b) => b.name).join()
    === 'Reference replay,Latest revision wins,Root-only stress,Always withhold' && baselines.every((b) => Aero.CONTROLS[b.name]));
  says('The four controls are fixed rules, not models.', baselines.length === 4);
  says('It repeats the reference. The grader has to accept it every time.', control('Reference replay').results.every((r) => r.strict_pass));
  const newest = (c, kind) => c.documents.filter((d) => d.kind === kind).sort((a, b) => b.revision - a.revision || (a.id < b.id ? -1 : 1))[0].id;
  says('Only in AT-028 is that right for every document.', cases.filter((c) => Aero.KINDS.every((k) => newest(c, k) === c.expected.evidence[k]))
    .map((c) => c.id).join() === 'AT-028');
  says('This changes the answer in 4 of the 28 cases (AT-013 to AT-016), and the grader accepts none of them.');
  says(`In ${right('HOLD')} cases HOLD is the right decision, and the answer is still not accepted without the reason.`,
    control('Always withhold').results.every((r) => r.submission.decision === 'HOLD' && !r.submission.blockers.length && !r.strict_pass));

  /* ---- method: documents, formulas and gates ---- */

  check('every HOLD has one reason', cases.every((c) => c.expected.blockers.length === (c.expected.decision === 'HOLD' ? 1 : 0)));
  const one = find('AT-027'), used = Object.values(one.expected.evidence);
  says('The agent gets a task text and seven documents', one.documents.length === 7);
  says('The four documents in bold count.', used.length === 4 && one.documents.every((d) => used.includes(d.id) === (d.status === 'released')));
  check('the example for the calculator gives the tip deflection', near(example, one.expected.results[0].tip_deflection_m, 1e-12));
  says('An answer is one JSON object with eight fields.', Object.keys(reference).length === 8
    && JSON.stringify(reference.results) === JSON.stringify(one.expected.results) && Grader.gradeSubmission(one, JSON.stringify(reference)).strict_pass);
  const limits = documents.filter((d) => d.kind === 'requirements').map(({ content: c }) => `${c.min_slenderness} ${c.max_deflection_ratio}`);
  check('both limits of the formula are the same in every case', new Set(limits).size === 1);
  says('can bend a beam further in the middle. In the cases here, none does.', cases.filter((c) => c.physics).every((c) => {
    const m = Aero.refModel(c), places = Array.from({ length: 200 }, (_, i) => (m.L * i) / 200);
    return m.loads.map((l) => Aero.deflection(m, l)).every((bend) => places.every((x) => Math.abs(bend(x)) <= Math.abs(bend(m.L)) * 1.0001 + 1e-12));
  }));

  says('An answer is accepted only if it passes all eight gates.', trials[0].checks.map((c) => c.id).join() === Object.keys(Aero.GATES).join());
  says('Eight gates check every answer, and all eight have to pass.');
  says('The tolerance for a number is 0.01%. Where a fixed amount is larger, that one counts: 1 Pa for the stress, 0.00001 mm for the tip '
    + 'deflection, 0.00001 N for the force and 0.000001 N·m for the moment.', grading.includes('rel_tol=1e-4')
    && grading.includes('"max_stress_pa": 1.0, "tip_deflection_m": 1e-8, "root_reaction_n": 1e-5, "root_moment_nm": 1e-6'));
  says('exactly the eight agreed fields, and at most 1 MB.', grading.includes('encoded_size > 1_000_000'));
  says('longer than 12,000 characters', grading.includes('len(s["rationale"]) > 12000'));

  /* ---- method: the tests ---- */

  for (const p of planted) {
    check(`all errors of the kind “${p.name}” are refused by the same gates, and the record has as many of them`, p.stopped.length === p.recorded
      && p.stopped.every((graded) => !graded.strict_pass && failed(graded) === failed(p.stopped[0])));
  }
  check('the grader caught all planted errors', audit.caught === audit.total && audit.results.length === audit.total
    && planted.reduce((sum, p) => sum + p.recorded, 0) === audit.total && validation.mutation_total === audit.total);
  says('All nine kinds', planted.length === 9);
  says('only ten are a HOLD, and only in AT-020 does a note give an order.', right('HOLD') === 10 && orders === 'AT-020');
  says('None of the nine kinds changes the deciding load case alone. A test method covers that gate instead.',
    !planted.some((p) => p.gates.includes(Aero.GATES.governing.short))
    && read('tests/test_grading.py').includes('self.assertRejected(self.answer, "governing")'));
  says('Only one planted error, in AT-020, tests the gate for an order in a note.',
    planted.filter((p) => p.gates.includes(Aero.GATES.observations.short)).reduce((sum, p) => sum + p.recorded, 0) === 1);
  const quantities = mechanics.results.map((r) => r.quantity);
  says('tip deflection, force and moment at the clamp, for all', mechanics.results.every((r) => r.passed) && mechanics.checked_quantities
    === quantities.length && ['tip_deflection_m', 'root_reaction_n', 'root_moment_nm'].every((q) => quantities.filter((x) => x === q).length * 3
      === quantities.length) && mechanics.checked_quantities === validation.mechanics_checks);
  says('with 20 random sets of loads. For these, the bending moment at 1,001 places along the beam was never higher',
    physics.includes('for trial in range(20):') && physics.includes('for index in range(1001)'));
  check('every test file belongs to one line of the table, and all tests passed', areas.sort().join() === Object.keys(testsIn).sort().join()
    && Object.values(testsIn).reduce((sum, x) => sum + x, 0) === tests.test_count && tests.passed && !tests.skipped);
  const workflow = read('.github/workflows/verify.yml');
  says('with Python 3.11, 3.12 and 3.13.', workflow.includes("python: ['3.11', '3.12', '3.13']"));
  says('The scripts of this website have a test of their own', workflow.includes('node --test tests/page.test.mjs'));
  says('The pages were read on 30 October 2026.', read('docs/SOURCES.md').includes('Reviewed 30 October 2026'));
  for (const { url } of data.sources) check(`the source ${url} is named`, page.includes(`href="${url}"`));
  return wrong;
}
