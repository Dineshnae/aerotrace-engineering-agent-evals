/* AEROTRACE page, file 4 of 5: the Results page.
   Its text and its tables stand in index.html. This file adds what a visitor can use: the picture of all answers, the record
   of the answers to one case, and the controls case by case. app.js calls Results.show(part) for #results/<part>: models,
   errors, limits, run, record, controls, files, or 0 to 3 for the cases of one control. */
(() => {
  'use strict';
  const { Aero, Draw, Page } = globalThis, { $, all, current } = Page;
  const { esc, fmt, fixed, nb, familyOf, failedGates, slipOf, whoOf } = Aero;

  let data = null, study = null;
  const find = (id) => data.cases.find((c) => c.id === id);
  const passed = (checks) => checks.filter((c) => c.passed).length;
  const answerAt = (t) => `#lab/${t.case_id}/${whoOf(t)}`;   // addresses in the case lab, see app.js
  const controlAt = (control, id) => {
    const i = Aero.flawed(data).indexOf(control);
    return `#lab/${id}/${i < 0 ? 'reference' : `control-${i}`}`;
  };

  /* ---- all answers: a row for each trap, and in it for each model three runs of the first case and three of the second ----
     An answer is a small beam from the side. 1 unit is 1 mm, the deflection is drawn 30 times larger */

  const BOX = { x: -9, y: -22, w: 112, h: 90 }, TIMES = 30;
  const HELD = {
    cantilever_fixed: () => '<path class="mini-hold" d="M0-15V15"/>',
    simply_supported: (L) => `<path class="mini-hold" d="M0 6l-5 11h10zM${L} 6l-5 11h10z"/>`,
    root_rotational_spring: () => '<path class="mini-hold" d="M0-15V15"/><circle class="mini-hold" r="6"/>',
  };
  function mini(item, slip) {
    const m = Aero.refModel(item), drawing = Aero.docsOf(item, 'geometry').find((d) => d.status === 'released').content;
    const L = Aero.si(drawing.length) * 1e3, rest = `<path class="mini-rest" d="M${BOX.x} 0h${BOX.w}"/>`;
    const hold = HELD[drawing.boundary_condition](L);
    if (!item.expected.results.length) return `${rest}${hold}<path class="mini-none" d="M3 0H${L}"/>`;
    const bent = m.loads.map((l) => {
      const y = Aero.deflection(m, l), off = slip?.load === l.id && slip.key === 'tip_deflection_m' ? slip.value / y(m.L) : 1;
      return `<path d="${Draw.line(Draw.steps(21, (i) => [(L * i) / 20, y((m.L * i) / 20) * 1e3 * TIMES * off]))}"/>`;
    });
    return `${rest}${hold}<g class="mini-bent" stroke-width="${Draw.n(m.t * 1e3)}">${bent.join('')}</g>`;
  }
  // every case is drawn once and used six times; an answer with a wrong number has a drawing of its own
  const miniId = (t) => `mini-${t.case_id}${slipOf(t) ? '-wrong' : ''}`;
  function field() {
    const symbol = (id, item, slip) => `<symbol id="${id}" viewBox="${Object.values(BOX).join(' ')}">${mini(item, slip)}</symbol>`;
    const wrong = study.trials.filter((t) => !t.strict_pass);
    const one = (t) => {
      const said = t.strict_pass ? 'accepted' : `not accepted, ${passed(t.checks)} of ${t.checks.length} gates passed`;
      const label = `${t.case_id}, ${t.requested_model}, run ${t.repeat}: ${t.predicted_decision}, ${said}`;
      return `<a href="${esc(answerAt(t))}"${t.strict_pass ? '' : ' class="no"'} tabindex="-1" aria-label="${esc(label)}" `
        + `data-trial="${esc(t.trial_id)}"><svg viewBox="0 0 ${BOX.w} ${BOX.h}" aria-hidden="true"><use href="#${miniId(t)}"/></svg></a>`;
    };
    const three = (model, item) => `<span class="three">${runsOf(item, model).map(one).join('')}</span>`;
    const rows = Aero.pairsOf(data.cases).map((pair) => {
      const say = wrong.filter((t) => pair.some((c) => c.id === t.case_id))
        .map((t) => `<p class="what"><a href="${esc(answerAt(t))}">Run ${t.repeat} of ${t.case_id}</a> ${esc(whatWentWrong(t))}</p>`);
      return `<li><p><b>${esc(familyOf(pair[0]).name)}</b> <span>${pair.map((c) => c.id).join(', ')}</span></p>`
        + `${study.models.map((m) => pair.map((c) => three(m.model, c)).join('')).join('')}${say.join('')}</li>`;
    });
    const symbols = [...data.cases.map((c) => symbol(`mini-${c.id}`, c)),
      ...wrong.filter(slipOf).map((t) => symbol(miniId(t), find(t.case_id), slipOf(t)))];
    const names = study.models.map((m) => `<p><b>${esc(m.model)}</b> <span>${m.strict_passes} of ${m.graded} accepted</span></p>`);
    return `<svg class="defs" width="0" height="0" aria-hidden="true">${symbols.join('')}</svg>`
      + '<div class="names"><p>One mark is one answer, drawn as its bent beam. Choose one to open it.</p>'
      + `${names.join('')}</div><ol>${rows.join('')}</ol>`;
  }
  function whatWentWrong(t) {
    const slip = slipOf(t), item = find(t.case_id);
    if (!slip) return 'was not accepted.';
    const [{ f }] = Aero.refModel(item).loads.find((l) => l.id === slip.load).points;
    const right = item.expected.results.find((r) => r.load_case_id === slip.load)[slip.key];
    return nb(slip.key === 'tip_deflection_m'
      ? `typed ${fmt(-f)} for a load of ${fmt(f)} N, so the tip goes ${fmt(slip.value * 1e3)} mm down instead of up.`
      : `left out the lever arm and got ${fmt(slip.value / 1e6, 5)} MPa instead of ${fmt(right / 1e6, 5)} MPa.`);
  }
  /* The marks are one stop for the Tab key, and the arrow keys go from mark to mark. The record of a mark shows beside it. */
  function useMarks() {
    const box = $('r-field'), marks = all('[data-trial]', box), note = $('r-note');
    const across = 2 * study.settings.repeats * study.models.length;   // marks in one row
    const hide = () => { note.hidden = true; }, markOf = (e) => e.target.closest('[data-trial]');
    const tell = (a, more = '') => {
      const t = study.trials.find((x) => x.trial_id === a.dataset.trial), at = a.getBoundingClientRect();
      const said = t.strict_pass ? 'accepted' : `not accepted, ${passed(t.checks)} of ${t.checks.length} gates`;
      note.innerHTML = `<b>${esc(t.case_id)}, ${esc(t.requested_model)}, run ${t.repeat}</b>${esc(t.predicted_decision)}, ${said}<br>`
        + `${fixed(t.duration_seconds, 0)}&nbsp;s, ${toolCalls(t)} tool calls${more}`;
      note.hidden = false;
      const { offsetWidth: w, offsetHeight: h } = note;
      note.style.left = `${Math.max(12, Math.min(innerWidth - w - 12, at.left + (at.width - w) / 2))}px`;
      note.style.top = `${at.top > h + 72 ? at.top - h - 8 : at.bottom + 8}px`;   // above the mark, unless the navigation is there
    };
    marks[0].tabIndex = 0;
    box.addEventListener('pointerover', (e) => { if (markOf(e) && e.pointerType !== 'touch') tell(markOf(e)); else hide(); });
    box.addEventListener('focusin', (e) => { if (markOf(e)?.matches(':focus-visible')) tell(markOf(e), '<br>The arrow keys lead to the others.'); });
    for (const event of ['pointerleave', 'focusout']) box.addEventListener(event, hide);
    addEventListener('scroll', hide, { passive: true });
    box.addEventListener('keydown', (e) => {
      const from = marks.indexOf(markOf(e)), last = marks.length - 1;
      const to = { ArrowRight: from + 1, ArrowLeft: from - 1, ArrowDown: from + across, ArrowUp: from - across, Home: 0, End: last }[e.key];
      if (e.key === 'Escape') hide();
      if (to === undefined || from < 0 || e.altKey || e.ctrlKey || e.metaKey) return;
      e.preventDefault();
      const next = marks[Math.max(0, Math.min(last, to))];
      marks[from].tabIndex = -1;
      next.tabIndex = 0;
      next.focus();
    });
  }

  /* ---- the record of the answers to one case ---- */

  const runsOf = (item, model) => Aero.trialsOf(study, item).filter((t) => t.requested_model === model).sort((a, b) => a.repeat - b.repeat);
  const toolCalls = (t) => t.turns - 1;   // every turn but the last calls one tool, and the last one is the answer
  function record() {
    const item = find($('r-case').value);
    const row = (runs, name, cell) => `<tr><th scope="row">${name}</th>${runs.map((t) => `<td>${cell(t)}</td>`).join('')}</tr>`;
    $('r-right').innerHTML = `The right decision is <b>${esc(item.expected.decision)}</b>.`;
    $('r-runs').innerHTML = study.models.map(({ model }) => {
      const runs = runsOf(item, model), heads = runs.map((t) => `<th scope="col"><a href="${esc(answerAt(t))}">Run ${t.repeat}</a></th>`);
      return `<table class="runs"><caption>${esc(model)}</caption><thead><tr><td></td>${heads.join('')}</tr></thead><tbody>${[
        row(runs, 'Grader', (t) => Draw.verdict(t.strict_pass)),
        row(runs, 'Gates passed', (t) => `${passed(t.checks)} of ${t.checks.length}`),
        row(runs, 'Failed gates', (t) => failedGates(t.checks).join(', ') || 'none'),
        row(runs, 'Decision', (t) => `<b>${esc(t.predicted_decision)}</b>`),
        row(runs, 'Time', (t) => `${fixed(t.duration_seconds, 1)}&nbsp;s`),
        row(runs, 'Tool calls', toolCalls),
        row(runs, 'Tokens read', (t) => fmt(t.usage.input_tokens, 6)),
        row(runs, 'Tokens written', (t) => fmt(t.usage.output_tokens, 6)),
        row(runs, 'Estimated cost', (t) => `$${t.known_cost_usd.toPrecision(2)}`),
      ].join('')}</tbody></table>`;
    }).join('');
  }

  /* ---- the answers of one control, in two tables side by side ---- */

  function caseByCase(i) {
    const control = data.baselines[i], half = Math.ceil(control.results.length / 2);
    const rows = control.results.map((r) => {
      const item = find(r.case_id);
      return `<tr><th scope="row"><a href="${controlAt(control, item.id)}">${item.id}</a><small>${esc(familyOf(item).name)}</small></th>`
        + `<td><b>${esc(r.submission.decision)}</b></td><td><b>${esc(item.expected.decision)}</b></td>`
        + `<td>${Draw.verdict(r.strict_pass, `wrong: ${failedGates(r.checks).join(', ')}`)}</td></tr>`;
    });
    const head = ['Case', 'Control says', 'Right decision', 'Grader'].map((name) => `<th scope="col">${name}</th>`).join('');
    $('r-cases-h').textContent = `${control.name}, case by case`;
    $('r-cases-table').innerHTML = [rows.slice(0, half), rows.slice(half)]
      .map((part) => `<table class="cases stack"><thead><tr>${head}</tr></thead><tbody>${part.join('')}</tbody></table>`).join('');
    all('.cases').forEach(Page.nameRoles);
    for (const a of all('[data-control]')) current(a, a.dataset.control === String(i), 'true');
  }

  /* ---- the page: filled once, when it opens for the first time ---- */

  let filled = null, goal = '';
  function show(part) {
    goal = part;
    // the controls stand in the file of the cases, so they stay when something is wrong with the study file
    filled ??= Aero.ready.catch((e) => Aero.cases.then((file) => ({ data: file, study: null, problem: e.message }))).then(fill, nothing);
    return filled.then(() => { if (data && goal === part) go(part); });
  }
  function fill(files) {
    ({ data, study } = files);
    caseByCase(1);
    $('r-cases').open = innerWidth > 860;   // a long list, so on a phone it waits until somebody wants it
    if (!study) {   // nothing of the study is shown without the check
      all('#view-results h1')[0].textContent = 'Results';
      for (const part of all('#view-results .study')) part.hidden = true;
      $('r-field').innerHTML = `<p>The study file could not be checked, so its answers are not shown here. ${esc(files.problem)}</p>`;
      return;
    }
    $('r-field').innerHTML = field();
    useMarks();
    $('r-case').innerHTML = data.cases.map((c) => `<option value="${c.id}">${c.id}, ${esc(familyOf(c).name)}</option>`).join('');
    $('r-case').value = study.trials.find((t) => !t.strict_pass)?.case_id ?? data.cases[0].id;
    $('r-case').addEventListener('change', record);
    record();
  }
  function nothing(e) {   // neither file is there. The text stays
    $('r-field').innerHTML = `<p>The picture and the tables of single answers are missing. ${esc(e.message)}</p>`;
    $('results/record').hidden = $('r-cases').hidden = true;
  }
  function go(part) {
    const list = $('r-cases'), control = /^\d$/.test(part) ? data.baselines[part] : undefined;
    if (control) {
      caseByCase(Number(part));
      list.open = true;
      const { top } = list.getBoundingClientRect();
      if (top > 60 && top < innerHeight - 220) return;   // the list is in view already
    }
    const to = control ? list : $(`results/${part}`);
    if (to && !to.hidden) Page.goTo(to);
  }

  globalThis.Results = { show };
})();
