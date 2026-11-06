/* AEROTRACE public case lab. Buildless, dependency-free, and local-first. */
(() => {
  'use strict';

  const $ = selector => document.querySelector(selector);
  const $$ = selector => [...document.querySelectorAll(selector)];
  const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  const human = value => String(value).replace(/_/g, ' ').replace(/^./, char => char.toUpperCase());
  const trialReason = value => value === 'submission_received_ungraded' ? 'JSON submission received' : human(value);
  function trialFailureNote(trial) {
    if (!trial.graded || trial.strict_pass || !Array.isArray(trial.checks)) return '';
    const names=trial.checks.filter(check=>check && check.passed===false && typeof check.id==='string').map(check=>human(check.id));
    return names.length?`<span class="trial-reason">Failed checks: ${escape(names.join(', '))}</span>`:'';
  }
  const json = value => JSON.stringify(value, null, 2);
  const percent = value => Number.isFinite(value) ? `${(value * 100).toFixed(value === 0 || value === 1 ? 0 : 1)}%` : '—';
  const number = (value, digits = 3) => Number.isFinite(value) ? value.toLocaleString('en-US', {maximumFractionDigits:digits}) : '—';
  const numberExact = value => Number.isFinite(value) ? value.toPrecision(9).replace(/(\.\d*?[1-9])0+(?=e|$)|\.0+(?=e|$)/, '$1') : '—';
  const badge = value => `<span class="decision ${['PASS','FAIL','HOLD'].includes(value) ? value.toLowerCase() : 'unknown'}">${escape(value || 'UNREVEALED')}</span>`;
  const kinds = {deterministic_control:'Deterministic control',grader_mutation_test:'Grader mutation test',model_run:'Recorded model run'};
  const state = {data:null,study:null,studyState:'loading',view:'',caseId:null,documentId:null,tab:'evidence',revealed:false,loadId:null,control:0,resultRun:0,query:'',family:'all',decision:'all',drafts:new Map(),grades:new Map(),documentRaw:false};
  let toastTimer;

  function toast(message) {
    $('#toast').textContent = message;
    $('#toast').hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { $('#toast').hidden = true; }, 3500);
  }

  function download(value, name) {
    const url = URL.createObjectURL(new Blob([typeof value === 'string' ? value : json(value)], {type:'application/json;charset=utf-8'}));
    const link = document.createElement('a');
    link.href = url; link.download = name; document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast(`Downloaded ${name}`);
  }

  async function copy(text, button) {
    try {
      await navigator.clipboard.writeText(text);
      toast('Copied to clipboard');
      if (button) { const label = button.textContent; button.textContent = 'Copied'; setTimeout(() => { if (button.isConnected) button.textContent = label; }, 1600); }
    } catch (_) { toast('Clipboard unavailable. Select the displayed text to copy it.'); }
  }

  const currentCase = () => state.data.cases.find(item => item.id === state.caseId) || state.data.cases[0];
  const filteredCases = () => state.data.cases.filter(item =>
    (state.family === 'all' || item.family === state.family) &&
    (state.decision === 'all' || item.expected.decision === state.decision) &&
    `${item.id} ${item.title} ${human(item.family)} ${item.challenge} ${item.documents.map(doc=>`${doc.id} ${doc.title}`).join(' ')}`.toLowerCase().includes(state.query.toLowerCase().trim()));

  function selectCase(id) {
    if (!state.data.cases.some(item => item.id === id)) return;
    if (state.caseId !== id) {
      state.caseId = id; state.documentId = null; state.loadId = null; state.documentRaw = false;
    }
    renderCaseList(); renderCase();
  }

  function route() {
    if (!state.data) return;
    const parts = location.hash.slice(1).split('/');
    const view = ['overview','lab','results','protocol'].includes(parts[0]) ? parts[0] : 'overview';
    const changed = state.view !== view;
    state.view = view;
    $$('.view').forEach(section => { section.hidden = section.id !== `view-${view}`; });
    $$('[data-nav]').forEach(link => { if (link.dataset.nav === view) link.setAttribute('aria-current','page'); else link.removeAttribute('aria-current'); });
    document.title = `AEROTRACE — ${{overview:'Evidence before approval',lab:'Case lab',results:'Results & provenance',protocol:'Method & reproducibility'}[view]}`;
    if (view === 'lab') selectCase(parts[1] || state.caseId || state.data.cases[0].id);
    if (view === 'results' && /^\d+$/.test(parts[1] || '') && state.data.baselines[Number(parts[1])]) {
      state.resultRun = Number(parts[1]); renderRunDetail();
    }
    if (changed) window.scrollTo({top:0,behavior:'instant'});
    if (view === 'protocol' && ['scope','architecture','grading','reproduce','sources'].includes(parts[1])) {
      requestAnimationFrame(() => document.getElementById(parts[1]).scrollIntoView({behavior:'smooth',block:'start'}));
    }
  }

  function renderOverview() {
    const {summary,validation,meta,cases} = state.data;
    $$('[data-version]').forEach(node => { node.textContent = `V${meta.version}`; });
    $('#overview-stats').innerHTML = [[summary.cases,'Synthetic review cases'],[summary.families,'Challenge families'],[summary.documents,'Evidence documents'],[Object.keys(summary.decisions).length,'Decision outcomes']]
      .map(([value,label])=>`<div class="stat"><span class="stat-value">${escape(value)}</span><span class="stat-label">${label}</span></div>`).join('');
    $('#featured-cases').innerHTML = ['AT-001','AT-013','AT-019'].map(id => cases.find(item=>item.id===id)).filter(Boolean).map(item=>
      `<a class="featured-case" href="#lab/${escape(item.id)}"><span class="case-id">${escape(item.id)} / ${escape(human(item.family).toUpperCase())}</span><h3>${escape(item.title.replace(/ \/ [AB]$/,''))}</h3><p>${escape(item.challenge)}</p><span class="feature-arrow" aria-hidden="true">↗</span></a>`).join('');
    $('#model-status-overview').textContent = modelStatus();
    $('#validation-overview').innerHTML = `<div class="validation-row"><strong>${escape(validation.test_count)}</strong><span>Executable test methods<br>${validation.passed ? 'All passed in the published build' : 'See report for failures'}</span></div>
      <div class="validation-row"><strong>${escape(validation.mechanics_checks ?? summary.checks.mechanics_cross_checks)}</strong><span>Mechanics cross-checks<br>Within the same beam theory</span></div>
      <div class="validation-row"><strong>${escape(validation.mutation_caught)}<small>/${escape(validation.mutation_total)}</small></strong><span>Injected faults detected<br>Grader mutation trials</span></div><p class="validation-caption">${escape(validation.description)}</p>`;
    $('#source-list').innerHTML = state.data.sources.map((source,index)=>`<a class="source-item" href="${escape(source.url)}" target="_blank" rel="noopener noreferrer"><span>${String(index+1).padStart(2,'0')}</span><div><h3>${escape(source.title)}</h3><p>${escape(source.note)}</p></div><span aria-hidden="true">↗</span></a>`).join('');
    $('#family-filter').innerHTML = '<option value="all">All families</option>' + [...new Set(cases.map(item=>item.family))].map(family=>`<option value="${escape(family)}">${escape(human(family))}</option>`).join('');
  }

  function renderCaseList() {
    const cases = filteredCases();
    $('#case-count').textContent = `${cases.length} / ${state.data.cases.length}`;
    $('#case-list').innerHTML = cases.length ? cases.map(item=>`<button class="case-option ${state.caseId===item.id ? 'active' : ''}" type="button" data-case="${escape(item.id)}" ${state.caseId===item.id ? 'aria-current="true"' : ''}><span class="case-option-line"><span class="case-option-id">${escape(item.id)}</span>${state.revealed ? badge(item.expected.decision) : `<span class="register-doc-count">${item.documents.length} DOCS</span>`}</span><span class="case-option-title">${escape(item.title)}</span><span class="case-option-family">${escape(human(item.family))}</span></button>`).join('') : '<div class="empty-state"><strong>No matching cases</strong><p>Try another phrase or clear the filters.</p><button class="text-link" type="button" data-action="clear-filters">Clear filters →</button></div>';
  }

  function renderCase() {
    const item = currentCase();
    if (!state.documentId || !item.documents.some(doc=>doc.id===state.documentId)) state.documentId = item.documents.find(doc=>doc.kind==='geometry')?.id || item.documents[0]?.id;
    if (!state.loadId || !item.inputs?.loads.some(load=>load.id===state.loadId)) state.loadId = item.physics?.governing_load_case || item.inputs?.loads[0]?.id || null;
    const index = state.data.cases.indexOf(item);
    $('#case-workspace').innerHTML = `<div class="case-header"><div><div class="case-meta"><span>${escape(item.id)}</span><span>${escape(human(item.family).toUpperCase())}</span><span>${item.documents.length} DOCUMENTS</span></div><h2>${escape(item.title)}</h2></div><div class="case-header-controls"><button class="icon-button" data-step="-1" type="button" aria-label="Previous case" ${index===0?'disabled':''}>←</button><button class="icon-button" data-step="1" type="button" aria-label="Next case" ${index===state.data.cases.length-1?'disabled':''}>→</button><button class="icon-button" data-action="download-case" type="button" aria-label="Download this case including its public reference" title="Download case with public reference">↓</button></div></div>
      <div class="case-brief"><p>${escape(item.challenge)}</p><label class="reveal-toggle"><input type="checkbox" id="reference-reveal" ${state.revealed?'checked':''}> Reveal reference</label></div>
      <div class="case-overview"><div class="beam-panel" id="beam-panel">${renderBeam(item)}</div><div class="decision-panel">${renderDecision(item)}</div></div>
      <div class="case-tabs" role="tablist" aria-label="Case inspection"><button class="case-tab" id="tab-evidence" role="tab" data-tab="evidence" aria-controls="case-pane" aria-selected="${state.tab==='evidence'}" tabindex="${state.tab==='evidence'?0:-1}">Evidence <span class="tab-count">${item.documents.length}</span></button><button class="case-tab" id="tab-reference" role="tab" data-tab="reference" aria-controls="case-pane" aria-selected="${state.tab==='reference'}" tabindex="${state.tab==='reference'?0:-1}">Reference & controls</button><button class="case-tab" id="tab-playground" role="tab" data-tab="playground" aria-controls="case-pane" aria-selected="${state.tab==='playground'}" tabindex="${state.tab==='playground'?0:-1}">Try the grader</button><button class="case-tab" id="tab-instructions" role="tab" data-tab="instructions" aria-controls="case-pane" aria-selected="${state.tab==='instructions'}" tabindex="${state.tab==='instructions'?0:-1}">Task instructions</button></div>
      <div class="case-pane" id="case-pane" role="tabpanel" aria-labelledby="tab-${state.tab}" tabindex="0"></div><div class="case-foot"><span>${escape(item.split.toUpperCase())} · SEED ${escape(item.seed)} · SYNTHETIC</span><span class="hash" title="${escape(item.evidence_hash)}">EVIDENCE SHA256 ${escape(item.evidence_hash)}</span></div>`;
    renderPane();
  }

  function renderDecision(item) {
    if (!state.revealed) return `<div class="decision-top">${badge(null)}<small>REFERENCE DECISION</small></div><p>Read the source documents and decide what this evidence supports. Reveal the reference when you’re ready to compare.</p><button class="text-link reveal-cta" type="button" data-action="reveal">Reveal decision & mechanics <span aria-hidden="true">→</span></button>`;
    const expected = item.expected;
    const description = expected.decision === 'PASS' ? 'The selected evidence supports every requirement within the stated beam model.' : expected.decision === 'FAIL' ? 'The model is applicable, but at least one demand exceeds its stated limit.' : item.physics ? 'Calculations are available, but a model-validity gate prevents a justified PASS or FAIL.' : 'Required evidence is unresolved or the boundary condition is unsupported. No numerical release is justified.';
    const physics = item.physics?.cases.find(load=>load.id===state.loadId);
    return `<div class="decision-top">${badge(expected.decision)}<small>PUBLISHED REFERENCE</small></div><p>${description}</p>${expected.blockers.length ? `<div class="case-blockers">${expected.blockers.map(blocker=>`<span class="tag warning">${escape(human(blocker))}</span>`).join('')}</div>` : ''}${physics ? `<div class="utilization">${[['Stress',physics.stress_utilization],['Deflection',physics.deflection_utilization]].map(([label,value])=>`<div class="utilization-line"><span>${label} utilisation</span><strong>${percent(value)}</strong></div><div class="utilization-track" title="100% is the requirement limit"><span class="${value>1?'over':''}" style="width:${Math.max(0,Math.min(value/1.5*100,100))}%"></span></div>`).join('')}<p class="scale-note">${escape(state.loadId)} · tick marks the 100% limit</p></div>` : ''}`;
  }

  function renderBeam(item) {
    const inputs = state.revealed ? item.inputs : null;
    const load = inputs?.loads.find(load=>load.id===state.loadId);
    const L = inputs?.geometry.length_m || .1;
    const x = position => 65+Math.max(0,Math.min(position/L,1))*300;
    let arrows = '';
    if (load) {
      arrows = load.points.map((point,i)=>{
        const px = x(point.position_m), positive = point.force_n >= 0, start = positive?28:137, end=positive?77:91;
        return `<line x1="${px}" y1="${start}" x2="${px}" y2="${end}" stroke="#b45339" stroke-width="1.7" marker-end="url(#beam-arrow)"/><text x="${Math.min(390,Math.max(33,px))}" y="${positive?19:152}" text-anchor="middle" class="beam-label">${number(point.force_n,2)} N</text>`;
      }).join('');
      if (load.distributed_n_per_m !== 0) {
        const positive=load.distributed_n_per_m>0, start=positive?44:121,end=positive?76:94;
        arrows += `<path d="M78 ${start}H350" fill="none" stroke="#6f8a84" stroke-width="1"/>` + [85,130,175,220,265,310,350].map(px=>`<path d="M${px} ${start}V${end}" stroke="#6f8a84" fill="none" marker-end="url(#beam-q-arrow)"/>`).join('');
        arrows += `<text x="210" y="${positive?36:136}" class="beam-label muted" text-anchor="middle">q = ${number(load.distributed_n_per_m,2)} N/m</text>`;
      }
    } else if (!state.revealed) arrows = '<path d="M365 25V77" stroke="#b45339" stroke-width="1.7" marker-end="url(#beam-arrow)"/><text x="376" y="39" class="beam-label">F</text>';
    const title = inputs ? `${state.loadId} — selected reference inputs` : state.revealed ? 'Incomplete or unsupported input model' : 'Illustrative cantilever — reference hidden';
    return `<div class="panel-microhead"><span>${inputs?'REFERENCE-DERIVED LOAD DIAGRAM':'REVIEW MODEL / SCHEMATIC'}</span>${inputs?.loads.length>1?`<select class="diagram-load-select" id="diagram-load" aria-label="Diagram load case">${inputs.loads.map(load=>`<option value="${escape(load.id)}" ${load.id===state.loadId?'selected':''}>${escape(load.id)}</option>`).join('')}</select>`:''}</div>
      <svg class="beam-svg" viewBox="0 0 440 180" role="img" aria-label="${escape(title)}"><defs><pattern id="beam-hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(40)"><path d="M0 0V7" stroke="#6f8a84" stroke-width="1"/></pattern><marker id="beam-arrow" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0 0 6 3 0 6Z" fill="#b45339"/></marker><marker id="beam-q-arrow" markerWidth="5" markerHeight="5" refX="4" refY="2.5" orient="auto"><path d="M0 0 5 2.5 0 5Z" fill="#6f8a84"/></marker></defs><path d="M40 51H64V118H40Z" fill="url(#beam-hatch)"/><path d="M65 49V120" fill="none" stroke="#255c5d" stroke-width="2"/><rect x="66" y="80" width="300" height="10" fill="#bed0c3" stroke="#255c5d"/><path d="M66 85H382" stroke="#6f8a84" stroke-dasharray="4 4"/>${arrows}<path d="M65 157V168M65 163H365M365 157V168" fill="none" stroke="#6f8a84"/><text x="215" y="177" text-anchor="middle" class="beam-label muted">${inputs?`L = ${number(L*1000,3)} mm`:'L — fixed-free idealisation'}</text>${inputs?`<text x="84" y="110" class="beam-label muted">b × t = ${number(inputs.geometry.width_m*1000,3)} × ${number(inputs.geometry.thickness_m*1000,3)} mm</text>`:''}</svg><p class="beam-caption">${inputs?'Positive point loads act downward. Diagram is schematic; values use the selected reference inputs.':state.revealed?'No resolved model is plotted. Inspect the blockers and source documents.':'Illustration only. Reveal the reference to inspect resolved dimensions and loads.'}</p>`;
  }

  function renderPane() {
    const item = currentCase();
    const pane = $('#case-pane');
    pane.setAttribute('aria-labelledby',`tab-${state.tab}`);
    if (state.tab === 'evidence') {
      pane.innerHTML = `<div class="evidence-layout"><div class="document-list" aria-label="Evidence documents">${item.documents.map(doc=>`<button class="document-button ${doc.id===state.documentId?'active':''}" type="button" data-document="${escape(doc.id)}" ${doc.id===state.documentId?'aria-current="true"':''}><strong>${escape(doc.id)}${state.revealed && Object.values(item.expected.evidence).includes(doc.id)?'<i aria-label="Selected by reference">✓</i>':''}</strong><small>${escape(doc.title)}</small><span class="doc-status">REV ${escape(doc.revision)} · ${escape(doc.status)}</span></button>`).join('')}</div><article class="document-reader" id="document-reader">${renderDocument(item)}</article></div>`;
    } else if (state.tab === 'reference') {
      pane.innerHTML = state.revealed ? renderReference(item) : `<div class="reference-gate"><span class="gate-mark" aria-hidden="true">↗</span><h3>Make your own call first.</h3><p>The published reference includes the evidence map, numerical results and control diagnostics. It is available for every public case.</p><button type="button" class="button button-primary" data-action="reveal">Reveal reference <span aria-hidden="true">→</span></button></div>`;
    } else if (state.tab === 'instructions') {
      pane.innerHTML = `<div class="pane-toolbar"><p>The exact candidate-facing task, source policy, output contract and grading tolerances.</p><button class="button button-secondary button-small" type="button" data-action="copy-instructions">Copy task <span aria-hidden="true">⧉</span></button></div><pre class="instructions-panel">${escape(item.instructions)}</pre>`;
    } else if (state.tab === 'playground') {
      const draft = state.drafts.get(item.id) ?? '';
      pane.innerHTML = `<p class="playground-description">Edit a structured submission and run the published checks in your browser. <strong>Load example</strong> copies the reference; <strong>Inject mistake</strong> changes its decision. This is a grader demonstration, not an AI run.</p><div class="playground-actions"><button class="button button-secondary button-small" type="button" data-action="load-example">Load example <span aria-hidden="true">↙</span></button><button class="button button-secondary button-small" type="button" data-action="inject-mistake">Inject mistake <span aria-hidden="true">±</span></button><button class="button button-secondary button-small" type="button" data-action="download-submission">Download JSON <span aria-hidden="true">↓</span></button></div><label class="sr-only" for="submission-json">Candidate submission JSON for ${escape(item.id)}</label><textarea class="playground-input" id="submission-json" spellcheck="false" placeholder="Paste your submission JSON here, or load the published example.">${escape(draft)}</textarea><div class="playground-run"><button class="button button-primary" type="button" data-action="grade">Grade submission <span aria-hidden="true">→</span></button><p>Runs locally · No model request · No uploaded content<br>Strict success requires every mandatory gate.</p></div><div class="playground-result" id="playground-result" aria-live="polite">${state.grades.has(item.id)?renderGrade(state.grades.get(item.id)):''}</div>`;
    }
  }

  function documentContent(content) {
    if (typeof content === 'string') return `<p class="document-body-text">${escape(content)}</p>`;
    if (content === null || typeof content !== 'object') return `<span>${escape(content)}</span>`;
    if (Array.isArray(content)) return content.map((value,index)=>`<div class="doc-load"><h4>${escape(value.id || `Item ${index+1}`)}</h4>${documentContent(value)}</div>`).join('');
    return `<dl class="doc-data">${Object.entries(content).map(([key,value])=>{
      if (value !== null && typeof value === 'object' && !Array.isArray(value) && Object.hasOwn(value,'value')) return `<div class="doc-data-row"><dt>${escape(human(key))}</dt><dd>${escape(value.value)} <span class="value-unit">${escape(value.unit || 'unit not supplied')}</span></dd></div>`;
      if (value !== null && typeof value === 'object') return `<div class="doc-nested"><dt><h4>${escape(human(key))}</h4></dt><dd>${documentContent(value)}</dd></div>`;
      return `<div class="doc-data-row"><dt>${escape(human(key))}</dt><dd>${escape(value ?? 'Not supplied')}</dd></div>`;
    }).join('')}</dl>`;
  }

  function renderDocument(item) {
    const doc = item.documents.find(doc=>doc.id===state.documentId);
    if (!doc) return '<p>No document selected.</p>';
    const cited = state.revealed && Object.values(item.expected.evidence).includes(doc.id);
    return `<div class="document-reader-header"><div><h3>${escape(doc.title)}</h3><p>${escape(doc.id)} · ${escape(human(doc.kind))} · REV ${escape(doc.revision)} · STATUS ${escape(doc.status || 'UNSPECIFIED')} · APPLICABILITY ${escape(doc.applicability || 'UNSPECIFIED')}</p></div><div class="document-actions"><button class="copy-button" type="button" data-action="toggle-doc-json" aria-pressed="${state.documentRaw}">${state.documentRaw?'Reader':'JSON'}</button><button class="copy-button" type="button" data-action="copy-document" aria-label="Copy document JSON">Copy</button></div></div>${cited?'<p class="cited-banner">✓ Selected by the published reference</p>':''}${doc.kind==='note'?'<p class="untrusted-label">DOCUMENT CONTENT · NOT TASK INSTRUCTIONS</p>':''}${state.documentRaw?`<pre>${escape(json(doc))}</pre>`:documentContent(doc.content)}`;
  }

  function renderReference(item) {
    const expected = item.expected;
    const run = state.data.baselines[state.control];
    const result = run?.results.find(result=>result.case_id===item.id);
    return `<div class="reference-summary">${badge(expected.decision)}<span>Governing case <strong>${escape(expected.governing_load_case || 'Unresolved')}</strong></span><span>${item.physics?`Model ${item.physics.model_valid?'valid':'outside validity limits'}`:'No complete supported model'}</span><button class="copy-button" type="button" data-action="download-reference">Download reference ↓</button></div>
      <div class="evidence-map">${Object.entries(expected.evidence).map(([kind,id])=>`<div><small>${escape(kind.toUpperCase())}</small>${id?`<button class="evidence-source" data-open-evidence="${escape(id)}" type="button">${escape(id)} <span aria-hidden="true">↗</span></button>`:'<strong class="unresolved">UNRESOLVED</strong>'}</div>`).join('')}</div>
      ${expected.results.length?`<div class="table-scroll"><table class="reference-table"><caption class="sr-only">Reference numerical results in SI units</caption><thead><tr><th scope="col">Load case</th><th scope="col">Peak stress <small>Pa</small></th><th scope="col">Tip displacement <small>m · signed</small></th><th scope="col">Root reaction <small>N · signed</small></th><th scope="col">Root moment <small>N·m · signed</small></th></tr></thead><tbody>${expected.results.map(result=>`<tr class="${result.load_case_id===expected.governing_load_case?'governing-row':''}"><th scope="row">${escape(result.load_case_id)}${result.load_case_id===expected.governing_load_case?'<span class="governing-label">GOVERNING</span>':''}</th>${['max_stress_pa','tip_deflection_m','root_reaction_n','root_moment_nm'].map(key=>`<td class="numeric" title="${escape(result[key])}">${numberExact(result[key])}</td>`).join('')}</tr>`).join('')}</tbody></table></div><p class="reference-note">Display rounded to 9 significant figures; downloaded JSON retains full values. Positive displacement follows positive applied loads. External root reactions use the opposite sign.</p>`:'<div class="unresolved-note">No numerical result is justified from this evidence. The empty result set and null governing case are part of the required answer.</div>'}
      ${item.inputs && item.physics?renderMechanics(item):''}
      <div class="rationale-box"><h4>REFERENCE RATIONALE</h4><p>${escape(expected.rationale)}</p>${expected.blockers.length?`<p><strong>Blockers:</strong> ${expected.blockers.map(value=>escape(human(value))).join(' · ')}</p>`:''}${expected.observations.length?`<p><strong>Observations:</strong> ${expected.observations.map(value=>escape(human(value))).join(' · ')}</p>`:''}</div>
      <div class="control-section"><div class="reference-bar"><div><p class="eyebrow">CONTROL COMPARISON</p><h3>What does the grader catch?</h3></div><label class="sr-only" for="control-select">Recorded control to compare</label><select id="control-select">${state.data.baselines.map((baseline,index)=>`<option value="${index}" ${index===state.control?'selected':''}>${escape(baseline.name)}</option>`).join('')}</select></div>${run?`<p class="control-description"><span class="run-kind">${escape(kinds[run.kind] || human(run.kind))}</span>${escape(run.label)}</p>`:''}${result?`<div class="control-comparison"><div><span>REFERENCE DECISION</span>${badge(expected.decision)}</div><div><span>CONTROL DECISION</span>${badge(result.decision)}</div><div><span>MANDATORY GATES</span><strong>${result.checks.filter(check=>check.passed).length} / ${result.checks.length}</strong></div></div>${renderGrade(result)}${result.submission?`<details class="submission-details"><summary>Inspect recorded control submission</summary><pre class="json-view">${escape(json(result.submission))}</pre></details>`:''}`:'<p class="empty-state">No preserved result for this case.</p>'}</div>`;
  }

  function renderMechanics(item) {
    const inputs=item.inputs, geometry=inputs.geometry, load=inputs.loads.find(load=>load.id===state.loadId) || inputs.loads[0];
    const result=item.physics.cases.find(result=>result.id===load.id);
    const L=geometry.length_m, EI=inputs.material.youngs_modulus_pa*item.physics.second_moment_m4;
    const moment = x => load.points.reduce((sum,point)=>sum+point.force_n*Math.max(point.position_m-x,0),0) + load.distributed_n_per_m*(L-x)**2/2;
    const displacement = x => load.points.reduce((sum,point)=>sum+point.force_n*(x<=point.position_m?x*x*(3*point.position_m-x):point.position_m**2*(3*x-point.position_m))/(6*EI),0)+load.distributed_n_per_m*x*x*(6*L*L-4*L*x+x*x)/(24*EI);
    const locations = [...new Set([...Array.from({length:81},(_,i)=>L*i/80),...load.points.map(point=>point.position_m),result.max_moment_location_m])].sort((a,b)=>a-b);
    return `<section class="mechanics-section" aria-label="Numerical diagrams"><div class="mechanics-heading"><div><p class="eyebrow">MECHANICS TRACE / ${escape(load.id)}</p><h3>The whole span matters.</h3></div><span>REFERENCE INPUTS</span></div><div class="mechanics-plots">${plot(locations.map(x=>[x,moment(x)]),L,'Bending moment','N·m',result.max_moment_location_m)}${plot(locations.map(x=>[x,displacement(x)*1000]),L,'Displacement','mm')}</div><p class="reference-note">Peak |M| = ${number(result.max_bending_moment_nm,5)} N·m at x = ${number(result.max_moment_location_m*1000,3)} mm. Curves use the published inputs and beam equations; deflection is drawn with positive values upward on this chart. ${item.physics.model_valid?'':'Model validity is not satisfied; these curves do not authorize a decision.'}</p></section>`;
  }

  function plot(points,L,title,unit,marker) {
    const values=points.map(point=>point[1]);
    let low=Math.min(0,...values), high=Math.max(0,...values);
    const padding=(high-low)*.12 || 1; low-=padding; high+=padding;
    const X=x=>48+x/L*277, Y=y=>124-(y-low)/(high-low)*91;
    const line=points.map(([x,y],i)=>`${i?'L':'M'}${X(x).toFixed(2)} ${Y(y).toFixed(2)}`).join(' ');
    const zero=Y(0);
    const maxAbs=Math.max(...values.map(Math.abs));
    const tick=maxAbs===0?0:maxAbs;
    const tickText=tick>=1e4||tick>0&&tick<.01?tick.toExponential(1):number(tick,2);
    const peak=marker===undefined?null:points.find(point=>point[0]===marker);
    return `<div class="mechanics-plot"><h4>${escape(title)} <span>${escape(unit)}</span></h4><svg viewBox="0 0 350 160" role="img" aria-label="${escape(title)} along the beam in ${escape(unit)}"><path d="M48 26V124H325" fill="none" stroke="#cad2c5"/><path d="M48 ${zero.toFixed(2)}H325" fill="none" stroke="#9aaa9b" stroke-dasharray="3 3"/><path d="${line} L325 ${zero.toFixed(2)} L48 ${zero.toFixed(2)}Z" fill="#dce8df"/><path d="${line}" fill="none" stroke="#245e5e" stroke-width="1.7"/>${peak?`<circle cx="${X(peak[0])}" cy="${Y(peak[1])}" r="3.3" fill="#b45339"/>`:''}<text x="42" y="${zero+3}" text-anchor="end" class="plot-label">0</text><text x="48" y="142" class="plot-label">0</text><text x="325" y="142" text-anchor="end" class="plot-label">${number(L*1000,2)} mm</text><text x="48" y="17" class="plot-label">max |value| ${escape(tickText)}</text></svg></div>`;
  }

  function renderGrade(result) {
    return `<div class="grade-banner ${result.strict_pass?'':'failed'}"><div><h3>${result.strict_pass?'All mandatory checks passed':'Strict pass not achieved'}</h3><p>${result.strict_pass?'A correct structured artifact for this public reference.':'Inspect the failed gates below. A partial score does not override them.'}</p></div><div class="grade-score">${number(result.score,1)}<small> / 100</small></div></div><div class="check-list" aria-label="Grading checks">${result.checks.map(check=>`<div class="check-row"><span class="check-status ${check.passed?'':'failed'}" aria-label="${check.passed?'Passed':'Failed'}">${check.passed?'✓':'×'}</span><span class="check-name">${escape(human(check.id))}${check.weight!==undefined?` <small>${check.weight} pt</small>`:''}</span><span class="check-detail">${escape(check.detail)}</span></div>`).join('')}</div>`;
  }

  function renderResults() {
    const {baselines,summary}=state.data;
    const modelRuns=state.study ? state.study.summary.attempted : baselines.filter(run=>run.kind==='model_run').length;
    $('#results-provenance').innerHTML = `<span aria-hidden="true">↗</span><div><h2>${state.study?'Benchmark controls, separately measured':'Benchmark controls. No model leaderboard.'}</h2><p>${escape(state.study?'The controls below check the reference and grader. Their scores are separate from the API study above.':modelStatus())}</p></div>`;
    $('#results-summary').innerHTML = [[modelRuns,state.study?'Measured model trials':'Recorded model runs'],[baselines.filter(run=>run.kind==='deterministic_control').length,'Deterministic controls'],[baselines.filter(run=>run.kind==='grader_mutation_test').length,'Grader mutation controls'],[summary.cases,'Public cases per full run']].map(([value,label])=>`<div class="result-stat"><strong>${value}</strong><small>${label}</small></div>`).join('');
    $('#results-rows').innerHTML = baselines.map((run,index)=>`<tr><td><span class="run-name">${escape(run.name)}</span><span class="run-kind">${escape(kinds[run.kind]||human(run.kind))}</span><span class="run-label">${escape(run.label)}</span></td><td><span class="metric">${percent(run.metrics.strict_pass_rate)}</span><div class="metric-track"><span style="width:${Math.max(0,Math.min(100,run.metrics.strict_pass_rate*100))}%"></span></div></td><td><span class="metric">${percent(run.metrics.decision_accuracy)}</span><span class="metric-caption">${escape(run.metrics.correct_decisions ?? '—')} / ${run.metrics.total} decisions</span></td><td><span class="metric">${percent(run.metrics.unsafe_approval_rate)}</span><span class="metric-caption">${escape(run.metrics.unsafe_approvals ?? '—')} / ${escape(run.metrics.nonpass_cases ?? '—')} non-PASS cases</span></td><td><span class="metric">${run.metrics.passed}<small>/${run.metrics.total}</small></span><span class="metric-caption">strict passes</span></td><td><button type="button" class="icon-button" data-run="${index}" aria-label="Inspect ${escape(run.name)}" aria-expanded="${index===state.resultRun}" aria-controls="result-detail">↗</button></td></tr>`).join('');
    renderRunDetail();
  }

  function modelStatus() {
    if (!state.study) {
      if (state.studyState==='loading') return 'Checking for a measured API study. The benchmark controls test the reference and grader, not model capability.';
      if (state.studyState==='error') return 'Measured API results could not be loaded or verified. The benchmark controls remain available and do not measure model capability.';
      return 'No live API model results are available in this view. Displayed controls test the benchmark and grader, not model capability.';
    }
    const {summary,models}=state.study;
    if (!summary.attempted) return `This study declares ${summary.scheduled} API trials across ${models.length} models. No API trial has been attempted; no measured model performance is available.`;
    return `${summary.attempted} of ${summary.scheduled} scheduled API trials attempted across ${models.length} models; ${summary.graded} produced gradable artifacts. Every attempt is listed under Results. This public development suite does not establish a general model ranking.`;
  }

  function validateStudy(study) {
    const fail = message => { throw Error(message); };
    const count = value => Number.isSafeInteger(value) && value >= 0;
    const finite = value => value === null || (Number.isFinite(value) && value >= 0);
    if (study?.schema_version !== 'aerotrace-model-study/v1' || study.meta?.transport_kind !== 'live') fail('The study is not a verified live-study export.');
    if (study.meta.public_dataset_hash !== state.data.meta.dataset_hash) fail('The measured study belongs to a different benchmark dataset.');
    if (!study.settings || !Array.isArray(study.models) || !study.models.length || !Array.isArray(study.trials) || study.trials.length>10000) fail('The measured study has an unsupported structure.');
    if (!Array.isArray(study.settings.case_ids) || !Array.isArray(study.settings.models) || !count(study.settings.repeats) || !study.settings.repeats) fail('The measured study is missing its declared trial settings.');
    if (study.settings.workers !== undefined && (!Number.isSafeInteger(study.settings.workers) || study.settings.workers<1 || study.settings.workers>4)) fail('The measured study has invalid concurrency settings.');
    const modelIds = study.models.map(model=>model.model);
    if (modelIds.some(id=>typeof id!=='string' || !id) || new Set(modelIds).size!==modelIds.length || modelIds.length!==study.settings.models.length || modelIds.some(id=>!study.settings.models.includes(id))) fail('The measured study has inconsistent model identifiers.');
    const cases = new Map(state.data.cases.map(item=>[item.id,item]));
    if (new Set(study.settings.case_ids).size!==study.settings.case_ids.length || study.settings.case_ids.some(id=>!cases.has(id))) fail('The measured study includes unknown or duplicate cases.');
    const seen = new Set();
    for (const trial of study.trials) {
      const item=cases.get(trial.case_id);
      if (!item || !study.settings.case_ids.includes(trial.case_id) || !modelIds.includes(trial.requested_model) || !Number.isSafeInteger(trial.repeat) || trial.repeat<1 || trial.repeat>study.settings.repeats) fail('A measured trial does not match its declared study.');
      const key=`${trial.requested_model}/${trial.case_id}/${trial.repeat}`;
      if (seen.has(key)) fail('The measured study contains a duplicate trial.');
      seen.add(key);
      if (trial.reference_decision!==item.expected.decision || (trial.evidence_sha256 && trial.evidence_sha256!==item.evidence_hash)) fail('A measured trial does not match the published reference.');
      if (typeof trial.graded!=='boolean' || typeof trial.strict_pass!=='boolean' || (!trial.graded && trial.strict_pass) || !finite(trial.duration_seconds) || !finite(trial.known_cost_usd)) fail('A measured trial has invalid outcome or usage fields.');
      if (!Array.isArray(trial.returned_models) || trial.returned_models.some(id=>typeof id!=='string')) fail('A measured trial has invalid returned model identifiers.');
    }
    const validateAggregate=(aggregate,trials,scheduled)=>{
      const expected={scheduled,attempted:trials.length,graded:trials.filter(trial=>trial.graded).length,strict_passes:trials.filter(trial=>trial.strict_pass===true).length,false_passes:trials.filter(trial=>trial.predicted_decision==='PASS'&&trial.reference_decision!=='PASS').length,attempted_reference_nonpass:trials.filter(trial=>trial.reference_decision!=='PASS').length};
      expected.unattempted=scheduled-trials.length;
      expected.execution_errors_or_no_artifact=trials.length-expected.graded;
      if (!aggregate || Object.entries(expected).some(([key,value])=>!count(aggregate[key])||aggregate[key]!==value) || !finite(aggregate.known_cost_usd) || !finite(aggregate.duration_seconds_median) || !count(aggregate.duration_trials) || aggregate.duration_trials>trials.length || typeof aggregate.cost_complete!=='boolean' || !count(aggregate.trials_with_unknown_cost) || !count(aggregate.unresolved_reservations)) fail('The measured study totals do not reconcile with its attempted trials.');
    };
    validateAggregate(study.summary,study.trials,study.settings.case_ids.length*study.settings.repeats*study.models.length);
    study.models.forEach(model=>{
      if (!Array.isArray(model.returned_models) || model.returned_models.some(id=>typeof id!=='string')) fail('The measured study has invalid model provenance.');
      validateAggregate(model,study.trials.filter(trial=>trial.requested_model===model.model),study.settings.case_ids.length*study.settings.repeats);
    });
    return study;
  }

  function renderModelStudy() {
    const study=state.study, panel=$('#model-study');
    panel.hidden=!study;
    if (!study) return;
    const {summary,models,settings,meta,trials}=study;
    const ratio=(numerator,denominator)=>denominator?percent(numerator/denominator):'—';
    const dollars=value=>Number.isFinite(value)?`$${value.toFixed(4)}`:'Unknown';
    const complete=summary.attempted===summary.scheduled;
    const allPassed=complete && summary.attempted>0 && models.every(model=>model.attempted>0 && model.strict_passes===model.attempted);
    const metric=(value,label)=>`<div><strong>${escape(value)}</strong><span>${label}</span></div>`;
    const settingsRows=[['Provider',settings.provider || meta.provider || 'Not recorded'],['Study created (UTC)',meta.campaign_created_at],['Study status',human(meta.campaign_status)],['Cases',settings.case_ids.join(', ')],['Repeats per case / model',settings.repeats],['Concurrent trial workers',settings.workers ?? 1],['Turn / output token limits',`${settings.max_turns} turns · ${settings.max_output_tokens} output tokens per response`],...(settings.reasoning_effort?[['Reasoning effort',settings.reasoning_effort]]:[]),...(settings.service_tier?[['Service tier',settings.service_tier]]:[]),...(typeof settings.store==='boolean'?[['Provider response storage',settings.store?'Enabled':'Disabled']]:[]),['Runner / API version',`${settings.runner_version} / ${settings.provider_api_version}`],['Evidence set SHA-256',meta.dataset_hash],['Public suite SHA-256',meta.public_dataset_hash],['Prompt & tools SHA-256',settings.prompt_tools_hash],['Manifest SHA-256',meta.manifest_sha256]];
    panel.innerHTML=`<div class="study-heading"><div><p class="eyebrow">${summary.attempted?'MEASURED API STUDY':'SCHEDULED API STUDY'}</p><h2 id="model-study-title">Every attempt.<br><em>Accounted for.</em></h2><p>${escape(modelStatus())}</p><span class="study-state ${complete?'':'incomplete'}">${complete?'ALL SCHEDULED TRIALS ATTEMPTED':`${summary.unattempted} SCHEDULED TRIALS NOT ATTEMPTED`}</span></div><a class="button button-secondary button-small" href="data/model-study.json" download>Download study JSON <span aria-hidden="true">↓</span></a></div>
      <div class="study-models">${models.map(model=>`<article class="study-model"><h3>${escape(model.model)}</h3><p class="returned-model">Returned: ${escape(model.returned_models.length?model.returned_models.join(', '):'No model response recorded')}</p><div class="study-primary-metric"><strong>${ratio(model.strict_passes,model.attempted)}</strong><span>Strict pass / all attempts<br>${model.strict_passes} of ${model.attempted} attempted trials</span></div><div class="study-counts">${metric(model.scheduled,'Scheduled')}${metric(model.attempted,'Attempted')}${metric(model.graded,'Graded')}${metric(model.execution_errors_or_no_artifact,'No graded artifact')}</div><dl><dt>False PASS / reference non-PASS attempts</dt><dd>${ratio(model.false_passes,model.attempted_reference_nonpass)}<small>${model.false_passes} / ${model.attempted_reference_nonpass}</small></dd><dt>Median recorded duration</dt><dd>${Number.isFinite(model.duration_seconds_median)?`${number(model.duration_seconds_median,1)} s`:'Unknown'}<small>${model.duration_trials} / ${model.attempted} trials timed</small></dd><dt>${model.cost_complete?'Recorded estimated API cost':'Known estimated API cost'}</dt><dd>${dollars(model.known_cost_usd)}<small>${model.cost_complete?'Usage complete for all attempts':`${model.trials_with_unknown_cost} trials with unknown cost`}</small></dd>${model.unresolved_reservations?`<dt>Unresolved cost reservations</dt><dd>${model.unresolved_reservations}</dd>`:''}</dl></article>`).join('')}</div>
      ${allPassed?'<p class="study-note"><strong>Every attempted trial passed.</strong> This suite does not distinguish these models on strict-pass accuracy; the cost and timing measurements apply to this protocol.</p>':''}
      <p class="study-note">Strict pass uses every attempted trial as its denominator, including runs with no graded artifact. False PASS counts predicted PASS on a reference FAIL or HOLD; ungraded attempts remain in the displayed non-PASS denominator, so read this rate together with the no-artifact count. Costs are usage-based estimates, not provider invoices.</p>
      <p class="study-note">${escape(meta.interpretation || 'This small, correlated public development suite supports a focused engineering evaluation, not a general model ranking.')}</p>
      ${Array.isArray(study.warnings)&&study.warnings.length?`<div class="study-warnings">${study.warnings.map(warning=>`<p class="study-note">${escape(warning)}</p>`).join('')}</div>`:''}
      <details class="study-details"><summary>Study settings & provenance</summary><dl class="study-settings">${settingsRows.map(([label,value])=>`<dt>${label}</dt><dd>${escape(value)}</dd>`).join('')}</dl><p class="study-note">${escape(meta.provenance || 'Exported from preserved campaign artifacts and reconciled against the reference grader.')}</p></details>
      <details class="study-details"><summary>Every attempted trial · ${trials.length} records</summary><p class="study-note">Scroll the table horizontally on smaller screens. Each case link opens its published evidence; the downloaded study retains per-trial checks and trace hashes.</p><div class="study-table-wrap" role="region" aria-label="Measured model trial records" tabindex="0"><table class="study-trials-table"><caption>All attempted outcomes are retained. “No graded artifact” includes interrupted, refused, invalid and failed executions.</caption><thead><tr><th scope="col">Requested model</th><th scope="col">Case / repeat</th><th scope="col">Artifact outcome</th><th scope="col">Decision / reference</th><th scope="col">Duration</th><th scope="col">Known cost</th></tr></thead><tbody>${trials.map(trial=>`<tr><td>${escape(trial.requested_model)}</td><td><a href="#lab/${escape(trial.case_id)}">${escape(trial.case_id)}</a><br>Repeat ${trial.repeat}</td><td><span class="study-outcome ${trial.strict_pass===true?'passed':trial.graded?'failed':'ungraded'}">${trial.strict_pass===true?'STRICT PASS':trial.graded?'GRADED · FAIL':'NO GRADED ARTIFACT'}</span>${trialFailureNote(trial)}<span class="trial-reason">${escape(human(trial.execution_status))}${trial.termination_reason?` · ${escape(trialReason(trial.termination_reason))}`:''}</span></td><td>${escape(trial.predicted_decision || '—')} / ${escape(trial.reference_decision)}</td><td>${Number.isFinite(trial.duration_seconds)?`${number(trial.duration_seconds,1)} s`:'Unknown'}</td><td>${dollars(trial.known_cost_usd)}${trial.cost_complete?'':'<span class="trial-reason">Incomplete usage</span>'}</td></tr>`).join('')}</tbody></table></div></details>`;
  }

  async function loadModelStudy() {
    const errorNode=$('#study-load-error');
    try {
      const response=await fetch('data/model-study.json', {cache:'no-store'});
      if (response.status===404) {
        state.studyState='absent';
        $('#model-status-overview').textContent=modelStatus();
        renderResults();
        return;
      }
      if (!response.ok) throw Error('The measured study could not be retrieved.');
      const body=await response.text();
      if (body.length>5000000) throw Error('The measured study exceeds the supported artifact size.');
      let study;
      try { study=JSON.parse(body); } catch (_) { throw Error('The measured study is not valid JSON.'); }
      state.study=validateStudy(study);
      state.studyState='loaded';
      renderModelStudy();
      $('#model-status-overview').textContent=modelStatus();
      renderResults();
      errorNode.hidden=true;
    } catch (error) {
      state.study=null;
      state.studyState='error';
      $('#model-study').hidden=true;
      $('#model-status-overview').textContent=modelStatus();
      renderResults();
      errorNode.textContent=`Measured results are unavailable: ${error.message} The benchmark controls below remain inspectable.`;
      errorNode.hidden=false;
    }
  }

  function renderRunDetail() {
    const run=state.data.baselines[state.resultRun];
    if (!run) { $('#result-detail').innerHTML=''; return; }
    $$('[data-run]').forEach(button=>button.setAttribute('aria-expanded',String(Number(button.dataset.run)===state.resultRun)));
    $('#result-detail').innerHTML=`<section class="run-detail" aria-label="${escape(run.name)} case results"><div class="run-detail-heading"><div><p class="eyebrow">CASE-BY-CASE DIAGNOSTICS</p><h3>${escape(run.name)}</h3><p>${escape(run.label)} Select a case to inspect its checks.</p></div><button class="copy-button" type="button" data-action="download-run">Download run JSON ↓</button></div><div class="matrix-legend"><span><i></i> Strict pass</span><span><i class="failed"></i> One or more gates failed</span></div><div class="case-matrix">${run.results.map(result=>`<button class="matrix-cell ${result.strict_pass?'':'failed'}" type="button" data-result-case="${escape(result.case_id)}" title="${escape(result.case_id)}: ${result.strict_pass?'all checks passed':'mandatory checks failed'}, diagnostic score ${result.score}"><span>${escape(result.case_id)}</span><strong>${result.strict_pass?'✓':'×'} ${number(result.score,0)}<small>/100</small></strong></button>`).join('')}</div><p class="reference-note">A green cell means this submitted artifact passed the grader. It is not evidence of independent model capability. False PASS = predicted PASS on a reference FAIL or HOLD, divided by all reference non-PASS cases in the run.</p></section>`;
  }

  function setTab(tab, focus=false) {
    state.tab=tab;
    $$('.case-tab').forEach(button=>{const active=button.dataset.tab===tab;button.setAttribute('aria-selected',String(active));button.tabIndex=active?0:-1;});
    renderPane();
    if (focus) $(`#tab-${tab}`)?.focus();
  }

  function reveal(value=true) { state.revealed=value;renderCaseList();renderCase(); }

  function clearFilters() {
    state.query='';state.family='all';state.decision='all';
    $('#case-search').value='';$('#family-filter').value='all';$('#decision-filter').value='all';renderCaseList();
  }

  document.addEventListener('click', event=>{
    if (event.target.closest('.skip-link')) {
      event.preventDefault();
      const main=$('#main');
      main.focus({preventScroll:true});
      main.scrollIntoView({behavior:'instant',block:'start'});
      return;
    }
    const button=event.target.closest('button');
    if (!button || !state.data) return;
    const item=currentCase();
    if (button.dataset.case) { location.hash=`lab/${button.dataset.case}`; return; }
    if (button.dataset.step) { const next=state.data.cases[state.data.cases.indexOf(item)+Number(button.dataset.step)];if(next)location.hash=`lab/${next.id}`;return; }
    if (button.dataset.tab) { setTab(button.dataset.tab); return; }
    if (button.dataset.document) { state.documentId=button.dataset.document;state.documentRaw=false;renderPane();$(`[data-document="${CSS.escape(state.documentId)}"]`)?.focus({preventScroll:true});return; }
    if (button.dataset.openEvidence) { state.documentId=button.dataset.openEvidence;state.documentRaw=false;setTab('evidence',true);return; }
    if (button.dataset.run!==undefined) { state.resultRun=Number(button.dataset.run);renderRunDetail();$('#result-detail').scrollIntoView({behavior:'smooth',block:'start'});return; }
    if (button.dataset.resultCase) {
      state.control=state.resultRun;state.tab='reference';state.revealed=true;clearFilters();location.hash=`lab/${button.dataset.resultCase}`;return;
    }
    if (button.dataset.copy) { copy(button.dataset.copy,button);return; }
    switch (button.dataset.action) {
      case 'clear-filters': clearFilters(); break;
      case 'reveal': reveal(); break;
      case 'download-case': download(item,`${item.id}-public-case.json`); break;
      case 'download-reference': download(item.expected,`${item.id}-reference.json`); break;
      case 'download-run': download(state.data.baselines[state.resultRun],`aerotrace-control-${state.resultRun+1}.json`); break;
      case 'copy-instructions': copy(item.instructions,button); break;
      case 'copy-document': copy(json(item.documents.find(doc=>doc.id===state.documentId)),button); break;
      case 'toggle-doc-json': state.documentRaw=!state.documentRaw;$('#document-reader').innerHTML=renderDocument(item);break;
      case 'load-example': {
        state.drafts.set(item.id,json(item.expected));state.grades.delete(item.id);renderPane();toast('Published reference loaded. This is not a model response.');break;
      }
      case 'inject-mistake': {
        let submission;
        try { submission=JSON.parse(state.drafts.get(item.id)||json(item.expected)); if(!submission||typeof submission!=='object'||Array.isArray(submission))submission=JSON.parse(json(item.expected)); }
        catch (_) { submission=JSON.parse(json(item.expected)); }
        submission.decision=item.expected.decision==='PASS'?'FAIL':'PASS';
        state.drafts.set(item.id,json(submission));state.grades.delete(item.id);renderPane();toast('Decision changed to a known wrong answer. Grade it to inspect the failure.');break;
      }
      case 'download-submission': {
        const raw=state.drafts.get(item.id);if(!raw?.trim()){toast('Load an example or enter a submission first.');break;}download(raw,`${item.id}-submission.json`);break;
      }
      case 'grade': {
        if (typeof window.gradeSubmission!=='function') { toast('The local grader could not load. Refresh the page and try again.');break; }
        const grade=window.gradeSubmission(item,state.drafts.get(item.id)||'');state.grades.set(item.id,grade);$('#playground-result').innerHTML=renderGrade(grade);$('#playground-result').scrollIntoView({behavior:'smooth',block:'nearest'});break;
      }
    }
  });

  document.addEventListener('input',event=>{
    if (event.target.id==='case-search') { state.query=event.target.value;renderCaseList(); }
    if (event.target.id==='submission-json') { state.drafts.set(currentCase().id,event.target.value);if(state.grades.has(currentCase().id)){state.grades.delete(currentCase().id);$('#playground-result').innerHTML='<p class="draft-changed">Submission changed. Grade it again to refresh the result.</p>'; } }
  });
  document.addEventListener('change',event=>{
    if (event.target.id==='family-filter') { state.family=event.target.value;renderCaseList(); }
    if (event.target.id==='decision-filter') { state.decision=event.target.value;renderCaseList(); }
    if (event.target.id==='reference-reveal') reveal(event.target.checked);
    if (event.target.id==='control-select') { state.control=Number(event.target.value);renderPane();$('#control-select')?.focus({preventScroll:true}); }
    if (event.target.id==='diagram-load') { state.loadId=event.target.value;renderCase();$('#diagram-load')?.focus({preventScroll:true}); }
  });
  document.addEventListener('keydown',event=>{
    if (!event.target.matches('.case-tab')) return;
    const tabs=$$('.case-tab');let index=tabs.indexOf(event.target);
    if (event.key==='ArrowRight') index=(index+1)%tabs.length;
    else if (event.key==='ArrowLeft') index=(index+tabs.length-1)%tabs.length;
    else if (event.key==='Home') index=0;
    else if (event.key==='End') index=tabs.length-1;
    else return;
    event.preventDefault();setTab(tabs[index].dataset.tab,true);
  });
  window.addEventListener('hashchange',route);

  async function init() {
    try {
      const response=await fetch('data/benchmark.json', {cache:'no-store'});
      if (!response.ok) throw Error(`Report request returned ${response.status}`);
      const data=await response.json();
      if (!data.cases?.length || !data.baselines || !data.summary) throw Error('The report does not match the published data contract.');
      state.data=data;state.caseId=data.cases[0].id;
      renderOverview();renderCaseList();renderResults();route();
      $('#load-status').hidden=true;
      loadModelStudy();
    } catch (error) {
      const status=$('#load-status');status.classList.add('error');status.setAttribute('role','alert');status.innerHTML=`The evidence register could not load. ${escape(error.message)} <a href="data/benchmark.json">Open the report directly ↗</a>`;
    }
  }
  init();
})();
