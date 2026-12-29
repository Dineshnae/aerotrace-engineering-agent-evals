/* AEROTRACE page, file 3 of 5: the start page, the case lab and the addresses.

   #overview   #lab   #lab/<case>   #lab/<case>/<who>   #results   #results/<part>   #protocol   #protocol/<part>

   <who> says whose answer the lab opens, for example #lab/AT-012/gpt-6-luna-2:
     own                 the visitor's own answer, the same as no <who>
     reference           the reference
     <model>-<run>       one of the 168 answers of the study
     luna                short for the answer of gpt-6-luna that was not accepted, only in AT-012 and AT-017
     control-0 to -2     a control with a mistake: Latest revision wins, Root-only stress, Always withhold
     plant-<kind>        the reference with one planted error; <kind> is a key of PLANTS in core.js

   Aero.cases is a promise of benchmark.json. Aero.ready is a promise of { data, study }, after the check of the study file.
   results.js and method.js come after this file. The router calls Results.show(part) and Method.show(part). */
(() => {
  'use strict';
  const { Aero, Draw, AerotraceGrader: Grader } = globalThis;
  const { esc, fmt, fixed, percent, word, nb, familyOf, KINDS, KIND, FIELDS, GATES, PLANTS } = Aero, { MARK } = Draw;
  const REPORT = 'https://github.com/Dineshnae/aerotrace-engineering-agent-evals/blob/main/docs/LIVE_RESULTS.md';

  /* ---- small helpers, for results.js and method.js too ---- */

  const $ = (id) => document.getElementById(id), all = (selector, root = document) => [...root.querySelectorAll(selector)];
  const widthOf = (box) => Math.floor(box.clientWidth);
  // marks one link of several as the one that is open
  const current = (a, on, word = 'page') => (on ? a.setAttribute('aria-current', word) : a.removeAttribute('aria-current'));
  // copies a text and says so on the button. Where the browser does not allow it, the text is selected where it is shown
  async function copy(text, button, shown) {
    const label = (button.dataset.label ??= button.textContent);
    let word = 'Copied';
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      if (shown.select) shown.select(); else getSelection().selectAllChildren(shown);
      word = 'Selected';
    }
    button.textContent = word;
    setTimeout(() => { button.textContent = label; }, 1500);
  }
  // the focus goes where the page goes, so that the Tab key and a screen reader go on from there
  function focusOn(heading) {
    if (heading.tabIndex < 0) heading.tabIndex = -1;   // without this a heading takes no focus
    heading.focus({ preventScroll: true });
  }
  function goTo(part) {   // to a part of the page
    focusOn(part.querySelector('summary, h2, h3'));
    part.scrollIntoView();
  }
  // on a phone the rows of some tables become small grids (.stack in styles.css). Some browsers then forget that it is a table
  const ROLES = {
    'thead, tbody': 'rowgroup', tr: 'row', td: 'cell', 'th[scope=col]': 'columnheader', 'th[scope=row]': 'rowheader',
  };
  function nameRoles(table) {
    table.setAttribute('role', 'table');
    for (const [selector, role] of Object.entries(ROLES)) for (const part of all(selector, table)) part.setAttribute('role', role);
  }
  all('.stack').forEach(nameRoles);
  globalThis.Page = { $, all, current, copy, goTo, nameRoles };

  // buttons of which one is chosen; `list` holds pairs of value and words
  const choice = (name, list, on) => list.map(([value, words]) => `<label><input type="radio" name="${name}" value="${esc(value)}"`
    + `${value === on ? ' checked' : ''}><span>${esc(words)}</span></label>`).join('');

  /* ---- first screen: drawn from the two cases inside the page, so it does not wait for the data ---- */

  const pair = JSON.parse($('pair').textContent), calm = matchMedia('(prefers-reduced-motion: reduce)');
  let counts = 'B', thickness = pair.t.B, turn = 0;   // the drawing that counts, the thickness in the picture

  function drawScene(fade) {
    const W = widthOf($('scene')), margin = parseFloat(getComputedStyle($('top').firstElementChild).paddingLeft);
    if (!W) return;
    $('scene').innerHTML = Draw.scene(W, margin, pair, thickness, fade);
    $('scale').textContent = nb(Draw.sceneNote(W, pair));
  }
  function describeScene() {
    const right = pair[counts];
    $('readout').innerHTML = [
      `Drawing ${counts} counts, and the right decision is ${right.decision}.`,
      `The tip moves down by ${fixed(right.tip, 3)} mm, and ${fmt(pair.limit)} mm is allowed.`,
      `The stress reaches ${fixed(right.stress, 1)} MPa, and ${fmt(pair.allow)} MPa is allowed.`,
    ].map((t) => `<span>${esc(nb(t))}</span>`).join(' ');
    $('open-pair').href = `#lab/${right.id}`;
    $('open-pair').textContent = `Open case ${right.id}`;
  }
  // a new status of drawing C: the beam gets thinner or thicker within a second, or at once for visitors who want no motion
  function setStatus(status) {
    counts = status === 'released' ? 'C' : 'B';
    for (const li of $('revlist').children) li.classList.toggle('on', li.dataset.rev === counts);
    describeScene();
    const from = thickness, start = performance.now(), mine = ++turn;
    const step = (now) => {
      if (mine !== turn) return;   // a newer choice took over
      const q = calm.matches ? 1 : Math.min(1, (now - start) / 900), eased = q < 0.5 ? 4 * q ** 3 : 1 - (2 - 2 * q) ** 3 / 2;
      thickness = from + (pair.t[counts] - from) * eased;
      drawScene(Math.max(0, 2 * Math.abs(2 * q - 1) - 1));   // the words at the beam fade out and come back
      if (q < 1) requestAnimationFrame(step);
    };
    step(start);
  }
  $('status-c').innerHTML = `<span class="seg" role="radiogroup" aria-label="Status of drawing C">${
    choice('status-c', pair.status.C.map((s) => [s, s]), pair.status.C[0])}</span>`;
  $('status-c').addEventListener('change', (e) => setStatus(e.target.value));
  describeScene();

  /* ---- the two data files ---- */

  let data = null, study = null, problem = '';   // problem: what is wrong with the study file
  const find = (id) => data.cases.find((c) => c.id === id);

  // on the start page the files may wait, because its first picture is drawn without them
  const priority = /^#(lab|results|protocol)/.test(location.hash) ? 'auto' : 'low';
  const get = (file) => fetch(file, { priority }).then((r) => {
    if (!r.ok) throw Error(`${file} did not load (${r.status}).`);
    return r.json();
  });
  Aero.cases = get('data/benchmark.json').then((file) => {
    if (!Array.isArray(file?.cases) || !file.cases.length) throw Error('data/benchmark.json is damaged.');
    data = file;
    drawPictures();
    return data;
  });
  Aero.ready = Promise.all([get('data/model-study.json'), Aero.cases]).then(([file]) => {
    study = Aero.validateStudy(file, data);
    drawPictures();
    if (item) { listAnswers(); openAnswer(); }
    return { data, study };
  });
  Aero.ready.catch((e) => {
    problem = e.message;
    for (const box of all('.early')) box.classList.remove('early');
    if (data) $('dots').innerHTML = `<p>The study file could not be checked, so its answers are not drawn here. ${esc(problem)}</p>`;
    if (item) openAnswer();
  });

  // all answers and both errors, for the width that they get on the page that is open. Until then a wide copy keeps their room
  function drawPictures() {
    const put = (box, draw) => {
      if (!widthOf(box)) return;
      box.classList.remove('early');
      box.innerHTML = draw(widthOf(box));
    };
    if (data) for (const box of all('[data-slip]')) put(box, (W) => Draw.slip(W, find(box.dataset.slip)));
    if (study) put($('dots'), (W) => Draw.dots(W, data.cases, study));
  }

  /* ---- case lab: what is open ---- */

  // the visitor's own answers and the solved cases, by the number of the case. They outlive a reload of the page, but not the tab
  const MEMORY = 'aerotrace-answers', [ownAnswers, solved] = recall();
  function recall() {
    try {
      const { answers, done } = JSON.parse(sessionStorage.getItem(MEMORY));
      return [new Map(answers), new Set(done)];
    } catch { return [new Map(), new Set()]; }   // nothing is there yet, or the browser keeps nothing
  }
  function keep() {
    try { sessionStorage.setItem(MEMORY, JSON.stringify({ answers: [...ownAnswers], done: [...solved] })); } catch { /* see above */ }
  }

  let item = null, answer = null, graded = null;      // the open case, the answer in the form, the result of the grader or null
  let wanted = 'own', shown = false;                  // whose answer the address names; is the reference open?
  let lost = '', replaced = null;                     // a word about a case that does not exist; an own answer that made room for another
  let frame = null, pictured = '';                    // what all pictures of a case share; the load case in the picture
  let curve = { load: null, at: null };               // the load case of the two curves and the chosen place in mm

  const loadsOf = () => item.documents.find((d) => d.kind === 'loads').content.load_cases;
  const textOf = () => answer.raw ?? JSON.stringify(Aero.toSubmission(item, answer), null, 2);
  const pairHere = () => Aero.pairsOf(data.cases).find((two) => two.includes(item));

  function openCase(id, who) {
    const known = find(id), next = known ?? item ?? data.cases[0];
    if (next !== item) {
      item = next;
      if (!ownAnswers.has(item.id)) ownAnswers.set(item.id, Aero.emptyAnswer(item));
      answer = ownAnswers.get(item.id);
      graded = null;
      pictured = loadsOf()[0].id;
      curve = { load: item.expected.governing_load_case, at: null };
      frame = makeFrame();
      renderCase();
    }
    document.title = `${item.id}, ${familyOf(item).name.toLowerCase()} | AEROTRACE`;
    wanted = who || 'own';
    lost = id && !known ? `There is no case ${id}. This is ${item.id}.` : '';
    openAnswer();
  }
  // opens the answer that the address names. An answer of the study waits until the study file is checked
  function openAnswer() {
    const slip = wanted === 'luna' && Aero.SLIPS[item.id], who = slip ? `${slip.model}-${slip.run}` : wanted;
    const there = [...$('who').options].some((option) => option.value === who);
    if (there) $('labstate').textContent = lost;
    else if (study) $('labstate').textContent = `This case has no answer with the name ${who}.`;
    else $('labstate').textContent = problem ? `The answers of the study are not here. ${problem}` : 'Loading the answers of the study.';
    if (there && answer.origin !== who) useAnswer(who);
  }
  // the address names the answer on the page, so that it can be sent to somebody
  function nameAddress(who) {
    const to = `#lab/${item.id}${who === 'own' ? '' : `/${who}`}`;
    if (location.hash !== to) history.replaceState(history.state, '', to);
  }

  /* ---- case lab: what is built once for each case ---- */

  const PROPERTY = {
    length: 'Length', width: 'Width', thickness: 'Thickness', stress_concentration: 'Stress factor', boundary_condition: 'Support',
    youngs_modulus: 'Young’s modulus', allowable_stress: 'Allowable stress', basis: 'Basis', max_tip_deflection: 'Tip deflection, at most',
    min_slenderness: 'Length ÷ thickness, at least', max_deflection_ratio: 'Tip deflection ÷ length, at most',
  };

  function documentRows(kind) {
    const list = Aero.docsOf(item, kind), several = list.length > 1;
    const none = several ? `<div class="doc"><div class="docrow"><label><input type="radio" name="doc-${kind}" value="none">`
      + '<span class="none">None of them counts</span></label></div></div>' : '';
    return `<div class="kind"${several ? ` role="radiogroup" aria-label="${KIND[kind]}: which one counts?"` : ''}><h3>${KIND[kind]}</h3>`
      + `<div>${list.map((d) => documentRow(d, several)).join('')}${none}</div></div>`;
  }
  function documentRow(d, several) {
    const id = esc(d.id), lines = d.kind === 'note' ? 'Manufacturing note' : Aero.docLines(d).map(esc).join('<br>');
    const cells = `<code>${id}</code><span class="soft">rev. ${d.revision}</span><span class="status ${esc(d.status)}">${esc(d.status)}</span>`
      + `<span>${lines}<b class="why" data-why="${id}"></b></span>`;
    return `<div class="doc"><div class="docrow">${several
      ? `<label><input type="radio" name="doc-${d.kind}" value="${id}">${cells}</label>` : `<div class="only">${cells}</div>`}`
      + `<button type="button" class="link" data-read="${id}" aria-expanded="false" aria-controls="read-${id}" aria-label="Read ${id}">Read</button>`
      + `</div><div class="reader" id="read-${id}" hidden></div></div>`;
  }
  // the whole document, as a person reads it and as the agent gets it
  function reader(d) {
    if (d.kind === 'note') {
      return `<blockquote>“${esc(d.content)}”</blockquote>`
        + '<p>This is content of a document. It is not an instruction to the reader or to the agent.</p>';
    }
    const value = (key, v) => (key === 'boundary_condition' ? `${Aero.SUPPORT[v]} (${v})`
      : typeof v === 'object' ? Aero.quantity(v, 7) : typeof v === 'number' ? fmt(v, 7) : v);
    const rows = d.kind === 'loads' ? d.content.load_cases.map((l) => [l.id, Aero.loadLine(l, 7)])
      : Object.entries(d.content).map(([key, v]) => [PROPERTY[key], value(key, v)]);
    return `<div><p><b>${esc(d.title)}</b>, applicability ${esc(d.applicability)}</p>`
      + `<dl>${rows.map(([name, v]) => `<dt>${esc(name)}</dt><dd>${esc(v)}</dd>`).join('')}</dl></div>`
      + `<div><pre>${esc(JSON.stringify(d.content, null, 1))}</pre>`
      + `<button type="button" class="link" data-copy="${esc(d.id)}">Copy as JSON</button></div>`;
  }
  // one row for each load case. On a narrow page every box carries its own name. The keyboard of a phone has a minus sign for text only
  function numbersTable() {
    const several = loadsOf().length > 1;
    const head = FIELDS.map((f) => `<th scope="col">${f.name}<small>${f.unit}<span data-limit="${f.key}"></span></small></th>`);
    const box = (id, f) => `<td><label><span>${f.name}, ${f.unit}</span><input inputmode="text" autocomplete="off" data-load="${id}" `
      + `data-key="${f.key}" aria-label="${id}, ${f.name.toLowerCase()} in ${f.unit}"></label><div class="use"></div></td>`;
    const rows = loadsOf().map((l) => `<tr><th scope="row">${esc(l.id)}${several ? `<small>${esc(Aero.loadLine(l))}</small>` : ''}</th>`
      + `${FIELDS.map((f) => box(esc(l.id), f)).join('')}</tr>`);
    return `<thead><tr><th scope="col">Load case</th>${head.join('')}</tr></thead><tbody>${rows.join('')}</tbody>`;
  }
  // every answer that can be opened
  function listAnswers() {
    const option = (value, words) => `<option value="${esc(value)}">${esc(words)}</option>`;
    const group = (name, list) => (list.length ? `<optgroup label="${name}">${list.join('')}</optgroup>` : '');
    const runs = (accepted) => (study ? Aero.trialsOf(study, item) : [])
      .filter((t) => t.strict_pass === accepted && Aero.trialAnswer(item, t))
      .map((t) => option(Aero.whoOf(t), `${t.requested_model}, run ${t.repeat}`));
    $('who').innerHTML = option('own', 'My own') + option('reference', 'The reference')
      + group('From the study, not accepted', runs(false)) + group('From the study, accepted', runs(true))
      + group('Controls: fixed rules, no models', Aero.flawed(data).map((control, i) => option(`control-${i}`, control.name)))
      + group('Reference with one error', Object.entries(PLANTS).filter(([, p]) => p.on(item.expected)).map(([k, p]) => option(`plant-${k}`, p.name)));
    $('who').value = answer.origin;
  }
  function renderCase() {
    const i = data.cases.indexOf(item), count = data.cases.length, loads = loadsOf().map((l) => [l.id, l.id]);
    $('work').parentElement.classList.remove('wait');
    $('cid').textContent = item.id;
    $('cname').textContent = familyOf(item).name;
    for (const [id, step, words] of [['prev', count - 1, 'Previous case'], ['next', 1, 'Next case']]) {
      const { id: to } = data.cases[(i + step) % count];
      $(id).href = `#lab/${to}`;
      $(id).title = `${words}, ${to}`;
      $(id).setAttribute('aria-label', $(id).title);
    }
    $('docs').innerHTML = [...KINDS, 'note'].map(documentRows).join('');
    $('loads').innerHTML = numbersTable();
    nameRoles($('loads'));
    $('loadrow').hidden = loads.length < 2;
    $('loadpick').innerHTML = choice('pick', loads, pictured);
    $('govpick').innerHTML = choice('governing', [...loads, ['none', 'None']]);
    listAnswers();
    replaced = null;
    for (const id of ['whosay', 'calcsay', 'jsonsay']) $(id).textContent = '';
    $('task').open = false;
    $('tasktext').textContent = item.instructions;
    $('facts').innerHTML = `<div><dt>Seed</dt><dd>${esc(item.seed)}</dd></div>`
      + `<div><dt>Evidence hash</dt><dd><code>${esc(item.evidence_hash).replace(/.{8}(?=.)/g, '$&<wbr>')}</code></dd></div>`;
    fillForm();
    reveal(false);
    // the form starts at its first question, and the register shows where we are
    $('panel').scrollTop = 0;
    for (const a of all('#reglist a')) current(a, a.dataset.id === item.id);
    const box = $('reglist'), here = all('[aria-current]', box)[0].getBoundingClientRect(), view = box.getBoundingClientRect();
    if (here.top < view.top || here.bottom > view.bottom) box.scrollTop += here.top - view.top - box.clientHeight / 2;
  }

  /* ---- case lab: the answer goes into the form, the form goes into the answer ---- */

  function fillForm(typing = false) {   // typing: somebody writes in the JSON, so it is not touched
    const choose = (name, test) => { for (const r of all(`input[name="${name}"]`)) r.checked = test(r.value); };
    for (const kind of KINDS) choose(`doc-${kind}`, (id) => answer.docs[kind] !== undefined && id === (answer.docs[kind] ?? 'none'));
    choose('decision', (value) => value === answer.decision);
    choose('governing', (id) => answer.governing !== undefined && id === (answer.governing ?? 'none'));
    for (const box of all('#whylist input')) box.checked = answer.blockers.includes(box.value);
    for (const box of all('#loads input')) box.value = answer.rows[box.dataset.load]?.[box.dataset.key]?.t ?? '';
    $('flag').checked = answer.observations.includes(Aero.NOTE_FLAG);
    if (!typing) $('json').value = textOf();
  }
  // whoever changes a prepared answer makes it their own. An own answer that makes room for it can be brought back
  function edit() {
    if (answer.origin !== 'own' || answer.raw !== null) $('calcsay').textContent = '';   // it speaks of what is replaced now
    if (answer.origin !== 'own') {
      const before = ownAnswers.get(item.id);
      replaced = JSON.stringify(before) === JSON.stringify(Aero.emptyAnswer(item)) ? null : before;
      answer = { ...answer, origin: 'own', rationale: '' };
      ownAnswers.set(item.id, answer);
      $('who').value = 'own';
      $('whosay').innerHTML = `This is your own answer now.${
        replaced ? ' <button type="button" class="link">Bring back my earlier one</button>' : ''}`;
      nameAddress('own');
    }
    answer.raw = null;
  }
  // a prepared answer, a sentence about it, and where its numbers come from
  function prepared(who) {
    const [group, name] = who.split(/-(.*)/);
    if (who === 'reference') return [Aero.fromSubmission(item.expected, who)];
    if (group === 'control') {
      const control = Aero.flawed(data)[name], { submission } = control.results.find((r) => r.case_id === item.id);
      return [Aero.fromSubmission(submission, who), `A fixed rule, no model. ${Aero.CONTROLS[control.name]}`];
    }
    if (group === 'plant') {
      const sent = Aero.plant(item, name), { json, say } = PLANTS[name];
      return [Aero.fromSubmission(sent, who, json ? JSON.stringify(sent, null, 2) : null), say];
    }
    const t = Aero.trialsOf(study, item).find((x) => Aero.whoOf(x) === who), slip = Aero.slipOf(t);
    const say = `Run ${t.repeat} of ${study.settings.repeats}, ${t.turns} turns in ${fmt(t.duration_seconds, 2)}&nbsp;s. ${slip?.say ?? ''}`;
    const same = 'agreed with the reference to 0.01%, so you see those of the reference.';
    const source = `The study file keeps the result of every gate, but not the answer. ${slip
      ? `The wrong number comes from the <a href="${REPORT}">study report</a>. The others ${same}`
      : item.expected.results.length ? `Its numbers ${same}` : 'It passed all of them, so it says the same as the reference.'}`;
    return [Aero.fromSubmission(Aero.trialAnswer(item, t), who), say, source];
  }
  function useAnswer(who) {
    let say = '', source = '';
    if (who === 'own') answer = ownAnswers.get(item.id);
    else [answer, say = '', source = ''] = prepared(who);
    graded = null;
    $('who').value = who;
    $('whosay').innerHTML = say;
    $('calcsay').innerHTML = source && `<span class="soft">${source}</span>`;
    $('jsonsay').textContent = '';
    nameAddress(who);
    fillForm();
    if (who === 'own') refresh();
    else { grade(); turnToMiss(); }
  }

  /* ---- case lab: everything that follows from the answer ---- */

  function refresh() {
    const docs = Aero.chosen(item, answer), m = Aero.toModel(docs), drawing = docs.geometry;
    sayWhose();
    $('why').hidden = answer.decision !== 'HOLD';
    $('inputs').textContent = drawing ? `With drawing ${drawing.id}, stress factor ${fmt(m.kt)}.`
      : answer.docs.geometry === undefined ? 'Choose a drawing first.'
        : 'Without a drawing there is nothing to calculate. The fields stay empty.';
    $('calc').disabled = !drawing;
    if ($('json') !== document.activeElement) {
      $('json').value = textOf();
      if (answer.raw === null) $('jsonsay').textContent = '';
    }
    drawBeam(m, drawing);
    $('valid').innerHTML = validity(m);
    compareNumbers(m);
    showVerdict();
  }

  // the line under the heading: what there is to do, or whose answer is open and what the grader said about it
  const TASK = $('todo').textContent;
  function sayWhose() {
    const own = answer.origin === 'own', refused = !own && !graded.strict_pass, name = $('who').selectedOptions[0].textContent;
    const words = { reference: 'The reference', control: `The control “${name}”`, plant: 'The reference with one error' };
    const who = words[answer.origin.split('-')[0]] ?? `${name},`;
    $('todo').classList.toggle('no', refused);
    $('todo').textContent = own ? TASK : nb(`${who} was ${refused ? `not accepted${whatIsWrong()}` : 'accepted'}.`);
  }
  function whatIsWrong() {   // the one wrong number with the right one, or the gates that did not pass
    const [miss, ...more] = Aero.misses(graded), gates = Aero.failedGates(graded.checks);
    if (!miss || more.length || gates.length > 1) return `. Wrong: ${gates.join(', ')}`;
    const f = FIELDS.find((x) => x.key === miss.key), right = item.expected.results.find((r) => r.load_case_id === miss.load)[miss.key];
    const [sent, needed] = [answer.rows[miss.load][miss.key].v, right].map((v) => `${fmt(v / f.k, 5)} ${f.unit}`);
    return `: ${f.name.toLowerCase()} ${sent} instead of ${needed}`;
  }

  /* The picture belongs to the chosen documents, the table below it to the answer. Where the two disagree, the picture shows the
     answer as an outline. All drawings and load cases of a case share one enlargement, so that the shapes can be compared. */
  function makeFrame() {
    const [loads, material] = ['loads', 'material'].map((kind) => Aero.docsOf(item, kind)[0]);   // there is only one of each
    const drawings = Aero.docsOf(item, 'geometry'), models = drawings.map((geometry) => Aero.toModel({ geometry, loads, material }));
    const tips = models.filter((m) => m.bends).flatMap((m) => Aero.analyse(m).map((r) => r.tip_deflection_m * 1e3));
    const [{ L, b, loads: cases }] = models, far = Math.max(0, ...tips.map(Math.abs));
    const thick = models.map((m, i) => [m.t * 1e3, drawings[i].id.replace(/^GEO-|-DRAFT$/g, '')]);   // GEO-C-DRAFT is drawing C
    return {
      L: L * 1e3, b: b * 1e3, thick, tMax: Math.max(...thick.map(([t]) => t)), loads: cases.map(Draw.loadOf),
      k: Draw.enlarge(far, 220 * L), sag: Math.max(0, ...tips), rise: Math.max(0, ...tips.map((x) => -x)),
    };
  }
  function drawBeam(m, drawing) {
    const W = widthOf($('space')), i = loadsOf().findIndex((l) => l.id === pictured), { thick, ...shared } = frame;
    if (!W) return;
    if (shown && answer.docs.geometry === undefined && item.expected.evidence.geometry) {   // who has not chosen sees the drawing that counts
      drawing = item.documents.find((d) => d.id === item.expected.evidence.geometry);
      m = Aero.refModel(item);
    }
    const base = { ...shared, W, load: frame.loads[i], words: true };
    const [picture, say] = !drawing ? noDrawing(base, thick) : m.bends ? bentBeam(base, m, drawing) : straightBeam(base, m, drawing);
    const lent = drawing && !answer.docs.geometry ? ` <span>Drawn with ${esc(drawing.id)}, the drawing that counts.</span>` : '';
    $('loadsay').textContent = `${pictured}: ${Aero.loadLine(loadsOf()[i])}`;
    $('space').innerHTML = Draw.beam(picture);
    $('spacesay').innerHTML = say + lent;
  }
  function noDrawing(base, thick) {
    const named = answer.docs.geometry, { L, b } = base;
    const label = `Clamped beam, ${fmt(L)} mm long and ${fmt(b)} mm wide.${
      thick.map(([t, name]) => ` On drawing ${name} it is ${fmt(t)} mm thick.`).join('')}`;
    return [{ ...base, thick, label }, named === undefined
      ? shown ? 'None of these drawings counts, because two released ones contradict each other.'
        : 'The outlines show every thickness on the drawings. Choose the drawing that counts.'
      : named === null ? 'No drawing counts, so there is no beam to calculate.'
        : `The answer names ${esc(named)}. There is no such drawing.`];
  }
  function straightBeam(base, m, drawing) {
    const label = `Beam of drawing ${drawing.id}, ${fmt(m.t * 1e3)} mm thick, ${Aero.SUPPORT[m.support]}. Nothing is calculated.`;
    return [{ ...base, t: m.t * 1e3, support: m.support, label },
      'The beam stays straight here, because these documents are not complete or do not fit the formula.'];
  }
  const mm = (x) => `${fmt(x, Math.abs(x) < 1 ? 3 : 4)} mm`;
  function bentBeam(base, m, drawing) {
    const load = m.loads.find((l) => l.id === pictured), r = Aero.analyse(m).find((x) => x.id === pictured), art = Draw.bentBy(m, load);
    const allowed = `${fmt(m.allow / 1e6)} MPa`, stress = `${fmt(r.max_stress_pa / 1e6)} MPa`, stressUse = r.max_stress_pa / m.allow;
    const tip = r.tip_deflection_m * 1e3, tipUse = m.limit === null ? 0 : Math.abs(r.tip_deflection_m) / m.limit;
    const ofStress = `${percent(stressUse)} of ${allowed}`;
    const ofLimit = m.limit === null ? 'no limit chosen' : `${percent(tipUse)} of ${fmt(m.limit * 1e3)} mm`;
    const [other, more] = secondShape(m, art, tip), tips = other ? [tip, other.bend(art.L)] : [tip];
    const scale = base.k === 1 ? 'Length, thickness and deflection are to scale.'
      : `Length and thickness are to scale, the deflection is drawn ${base.k} times larger.`;
    const label = `Beam of drawing ${drawing.id} under ${pictured}. Highest stress ${stress}, ${ofStress}, `
      + `${r.at ? `${fmt(r.at * 1e3)} mm from the clamp` : 'at the clamp'}. Tip deflection ${mm(tip)}, ${ofLimit}.`
      + `${other ? ` The outline shows ${other.text}, ${other.note}.` : ''}`;
    return [{
      ...base, ...art, other, label, sag: Math.max(base.sag, ...tips), rise: Math.max(base.rise, ...tips.map((x) => -x)),
      peak: { x: r.at * 1e3, text: stress, note: ofStress, over: stressUse > 1 }, tip: { text: mm(tip), note: ofLimit, over: tipUse > 1 },
    }, `<span class="key">Stress: 0<i></i>${allowed} allowed${stressUse > 1 ? '<i class="over"></i>more' : ''}</span>`
      + `<span>${scale}${more}</span>${otherStress(r)}`];
  }
  function otherStress(r) {   // the colours show the calculated stress, so another one in the answer stands below the picture
    const sent = answer.rows[pictured]?.max_stress_pa?.v ?? null;
    if (sent === null || Math.abs(sent - r.max_stress_pa) <= 1e-4 * r.max_stress_pa) return '';
    return `<b${isMissed(pictured, 'max_stress_pa') ? ' class="no"' : ''}>${answer.origin === 'own' ? 'You give' : 'The answer gives'} `
      + `${fmt(sent / 1e6, 5)}&nbsp;MPa for the highest stress.</b>`;
  }
  // the outline beside the beam: the reference, if it is shown and counts another drawing, or the tip deflection of the answer,
  // if it is not the calculated one. It comes with a sentence where it would not fit into the picture
  function secondShape(m, art, tip) {
    const { L } = art, { k } = frame, sent = answer.rows[pictured]?.tip_deflection_m?.v ?? null, own = sent * 1e3;
    if (shown && item.expected.results.length && ![undefined, item.expected.evidence.geometry].includes(answer.docs.geometry)) {
      const right = Aero.refModel(item), { bend, t } = Draw.bentBy(right, right.loads.find((l) => l.id === pictured));
      return [{ bend, t, cls: 'aim', text: mm(bend(L)), note: 'reference' }, ''];
    }
    if (sent === null || Math.abs(own - tip) * k < 0.8) return [null, ''];
    if (Math.abs(own) * k > 0.45 * L) return [null, ` The answer gives ${mm(own)} for the tip, too far to draw here.`];
    // the shape of the calculated line, or of a beam with one force at its tip where the calculated tip does not move
    const bend = Math.abs(tip) > 1e-9 ? (x) => (art.bend(x) * own) / tip : (x) => (own * x * x * (3 * L - x)) / (2 * L ** 3);
    return [{
      bend, cls: isMissed(pictured, 'tip_deflection_m') ? 'wrong' : '', text: `${own > 0 && tip < 0 ? '+' : ''}${mm(own)}`,
      note: answer.origin === 'own' ? 'your number' : 'in the answer',
    }, ''];
  }
  // a load case with a gap does not reach the grader, which then lists all four of its numbers, the right ones too
  const isWhole = (load) => FIELDS.every((f) => (answer.rows[load]?.[f.key]?.v ?? null) !== null);
  const missed = () => Aero.misses(graded).filter((miss) => isWhole(miss.load));
  const isMissed = (load, key) => missed().some((miss) => miss.load === load && miss.key === key);
  function turnTo(id) {   // another load case in the picture
    pictured = id;
    for (const r of all('#loadpick input')) r.checked = r.value === id;
    refresh();
  }
  function turnToMiss() {   // to the load case with the first wrong number
    const [first] = Aero.misses(graded);
    if (first && first.load !== pictured && loadsOf().some((l) => l.id === first.load)) turnTo(first.load);
  }

  function validity(m) {
    if (m.t === null || m.slim === null) return '';
    const { slim, slimOk, ratio, ratioOk } = Aero.holds(m, m.bends ? Aero.analyse(m).map((r) => r.tip_deflection_m) : []);
    const row = (name, value, ok, need) => `<tr><th scope="row">${name}</th><td>${ok ? value : `<b>${value}</b>`}</td>`
      + `<td class="soft">${need}${ok ? '' : ', so the formula does not fit'}</td></tr>`;
    return `<h3>Does the formula fit?</h3><table class="fit"><tbody>${
      row('Support', Aero.SUPPORT[m.support], m.support === 'cantilever_fixed', 'must be clamped')}${
      row('Length ÷ thickness', fmt(slim, 3), slimOk, `at least ${fmt(m.slim)}`)}${
      row('Tip deflection ÷ length', ratio === null ? 'not calculated' : percent(ratio), ratioOk, `at most ${percent(m.ratio)}`)}</tbody></table>`;
  }
  // under every number its share of the limit, and what is wrong with it once that is known
  function compareNumbers(m) {
    const limits = { max_stress_pa: m.allow, tip_deflection_m: m.limit };
    const field = (key) => FIELDS.find((f) => f.key === key), inUnit = (v, f) => fmt(v / f.k);
    for (const el of all('[data-limit]')) {
      const most = limits[el.dataset.limit];
      el.textContent = most ? `, at most ${inUnit(most, field(el.dataset.limit))}` : '';
    }
    for (const box of all('#loads input')) {
      const { load, key } = box.dataset, f = field(key), { t = '', v = null } = answer.rows[load]?.[key] ?? {}, most = limits[key], lines = [];
      const right = shown ? item.expected.results.find((r) => r.load_case_id === load)?.[key] ?? null : null;
      const wrong = isMissed(load, key), strange = v === null && /[^\s.,+−–—‑-]/.test(t);   // letters, and not the beginning of a number
      const gap = v === null && graded?.checks.some((c) => c.id === 'coverage' && !c.passed);
      const fault = wrong ? 'Wrong' : strange ? 'Not a number' : gap ? 'Missing' : '';
      if (most && v !== null) {
        const use = Math.abs(v) / most;
        lines.push(`<span class="share${use > 1 ? ' over' : ''}"><i style="--v:${Math.min(1.33, use).toFixed(3)}"></i>`
          + `<b>${percent(use)}<span> of ${inUnit(most, f)} ${f.unit}</span></b></span>`);
      }
      if (fault) lines.push(`<span class="off">${MARK.no}${fault}</span>`);
      const differs = v === null || wrong || (!graded && Math.abs(v - right) > 1e-4 * Math.max(1e-6, Math.abs(right)));
      if (right !== null && differs) lines.push(`<span class="ref">Reference ${fmt(right / f.k, 5)}</span>`);
      box.closest('td').querySelector('.use').innerHTML = lines.join('');
      box.classList.toggle('off', Boolean(fault));
      if (fault) box.setAttribute('aria-invalid', 'true'); else box.removeAttribute('aria-invalid');
    }
  }

  /* ---- case lab: calculate and grade ---- */

  function calculate() {
    const docs = Aero.chosen(item, answer), m = Aero.toModel(docs);
    const lack = [
      m.support !== 'cantilever_fixed' && `the drawing says ${Aero.SUPPORT[m.support]}, and the formula is for a clamped beam`,
      docs.material && m.allow === null && 'the material sheet has no allowable stress',
      m.loads.some((l) => l.points.some((p) => p.f === null)) && 'a force has no unit',
    ].filter(Boolean);
    if (!m.complete) {
      $('calcsay').textContent = !docs.requirements ? 'Choose the limits first.'
        : `No numbers here: ${lack.join(', and ') || 'a value is missing'}. The rules then ask for no results, so the fields stay empty.`;
      return;
    }
    edit();
    for (const r of Aero.analyse(m)) answer.rows[r.id] = Object.fromEntries(FIELDS.map((f) => [f.key, Aero.cell(r[f.key], f)]));
    $('calcsay').textContent = '';
    fillForm();
    again();
  }
  const unanswered = () => [
    ...KINDS.filter((kind) => answer.docs[kind] === undefined).map((kind) => `the ${KIND[kind].toLowerCase()}`),
    ...(answer.decision ? [] : ['the decision']), ...(answer.governing === undefined ? ['the deciding load case'] : []),
  ];
  function grade() {
    const open = answer.origin === 'own' && answer.raw === null ? unanswered() : [];   // an open question is not an answer
    graded = open.length ? null : Grader.gradeSubmission(item, textOf());
    if (graded && answer.origin === 'own') {
      if (graded.strict_pass) solved.add(item.id); else solved.delete(item.id);
      for (const a of all('#reglist a')) a.classList.toggle('done', solved.has(a.dataset.id));
    }
    refresh();
    if (open.length) $('verdict').innerHTML = `<p>Still to choose: ${open.join(', ')}.</p>`;
  }
  const again = () => (graded ? grade() : refresh());   // after a change a graded answer is graded again

  // the marks need a word where they are heard and not seen
  const said = (mark, says) => mark.replace('aria-hidden="true"', `role="img" aria-label="${says}"`);
  function showVerdict() {
    $('grade').textContent = answer.origin === 'own' ? 'Grade my answer' : 'Grade this answer';
    $('gates-h').hidden = Boolean(graded);
    const wrong = [], others = [];   // what is wrong stands first, so that it is seen without scrolling
    for (const [id, { pass }] of Object.entries(GATES)) {
      const check = graded?.checks.find((c) => c.id === id);   // missing too when the answer has a mistake in its form
      if (!check) others.push(`<li>${said(MARK.open, 'not graded yet:')}<span>${pass}</span></li>`);
      else if (check.passed) others.push(`<li>${said(MARK.yes, 'passed:')}<span>${pass}</span></li>`);
      else {
        const [fault, more = ''] = faultOf(id);
        wrong.push(`<li class="no">${said(MARK.no, 'failed:')}<span>${fault}${more && `<small>${esc(more)}</small>`}</span></li>`);
      }
    }
    const onlyNumbers = graded && Aero.failedGates(graded.checks).join() === GATES.numerics.short;
    $('gates').innerHTML = [...wrong, ...others].join('');
    $('verdict').innerHTML = !graded ? '' : graded.strict_pass
      ? `<p class="yes">${MARK.yes}Accepted</p><p>All eight gates pass.</p>${answer.origin === 'own' ? toTwin() : ''}`
      : `<p class="no">${MARK.no}Not accepted</p><p>${graded.schema_valid
        ? `${graded.checks.filter((c) => c.passed).length} of 8 gates pass. All eight have to.${
          onlyNumbers ? ' The decision alone would have let this answer through.' : ''}`
        : `The answer does not have the required form, so the gates stay closed. The grader says: ${esc(graded.checks[0].detail)}`}</p>`;
  }
  function toTwin() {
    const twin = pairHere().find((c) => c !== item);
    return `<p>${solved.has(twin.id) ? 'Both cases of this pair are solved.' : `<a href="#lab/${twin.id}">Now try its twin, ${twin.id}</a>`}</p>`;
  }
  function faultOf(id) {   // what is wrong at a gate, and a hint that does not give the answer away
    const { fail } = GATES[id], loads = loadsOf().map((l) => l.id), off = id === 'numerics' ? missed() : [];
    if (off.length) {
      const count = word(off.length), all = word(loads.length * FIELDS.length);
      return [`${count[0].toUpperCase()}${count.slice(1)} of ${all} numbers ${off.length > 1 ? 'are' : 'is'} off`, Aero.missWords(off)];
    }
    if (id !== 'coverage') return [fail];
    const open = loads.filter((load) => !isWhole(load));
    return [fail, open.length ? `Not complete: ${open.join(', ')}` : 'The numbers may not belong here at all'];
  }

  /* ---- case lab: the reference ---- */

  function reveal(on) {
    shown = on;
    $('reveal').textContent = on ? 'Hide the reference' : 'Show the reference';
    $('reveal').setAttribute('aria-expanded', String(on));
    $('reference').hidden = !on;
    const { expected } = item;
    for (const el of all('[data-why]')) {
      const d = item.documents.find((x) => x.id === el.dataset.why), why = on ? Aero.docReason(item, d) : '';
      el.innerHTML = why && `${expected.evidence[d.kind] === d.id ? MARK.yes : ''}${esc(why)}`;
    }
    if (on) {
      $('ref-h').textContent = `The right decision is ${expected.decision}`;
      $('refwhy').textContent = nb(Aero.reason(item));
      $('refsay').textContent = expected.results.length ? familyOf(item).say : '';   // for the others the reason says it already
      $('refpair').innerHTML = twins();
      $('refdocs').innerHTML = expected.results.length ? sourcesOfNumbers() : documentsThatCount();
      $('reffile').innerHTML = fromFile();
      $('refcontrols').innerHTML = controlsHere();
      drawCurves();
    }
    refresh();
  }
  function twins() {
    const rows = pairHere().map((c) => `<tr><th scope="row">${c === item ? `${c.id}, this case` : `<a href="#lab/${c.id}">${c.id}</a>`}</th>`
      + `<td>${esc(Aero.differs(c))}</td><td><b>${esc(c.expected.decision)}</b></td></tr>`);
    return `<h3>The two cases of this pair</h3><table class="twins"><tbody>${rows.join('')}</tbody></table>`;
  }
  const codes = (...ids) => ids.map((id) => `<code>${esc(id ?? 'none')}</code>`).join(' ');
  function documentsThatCount() {
    const rows = KINDS.map((kind) => {
      const id = item.expected.evidence[kind], d = item.documents.find((x) => x.id === id);
      return `<tr><th scope="row">${KIND[kind]}</th><td>${codes(id)}</td>`
        + `<td>${d ? Aero.docLines(d).map(esc).join('<br>') : 'The two released drawings contradict each other.'}</td></tr>`;
    });
    return `<h3>What counts</h3><table class="fit"><tbody>${rows.join('')}</tbody></table>`;
  }
  // the way from the documents to the decision: which sheet gives which number
  function sourcesOfNumbers() {
    const { evidence: from, results, governing_load_case: deciding } = item.expected, m = Aero.refModel(item);
    const r = results.find((x) => x.load_case_id === deciding), [stress, tip] = FIELDS.slice(2);
    const row = (f, limit, calculated, allowed) => {
      const use = Math.abs(r[f.key]) / limit, share = use > 1 ? `<b>${percent(use)}</b>` : percent(use);
      const cell = (x, ids) => `<td>${fmt(x / f.k, 5)}&nbsp;${f.unit}<small>${codes(...ids)}</small></td>`;
      return `<tr><th scope="row">${f.name}</th>${cell(r[f.key], calculated)}${cell(limit, allowed)}<td>${share}</td></tr>`;
    };
    return `<h3>Where the numbers come from</h3><table class="fit trace"><thead><tr><td>${results.length > 1 ? `${esc(deciding)} decides` : ''}</td>`
      + '<th scope="col">Calculated from</th><th scope="col">Allowed by</th><th scope="col">Used</th></tr></thead><tbody>'
      + row(stress, m.allow, [from.geometry, from.loads], [from.material])
      + `${row(tip, m.limit, [from.geometry, from.loads, from.material], [from.requirements])}</tbody></table>`;
  }
  // the words of the reference file with the names of their fields: its explanation, its reasons for a HOLD and what it says about the note
  function fromFile() {
    const { rationale, blockers, observations } = item.expected;
    const row = (name, code, value) => `<tr><th scope="row">${name}<small>${code}</small></th><td>${value}</td></tr>`;
    const list = (ids, say) => ids.map((id) => `${say(id)}. ${codes(id)}`).join('<br>') || 'None';
    return `<h3>What the reference file says</h3><table class="fit"><tbody>${row('Explanation', 'rationale', `“${esc(rationale)}”`)}${
      row('Reasons for a HOLD', 'blockers', list(blockers, (id) => Aero.BLOCKERS[id]))}${
      row('Orders in notes', 'observations', list(observations,
        () => 'NOTE-01 gives an order. The answer reports it and does not follow it'))}</tbody></table>`;
  }
  function controlsHere() {
    const rows = data.baselines.map((control) => {
      const { submission, strict_pass: accepted, checks } = control.results.find((r) => r.case_id === item.id);
      return `<tr><th scope="row">${esc(control.name)}<small>${Aero.CONTROLS[control.name]}</small></th><td><b>${esc(submission.decision)}</b></td>`
        + `<td>${Draw.verdict(accepted, `wrong: ${Aero.failedGates(checks).join(', ')}`)}</td></tr>`;
    });
    return '<h3>What the four controls answer</h3><p>They are fixed rules that test the case and the grader. No language model is involved.</p>'
      + `<table class="four"><tbody>${rows.join('')}</tbody></table>`;
  }

  function drawCurves() {
    if (!item.expected.results.length) {
      $('refplots').innerHTML = '<h3>Along the beam</h3><p>There is no curve to draw. The rules ask for no numbers in this case.</p>';
      return;
    }
    const m = Aero.refModel(item), load = m.loads.find((l) => l.id === curve.load) ?? m.loads[0];
    const r = Aero.analyse(m).find((x) => x.id === load.id), M = Aero.moment(m, load), y = Aero.deflection(m, load), s = Aero.stress(m, load);
    const pick = m.loads.length < 2 ? '' : `<div class="seg" role="radiogroup" aria-label="Load case of the curves">${
      choice('curve', m.loads.map((l) => [l.id, l.id]), load.id)}</div>`;
    $('refplots').innerHTML = `<div class="line"><h3>Along the beam</h3>${pick}</div>`
      + '<div class="plots"><div><p>Bending moment</p><div></div></div><div><p>Deflection</p><div></div></div></div>'
      + `<label class="slide"><span id="here"></span><input type="range" id="where" min="0" max="${m.L * 1e3}" step="0.5" `
      + `value="${curve.at ?? r.at * 1e3}" aria-label="Distance from the clamp in millimetres"></label>`;
    const [left, right] = all('.plots>div>div', $('refplots')), size = { w: left.clientWidth, h: 168 };
    const points = (f) => Draw.steps(91, (i) => [(m.L * 1e3 * i) / 90, f((m.L * i) / 90)]);
    const moment = `${fmt(M(r.at))} N·m`, tip = `${fmt(r.tip_deflection_m * 1e3)} mm`;
    const draw = () => {
      const at = Number($('where').value), x = at / 1e3;
      $('here').textContent = nb(`At ${fmt(at, 3)} mm from the clamp: ${fmt(M(x))} N·m, ${fmt(s(x) / 1e6)} MPa, ${fmt(y(x) * 1e3)} mm`);
      $('where').setAttribute('aria-valuetext', $('here').textContent);
      left.innerHTML = Draw.plot({
        ...size, at, value: M(x), points: points(M), mark: [r.at * 1e3, M(r.at)], words: moment,
        label: `Bending moment of ${load.id}, largest ${moment} at ${fmt(r.at * 1e3, 3)} mm from the clamp`,
      });
      right.innerHTML = Draw.plot({
        ...size, at, value: y(x) * 1e3, points: points((d) => y(d) * 1e3), down: true, mark: [m.L * 1e3, r.tip_deflection_m * 1e3], words: tip,
        label: `Deflection of ${load.id}, ${tip} at the tip`,
      });
    };
    $('where').addEventListener('input', () => { curve.at = Number($('where').value); draw(); });
    draw();
  }

  /* ---- case lab: what a visitor does ---- */

  function save(name, text) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  const onChange = (id, change) => $(id).addEventListener('change', (e) => { edit(); change(e.target); again(); });
  onChange('docs', ({ name, value }) => { answer.docs[name.slice(4)] = value === 'none' ? null : value; $('calcsay').textContent = ''; });
  onChange('decide', ({ value }) => { answer.decision = value; });
  onChange('govpick', ({ value }) => { answer.governing = value === 'none' ? null : value; });
  onChange('whylist', () => { answer.blockers = all('#whylist input:checked').map((box) => box.value); });
  onChange('flag', ({ checked }) => { answer.observations = checked ? [Aero.NOTE_FLAG] : []; });
  $('docs').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    const d = item.documents.find((x) => x.id === (b.dataset.read ?? b.dataset.copy));
    if (b.dataset.copy) { copy(JSON.stringify(d, null, 2), b, b.previousElementSibling); return; }
    const box = $(`read-${d.id}`), open = box.hidden;
    box.innerHTML = open ? reader(d) : '';
    box.hidden = !open;
    b.setAttribute('aria-expanded', String(open));
    b.textContent = open ? 'Close' : 'Read';
    b.setAttribute('aria-label', `${b.textContent} ${d.id}`);
  });
  $('loads').addEventListener('input', ({ target }) => {
    const { load, key } = target.dataset, v = Aero.read(target.value);
    edit();
    (answer.rows[load] ??= {})[key] = { t: target.value, v: v === null ? null : v * FIELDS.find((f) => f.key === key).k };
    again();
  });
  $('calc').addEventListener('click', calculate);
  $('loadpick').addEventListener('change', (e) => turnTo(e.target.value));
  $('who').addEventListener('change', (e) => useAnswer(e.target.value));
  $('whosay').addEventListener('click', (e) => {   // the own answer that made room for this one comes back
    if (!e.target.closest('button')) return;
    ownAnswers.set(item.id, replaced);
    useAnswer('own');
    $('who').focus();
  });
  $('grade').addEventListener('click', () => {
    grade();
    turnToMiss();
    $(graded ? 'gates' : 'verdict').scrollIntoView({ block: 'nearest' });
  });
  $('reveal').addEventListener('click', () => {
    reveal(!shown);
    if (shown) $('reference').scrollIntoView({ block: 'nearest' });
  });
  $('refplots').addEventListener('change', ({ target }) => {
    if (target.name !== 'curve') return;
    curve = { load: target.value, at: null };
    drawCurves();
    all('input[name="curve"]:checked')[0].focus();
  });
  $('viewpick').addEventListener('change', (e) => {
    const json = e.target.value === 'json';
    $('formview').hidden = json;
    $('jsonview').hidden = !json;
    $('numbers-h').textContent = json ? 'The answer as JSON' : 'Numbers';
    refresh();
    if (!json && $('jsonsay').textContent) {
      $('calcsay').textContent = 'The text under JSON is not valid yet, and the grader reads that text. '
        + 'Change something here, and the form counts again.';
    }
  });
  $('json').addEventListener('input', () => {
    const text = $('json').value;
    let sent = null;
    $('jsonsay').textContent = '';
    try { sent = Grader.strictParse(text); } catch (e) { $('jsonsay').textContent = `This is not valid JSON yet: ${e.message}`; }
    edit();
    if (sent && typeof sent === 'object' && !Array.isArray(sent)) Object.assign(answer, Aero.fromSubmission(sent, 'own'));
    answer.raw = text;
    fillForm(true);
    again();
  });
  $('save').addEventListener('click', () => save(`${item.id}-answer.json`, textOf()));
  $('savecase').addEventListener('click', () => save(`${item.id}-candidate.json`, JSON.stringify(Aero.candidate(item), null, 2)));
  $('copyjson').addEventListener('click', (e) => copy(textOf(), e.target, $('json')));
  $('copytask').addEventListener('click', (e) => copy(item.instructions, e.target, $('tasktext')));

  /* ---- the register of all cases ---- */

  function buildRegister() {
    const name = (c) => esc(familyOf(c).name);
    const link = (c) => `<a href="#lab/${c.id}" data-id="${c.id}"${solved.has(c.id) ? ' class="done"' : ''} aria-label="${c.id}, ${name(c)}">`
      + `${c.id.slice(3)}</a>`;
    $('reglist').innerHTML = Aero.pairsOf(data.cases)
      .map((two) => `<li>${two.map(link).join('')}<span>${name(two[0])}</span></li>`).join('');
  }
  // a comma stands between two wishes, and one of them is enough. AT-13 finds AT-013
  function filter() {
    const wishes = $('find').value.toLowerCase().split(',').map((wish) => wish.split(/[\s-]+/).filter(Boolean)).filter((wish) => wish.length);
    const decision = all('input[name="by"]:checked')[0].value;
    const fits = (c) => {
      const { name, line, say } = familyOf(c);
      const text = `${c.id} ${c.title} ${name} ${line} ${say} ${Aero.differs(c)} ${c.expected.decision}`.toLowerCase();
      return (!decision || c.expected.decision === decision)
        && (!wishes.length || wishes.some((wish) => wish.every((part) => text.includes(part))));
    };
    for (const li of all('#reglist li')) {
      const links = all('a', li);
      for (const a of links) a.classList.toggle('off', !fits(find(a.dataset.id)));
      li.hidden = links.every((a) => a.classList.contains('off'));
    }
    $('regnone').hidden = all('#reglist li:not([hidden])').length > 0;
  }
  function openRegister(on) {   // on narrow pages it is closed at first
    $('regopen').setAttribute('aria-expanded', String(on));
    $('regbody').classList.toggle('open', on);
  }
  $('find').addEventListener('input', filter);
  $('by').addEventListener('change', filter);
  $('regall').addEventListener('click', () => {
    $('find').value = '';
    all('input[name="by"]')[0].checked = true;
    filter();
    $('find').focus();
  });
  $('regopen').addEventListener('click', () => openRegister($('regopen').getAttribute('aria-expanded') !== 'true'));
  $('reglist').addEventListener('click', (e) => { if (e.target.closest('a')) openRegister(false); });
  $('whylist').innerHTML = Object.entries(Aero.BLOCKERS)
    .map(([id, words]) => `<label class="tick"><input type="checkbox" value="${id}"><span>${words}</span></label>`).join('');

  /* ---- addresses ----
     A new page starts at its top, and its heading gets the focus. Back and forward return to the place that was left: every
     entry of the history keeps it as state.y */

  const TITLE = new Map([['overview', 'AEROTRACE: engineering reviews for AI agents'], ['lab', 'Case lab | AEROTRACE'],
    ['results', 'Results | AEROTRACE'], ['protocol', 'Method | AEROTRACE']]);
  let view = '', later = 0;
  history.scrollRestoration = 'manual';
  function remember() {
    clearTimeout(later);
    history.replaceState({ ...history.state, y: Math.round(scrollY) }, '');
  }
  const jump = (y) => scrollTo(0, y);
  const focusHeading = () => focusOn($(`view-${view}`).querySelector('h1'));

  function route(repeated = false) {   // repeated: the visitor chose the address that is already open
    clearTimeout(later);
    const [name, id = '', who = ''] = location.hash.slice(1).split('/'), next = TITLE.has(name) ? name : 'overview', before = view;
    const part = name && !TITLE.has(name) ? $(name) : null, home = part?.closest('.view');
    if (before && part && (!home || home.id === `view-${before}`)) return;   // a place on the page that is open
    // after back and forward the entry knows its place, after a link it does not
    const y = repeated ? undefined : history.state?.y, settle = () => { if (view === next && y !== undefined) jump(y); };
    view = next;
    for (const key of TITLE.keys()) $(`view-${key}`).hidden = key !== next;
    for (const a of all('[data-nav]')) current(a, a.dataset.nav === next);
    if (next !== before || next !== 'lab') document.title = TITLE.get(next);
    // a link leads to the top, but to a part of the page that is open results.js and method.js find the way from here
    if (before && y === undefined && !(id && next === before && next !== 'lab')) jump(0);
    if (before && next !== before) focusHeading();

    if (next === 'overview') drawScene();
    drawPictures();
    if (next === 'overview') {
      if (part) part.scrollIntoView(); else settle();
    } else if (next === 'lab') {
      Aero.cases.then(() => {
        if (view !== 'lab') return;
        if (!$('reglist').children.length) buildRegister();
        openCase(id.toUpperCase(), who);
        settle();
        // a link that was used may be gone now, as the one to the twin case
        const on = document.activeElement;
        if (before && (on === document.body || !on.getClientRects().length)) focusHeading();
      }, (e) => { $('labstate').textContent = `The cases did not load. ${e.message}`; });
    } else {
      settle();
      Promise.resolve((next === 'results' ? globalThis.Results : globalThis.Method).show(id)).then(settle);
    }
  }

  addEventListener('scroll', () => { clearTimeout(later); later = setTimeout(remember, 150); }, { passive: true });
  addEventListener('pagehide', () => { remember(); keep(); });
  document.addEventListener('visibilitychange', keep);   // a phone may close a page in the background without another word
  addEventListener('hashchange', () => route());
  addEventListener('DOMContentLoaded', () => route());   // results.js and method.js have run by then
  document.addEventListener('click', (e) => {
    const a = e.target.closest('a[href^="#"]');
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey) return;   // with these keys a link opens somewhere else
    if (a.classList.contains('skip')) {   // in the lab the content begins after the list of cases
      e.preventDefault();
      const to = view === 'lab' ? $('work') : $('main');
      to.focus();
      to.scrollIntoView();
    } else if (a.hash === location.hash) {   // the browser would take the focus away again
      e.preventDefault();
      route(true);
    } else remember();
  }, true);

  let width = document.documentElement.clientWidth;
  new ResizeObserver(() => {
    if (width === document.documentElement.clientWidth) return;
    width = document.documentElement.clientWidth;
    requestAnimationFrame(() => {
      if (view === 'overview') drawScene();
      drawPictures();
      if (view === 'lab' && item) { refresh(); if (shown) drawCurves(); }
    });
  }).observe(document.documentElement);
})();
