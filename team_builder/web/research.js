"use strict";
(() => {
const $ = id => document.getElementById(id);
const el = (tag, text) => { const node = document.createElement(tag); if(text !== undefined) node.textContent = text; return node; };
const button = (text, fn) => { const b=el('button',text); b.type='button'; b.onclick=()=>guard(fn); return b; };
const option=(text,value)=>new Option(text,value);
const label=(name,control)=>{ const l=el('label',name); l.append(control); return l; };
let records=[], projects=[], cursor=null, matrix=[], built=null, matrixRoute=null, frozen=null, result=null, busy=false;
let activeView='compare';
const runCache=new Map();
let registryEpoch=0, experimentEpoch=0, resultEpoch=0, strategyEpoch=0, optimizationEpoch=0;
async function api(action,args={}) { const {ok,data}=await ApolloProjects.request('research-'+action,args); if(!ok) throw Error(data.error||'Research request failed'); return data; }
function say(text,{routine=false}={}){
 const status=$('lab-status');
 status.classList.toggle('lab-announce-only',routine);
 status.textContent=text;
}
function showView(view, focus){
 activeView=view;
 for(const section of document.querySelectorAll('[data-lab-section]')) section.hidden=section.dataset.labSection!==view;
 for(const button of document.querySelectorAll('[data-lab-view]')) button.setAttribute('aria-pressed',String(button.dataset.labView===view));
 if(focus) focus.focus();
}
for(const button of document.querySelectorAll('[data-lab-view]')) button.onclick=()=>showView(button.dataset.labView);
$('lab-manage-benchmarks').onclick=()=>{
 const registry=$('lab-registry');
 showView('tools');
 registry.open=true;
 registry.querySelector('summary').focus();
};
function designActions(){
 const current=Boolean(built&&built===matrixKey());
 const hasSuites=$('experiment-suite').options.length>1;
 const benchmarks=$('lab-manage-benchmarks');
 benchmarks.classList.toggle('primary',!hasSuites);
 benchmarks.classList.toggle('lab-text-button',hasSuites);
 benchmarks.textContent=hasSuites?'Manage benchmark suites':'Open benchmark registry';
 $('build-matrix').hidden=current||!hasSuites;
 $('experiment-preview').hidden=!current||Boolean(frozen);
 const issue=!$('experiment-question').value.trim() ? 'Enter a comparison question.' :
  !$('experiment-suite').value ? 'Choose a benchmark suite.' : current ? matrixProblem() : '';
 $('build-matrix').disabled=Boolean(issue);
 $('experiment-preview').disabled=!current||Boolean(issue);
 $('experiment-register').hidden=!frozen;
 $('experiment-register').disabled=!frozen;
 const reason=$('lab-next-reason');
 reason.textContent=issue;
 reason.hidden=Boolean(frozen)||!hasSuites||!issue;
}
function matrixProblem(){
 try {
  const projects=matrix.map(cell=>cell.reference().project);
  return new Set(projects).size===projects.length ? '' : 'Choose a different project for each cell.';
 } catch (_) { return 'Choose a project, approved run and evaluator for each cell.'; }
}
function invalidate(){ ++experimentEpoch; frozen=null; $('preview-details').hidden=true; $('preview-summary').hidden=true; designActions(); }
function designChanged(){
 invalidate();
 if(built&&built!==matrixKey())$('matrix-status').textContent='Design changed. Choose trial runs again.';
 else if(built)$('matrix-status').textContent=`${matrix.length} planned cells.`;
}
async function guard(fn, action, pending){
 if(busy)return;
 busy=true;
 $('lab').setAttribute('aria-busy','true');
 const label=action?.textContent;
 if(action){action.textContent=pending;action.setAttribute('aria-disabled','true');}
 try{await fn();}catch(error){say(error.message);}
 finally{
  busy=false;
  $('lab').removeAttribute('aria-busy');
  if(action){action.textContent=label;action.removeAttribute('aria-disabled');}
 }
}
function renderRegistry(){
 const filter=$('registry-filter').value;
 $('registry-list').replaceChildren(...records.filter(r=>!filter||r.kind===filter).map(r=>{const li=el('li');li.append(button(`${r.kind}: ${r.label} · ${r.id.slice(0,8)}`,async()=>{
  const record=await api('get',{id:r.id}); $('record-view').textContent=JSON.stringify(record,null,2); $('record-details').hidden=false;$('record-details').open=true;
 }));return li;}));
 for(const [id,kind,prompt] of [['experiment-suite','suite','Choose a pinned suite'],['experiment-select','experiment','Choose an experiment'],['subset-suite','suite','Choose a pinned subset'],['screening-suite','suite','Execute all cells']]){
  const select=$(id), before=select.value; select.replaceChildren(option(prompt,''),...records.filter(r=>r.kind===kind).map(r=>option(`${r.label} · ${r.id.slice(0,8)}`,r.id))); if([...select.options].some(o=>o.value===before))select.value=before;
 }
 for(const [id,kind,defaults] of [['strategy-task','task',[option('Choose a task','')]],['strategy-policy','strategy-policy',[option('Static',''),option('Reviewed policy (or static fallback)','promoted')]]]){const select=$(id),before=select.value;select.replaceChildren(...defaults,...records.filter(r=>r.kind===kind).map(r=>option(r.label+' · '+r.id.slice(0,8),r.id)));if([...select.options].some(o=>o.value===before))select.value=before;}
 const sources=$('experiment-sources'), selected=new Set([...sources.selectedOptions].map(o=>o.value)); sources.replaceChildren(...records.filter(r=>r.kind==='source').map(r=>{const o=option(`${r.label} · ${r.status}${r.superseded?' (superseded)':''} · ${r.id.slice(0,8)}`,r.id);o.selected=selected.has(r.id);return o;}));
 $('registry-more').hidden=!cursor;
}
async function loadRegistry(more=false){
 const data=await api('catalogue',more?{after:cursor}:{});
 const before=$('experiment-select').value, previousDesign=built&&matrixKey();
 const previousStrategy=[$('strategy-task').value,$('strategy-policy').value].join('\n');
 projects=data.projects; cursor=data.next_after;
 records=more?[...new Map([...records,...data.versions].map(r=>[r.id,r])).values()]:data.versions;
 ++registryEpoch; runCache.clear(); renderRegistry();
 if(before!==$('experiment-select').value) clearResult();
 if(previousStrategy!==[$('strategy-task').value,$('strategy-policy').value].join('\n')) invalidateStrategy();
 if(previousDesign&&previousDesign!==matrixKey()) designChanged();
 // Refresh can change the available source selections, so a pending approval
 // is deliberately invalidated even if the matrix itself still matches.
 invalidate();
 $('contrast-list').replaceChildren(...data.contrasts.map(c=>el('li',`${c.label}: ${c.status}`)));
}
async function listRuns(project){
 if(!runCache.has(project)){
  const runs=[]; let before; const epoch=registryEpoch;
  do{ const page=await api('catalogue',{project,...(before?{before}:{})});runs.push(...page.runs);before=page.next_before; }while(before&&runs.length<200);
  const bounded=runs.slice(0,200);
  if(epoch===registryEpoch)runCache.set(project,bounded);
  return bounded;
 }return runCache.get(project);
}
function referencePicker(container,{fresh=true,route=null,onChange=()=>{}}={}){
 const project=el('select'),run=el('select'),evaluator=el('select');let available=[],generation=0;
 project.append(option('Choose project',''),...projects.map(p=>option(p.name+' · '+p.id.slice(0,6),p.id)));
 const update=()=>{ const r=available.find(r=>r.id===run.value); evaluator.replaceChildren(option('Choose evaluator',''),...(r?.evaluators||[]).map(id=>option(id,id))); evaluator.disabled=!r; onChange(); };
 run.disabled=evaluator.disabled=true;
 project.onchange=async()=>{const mine=++generation,epoch=registryEpoch;onChange();available=[];run.disabled=evaluator.disabled=true;run.replaceChildren(option('Loading approved runs…',''));evaluator.replaceChildren();try{const rows=project.value?await listRuns(project.value):[];if(mine!==generation)return;if(epoch!==registryEpoch){run.replaceChildren(option('Registry refreshed; select the project again',''));return;}available=rows.filter(r=>r.eligible&&(!route||r.route===route)&&(!fresh||r.state==='approved'));run.replaceChildren(option(available.length?'Choose run':'No eligible runs',''),...available.map(r=>option(`${r.title} · ${r.state} · ${r.id.slice(0,8)}${r.profile?' · saved profile '+r.profile.slice(0,8):''}`,r.id)));run.disabled=!available.length;}catch(error){if(mine===generation){run.replaceChildren(option('Unavailable',''));say(error.message);}}};
 run.onchange=update;evaluator.onchange=onChange;
 const group=el('div');group.className='lab-fields';group.append(label('Project',project),label('Approved run (latest 200)',run),label('Protected evaluator job',evaluator));container.append(group);
 return ()=>{const selected=available.find(r=>r.id===run.value);if(!project.value||!selected||!selected.evaluators.includes(evaluator.value))throw Error('Complete every eligible project/run/evaluator selection.');return {project:project.value,run:run.value,evaluator:evaluator.value,route:selected.route};};
}
const templates={source:{title:'',citation:'',date:'',status:'reported',method:'',sample:'',comparator:'',route_settings:'',resources:'',findings:'',limitations:'',applicability:''},task:{title:'',split:'development',domain:'',difficulty:'',horizon:'',coupling:'',risk:'',tools:''},suite:{title:'',tier:'smoke',tasks:[]}};
let registryRef;
function recordTemplate(){const kind=$('record-kind').value;const raw=structuredClone(templates[kind]);const container=$('registry-reference');container.replaceChildren();container.hidden=kind==='source';registryRef=null;if(kind==='task')registryRef=referencePicker(container,{fresh:false});if(kind==='suite'){const checks=records.filter(r=>r.kind==='task').map(r=>{const c=el('input');c.type='checkbox';c.value=r.id;const l=el('label',r.label+' · '+r.id.slice(0,8));l.className='suite-choice';l.append(c);container.append(l);return c;});registryRef=()=>checks.filter(c=>c.checked).map(c=>c.value);} $('record-json').value=JSON.stringify(raw,null,2);}
const executionModes=['single-agent','selective-delegation','parallel-independent','competing-solutions'];
function variantCount(kind){return kind==='paired'?2:kind==='multi-arm'?3:4;}
function variantFields(pinned=null){
 const kind=$('experiment-kind').value, count=variantCount(kind), div=$('variant-fields');div.replaceChildren();
 const selectedDesign = pinned?.variants ? pinned : null;
 if(kind==='factorial-2x2'){for(let i=0;i<2;i++){const input=el('input');input.id='factor-'+i;input.value=selectedDesign?.factors?.[i] || 'Factor '+(i+1);div.append(label('Factor '+(i+1),input));}}
 const names=kind==='modes'?['Solo owner','Selective delegation','Parallel workers','Competing solutions']:kind==='four-arm'?['Baseline','Variant A','Variant B','Variant C']:kind==='paired'?['Baseline','Treatment']:kind==='multi-arm'?['Model-directed solo','Guided solo','Collective']:['0 / 0','0 / 1','1 / 0','1 / 1'];
 const selected=el('select');selected.id='selected-variant';
 for(let i=0;i<count;i++){const input=el('input');input.id='variant-'+i;input.value=selectedDesign?.variants[i].label || names[i];div.append(label('Variant '+(i+1),input));selected.append(option('Variant '+(i+1),selectedDesign?.variants[i].id || (kind==='paired'?['baseline','treatment'][i]:`cell-${i}`)));}
 if(selectedDesign) selected.value=selectedDesign.selected_variant;
 div.append(label('Predeclared selected variant (not an automatic choice)',selected));invalidate();
}
function readDesign(){const kind=$('experiment-kind').value;return {kind:['modes','four-arm'].includes(kind)?'multi-arm':kind,variants:Array.from({length:variantCount(kind)},(_,i)=>({id:$('selected-variant').options[i].value,label:$('variant-'+i).value,...(kind==='modes'?{mode:executionModes[i]}:{}),...(kind==='factorial-2x2'?{levels:[Math.floor(i/2),i%2]}:{})})),selected_variant:$('selected-variant').value,seed:Number($('experiment-seed').value),repeats:Number($('experiment-repeats').value),smallest_effect:Number($('experiment-effect').value),order:$('experiment-order').value,...(kind==='factorial-2x2'?{factors:[$('factor-0').value,$('factor-1').value]}:{})};}
function matrixKey(){try{return ApolloResearchView.matrixKey($('experiment-suite').value,readDesign());}catch(_){return null;}}
async function build(){
 if(!$('experiment-question').value.trim()){$('experiment-question').focus();throw Error('Enter the question this comparison should answer.');}
 if(!$('experiment-suite').value){$('experiment-suite').focus();throw Error('Choose a benchmark suite, or add one in the registry.');}
 invalidate();matrix=[];built=null;$('experiment-preview').disabled=true;
 $('trial-matrix').replaceChildren();$('matrix-status').textContent='Loading pinned benchmark versions…';
 const suiteId=$('experiment-suite').value, design=readDesign(), key=matrixKey(), epoch=experimentEpoch;
 const suite=(await api('get',{id:suiteId})).definition;
 if(!Number.isInteger(design.repeats)||design.repeats<1||design.repeats>8||suite.tasks.length*design.variants.length*design.repeats>32)throw Error('Choose a matrix of at most 32 cells and 1–8 repeats.');
 const route=suite.route, fragment=document.createDocumentFragment(), cells=[];
 for(const task of suite.tasks){
  const t=(await api('get',{id:task})).definition;
  if(epoch!==experimentEpoch||key!==matrixKey()){ $('matrix-status').textContent='Design changed. Build the new matrix.';return; }
  for(let repeat=1;repeat<=design.repeats;repeat++)for(const v of design.variants){
   const f=el('fieldset');f.className='cell';f.append(el('legend',`${t.title} / Repeat ${repeat} / ${v.label}`));
   const reference=referencePicker(f,{fresh:route!=='retained-candidate',route,onChange:invalidate});
   let decision;
   if(route==='retained-candidate' && (!v.mode || v.mode==='competing-solutions')){
    decision=el('input');decision.maxLength=64;decision.oninput=invalidate;
    f.append(label(v.mode?'Saved candidate decision':'Saved candidate decision (optional)',decision),
     el('small','Use the first run in the saved comparison. All alternatives count toward the allowance. Descriptive results only.'));
   }
   cells.push({task,repeat,variant:v.id,reference,decision});fragment.append(f);
  }
 }
 if(epoch!==experimentEpoch||key!==matrixKey()){ $('matrix-status').textContent='Design changed. Build the new matrix.';return; }
 $('trial-matrix').replaceChildren(fragment);matrix=cells;matrixRoute=route;built=key;designActions();
 $('matrix-status').textContent=`${matrix.length} cells. Choose a different project and approved run for each.`;
 if(activeView==='compare')$('trial-matrix').querySelector('select').focus();
}
function spec(){if(!built||built!==matrixKey())throw Error('Rebuild the matrix for the current suite/design/repeat count.');return {version:1,title:$('experiment-title').value,question:$('experiment-question').value,suite:$('experiment-suite').value,contrast:matrixRoute==='retained-candidate'?'retained-candidate':'local-check',design:readDesign(),...($('measure-mechanisms').checked?{measure_mechanisms:true}:{}),comparison_basis:$('comparison-basis').value,...($('screening-suite').value?{screening_suite:$('screening-suite').value}:{}),...($('experiment-sources').selectedOptions.length?{source_versions:[...$('experiment-sources').selectedOptions].map(o=>o.value)}:{}),max_activations:Number($('experiment-budget').value),cells:matrix.map(c=>({task:c.task,repeat:c.repeat,variant:c.variant,reference:c.reference(),...(c.decision?.value.trim()?{decision:c.decision.value.trim()}:{})}))};}
function renderRows(){
 const div=$('trial-results');div.replaceChildren();$('result-details').hidden=true;
 const record=result;if(!record)return;
 const rows=ApolloResearchView.trialRows(record,$('analysis-scope').value,$('trial-filter').value);
 $('trial-count').textContent=`${rows.length} of ${record.rows.length} planned cells shown.`;
 if(!rows.length){div.append(el('p','No trial cells match this scope and filter.'));return;}
 const wrapper=el('div');wrapper.className='table-wrap';wrapper.tabIndex=0;wrapper.setAttribute('aria-label','Trial evidence table (scroll if needed)');
 const table=el('table'),head=el('thead'),tr=el('tr');
 for(const title of ['Variant / repeat','Task / mechanism','Claims','Evidence']){const th=el('th',title);th.scope='col';tr.append(th);}head.append(tr);table.append(head);
 const body=el('tbody');
 for(const r of rows){
  const variant=record.manifest.design.variants.find(v=>v.id===r.variant)?.label||r.variant;
  const row=el('tr');row.append(el('td',`${variant} / ${r.repeat} · ${r.task.slice(0,8)}${r.screening_selected===false?' · outside screening':''}`),el('td',`${r.task_outcome} / ${r.mechanism_outcome}`),el('td',Number.isFinite(r.claimed)?String(r.claimed)+(r.dispatch_evidence&&r.dispatch_evidence!=='verified-initial-dispatch'?' (retained)':''):'Unknown'));
  const evidence=el('td'),p=projects.find(p=>p.id===r.project),cell=record.manifest.cells.find(c=>c.run===r.run);
  if(r.choice_result){
   const choice=r.choice_result;
   evidence.append(el('p',choice.pool_size+' candidates · '+(choice.abstained?'No choice made':'Chosen outcome '+choice.selected)+
    ' · Best observed '+choice.best_observed+'. Saved preference only.'));
  }
  if(r.dispatch_evidence)evidence.append(el('p',ApolloResearchView.dispatchLabel(r)));
  if(p){const link=el('a','Open exact run');link.href=`/office?project=${encodeURIComponent(p.office_project)}&run=${encodeURIComponent(r.run)}`;evidence.append(link,el('br'));}
  evidence.append(button('Evidence',()=>{if(result!==record)return;$('trial-detail').textContent=JSON.stringify({observation:r,frozen_cell:cell},null,2);$('result-details').hidden=false;$('result-details').open=true;$('result-details').querySelector('summary').focus();}));
  if(cell?.configuration_lineage&&!r.choice_result)evidence.append(button('Reuse saved version',async()=>{const preview=await api('reuse',{id:record.id,run:r.run});if(result!==record)return;if(confirm('Save this exact version in the selected registry without changing defaults or grants? '+preview.id)){await api('reuse',{id:record.id,run:r.run,approval:preview.id});say('Configuration saved; no default changed.');}}));
  row.append(evidence);body.append(row);
 }table.append(body);wrapper.append(table);div.append(wrapper);
}
function clearResult(){
 $('comparison-takeaway').hidden=true;
 ++resultEpoch;result=null;$('analysis-scope').value='full';$('analysis-scope').disabled=true;$('result-details').hidden=true;$('export-details').hidden=true;$('subset-result').textContent='';
 $('comparison-result').hidden=true;$('experiment-inspect').disabled=!$('experiment-select').value;$('experiment-inspect').classList.add('primary');
 const reason=$('lab-inspect-reason');
 reason.hidden=!$('experiment-inspect').disabled;
 reason.textContent=$('experiment-select').options.length>1?'Choose a comparison to inspect.':'Register a comparison to see its results here.';
 $('experiment-start').disabled=true;$('experiment-export').disabled=true;$('variant-results').replaceChildren();$('contrast-results').replaceChildren();$('trial-results').replaceChildren();$('trial-count').textContent='';$('result-scope').textContent='Inspect the selected experiment.';$('start-reason').textContent=ApolloResearchView.startBlock(null);
}
function show(record){
 if(record.id!==$('experiment-select').value)return false;
 clearResult();result=record;$('comparison-result').hidden=false;
 const scope=$('analysis-scope');scope.disabled=!record.screening_analysis;scope.value=record.screening_analysis?'screening':'full';
 $('analysis-scope-label').hidden=!record.screening_analysis;
 const blocked=ApolloResearchView.startBlock(record);$('experiment-start').disabled=Boolean(blocked);$('experiment-start').hidden=Boolean(blocked);
 $('experiment-inspect').classList.remove('primary');
 $('start-reason').textContent=blocked||'Start rechecks the exact manifest and selected approved runs.';
 $('experiment-export').disabled=false;renderAnalysis();return true;
}
function showPreview(preview){
 const summary=ApolloResearchView.manifestSummary(preview.manifest), box=$('preview-summary');
 box.replaceChildren(el('h3','Review comparison'),el('p',`${summary.planned} planned cells · ${summary.selected} selected · ${summary.reserved}/${summary.maximum} reserved activations${summary.fullReserved!==summary.reserved?` (${summary.fullReserved} full matrix)`:''}.`),el('p',summary.retained?'Retained evidence is read-only.':'Registration saves this exact comparison. Starting the approved checks is a separate step.'),el('code',preview.id));
 box.hidden=false;
}
function renderAnalysis(){
 if(!result)return;const {manifest}=result, screening=$('analysis-scope').value==='screening'&&result.screening_analysis, analysis=screening?result.screening_analysis:result.analysis;
 const scope=result.dispatch_coverage;
 $('result-scope').textContent=`${manifest.tier} · ${manifest.split} · ${result.rows.length} planned cells · ${manifest.reserved_activations}/${manifest.max_activations} reserved activations. ${scope.verified_initial_dispatches}/${scope.selected} selected dispatches verified; ${scope.scheduler_returned} scheduler returns. ${manifest.execution_mode==='retained-only'?'Retained observational evidence; execution disabled.':'Local fixture evidence only.'} ${manifest.screening?'Manual screening only; no full-suite execution claim. ':''}Matched compute not established.`;
 const fmt=x=>typeof x==='number'?String(Math.round(x*1000)/1000):'unknown';const interval=x=>x?x.map(fmt).join(' to '):'unavailable';
 const lead=$('comparison-takeaway'), baseline=analysis.variants[0];
 const choice=analysis.variants.find(v=>v.variant===manifest.design.selected_variant)||baseline;
 const contrast=analysis.contrasts.find(c=>c.baseline===baseline.variant&&c.treatment===choice.variant);
 const label=manifest.design.variants.find(v=>v.id===choice.variant)?.label||choice.variant;
 const claims=choice.claims.known===choice.planned && baseline.claims.known===baseline.planned ?
    fmt(choice.claims.mean-baseline.claims.mean) : 'unknown';
 lead.hidden=false;
 lead.textContent=label+' · '+choice.joint_pass+' of '+choice.planned+' passed both checks · '+choice.unknown+' unknown. '+
    (contrast?'Paired effect '+fmt(contrast.effect)+' (95% interval '+interval(contrast.interval95)+'). Mean change in work claims per cell '+claims+'. ':'Baseline selected. ')+
    'Provider spend is unverified.';
 $('variant-results').replaceChildren(...analysis.variants.map(v=>{const c=el('article');c.append(el('h3',manifest.design.variants.find(x=>x.id===v.variant)?.label||v.variant),el('p',`${v.joint_pass}/${v.planned} joint passes · ${v.unknown} unknown`),el('p',`Joint outcome quadrants: ${Object.entries(v.joint).map(([k,n])=>`${k}: ${n}`).join('; ')}`),el('p',`Known claims ${v.claims.known}/${v.planned}; mean ${fmt(v.claims.mean)}`),el('p',`Admission time ${v.admission_ms.known}/${v.planned}; mean ${fmt(v.admission_ms.mean)} ms (local scheduler)`),el('p',`Any/all observed repeat pass: ${v.repeat_any_pass}/${v.repeat_all_pass} of ${v.complete_tasks} complete tasks`));return c;}));
 const comparison=$('contrast-results');comparison.replaceChildren(el('h3',screening?'Screening: paired task-level effects':'All planned cells: paired task-level effects'),...analysis.contrasts.map(c=>{const d=el('div');d.className='contrast-row';d.append(el('p',`${c.baseline} → ${c.treatment}: effect ${fmt(c.effect)} · ${c.tasks} task clusters · ${c.missing_pairs} missing pairs · interval ${interval(c.interval95)}`),el('p',`All-planned missing-data bounds: ${interval(c.all_planned_effect_bounds)} · paired admission difference ${fmt(c.resource_differences.admission_ms.effect)} ms (${c.resource_differences.admission_ms.repeat_blocks} known pairs)`));return d;}),el('p',`Pareto (joint pass / observed claims): ${analysis.pareto.eligible?analysis.pareto.variants.join(', '):'incomplete coverage'}`),el('p',`Pareto (joint pass / scheduler admission time): ${analysis.time_pareto.eligible?analysis.time_pareto.variants.join(', '):'not comparable'}`));
 if(analysis.factorial)comparison.append(el('p',`2×2 interaction: ${fmt(analysis.factorial.effect)}; main effects ${analysis.factorial.main_effects.map(x=>fmt(x.effect)).join(', ')}; ${analysis.factorial.tasks} task clusters`));
 if(result.source_status.length)comparison.append(el('p',`Attributed sources: ${result.source_status.length}; ${result.source_status.filter(s=>s.superseded).length} superseded. Status is operator-entered.`));
 const detail=el('details');detail.append(el('summary','Complete scientific analysis and resource coverage'),el('pre',JSON.stringify(analysis,null,2)));comparison.append(detail);renderRows();
}
$('registry-refresh').onclick=()=>guard(()=>loadRegistry());$('registry-more').onclick=()=>guard(()=>loadRegistry(true));$('registry-filter').onchange=renderRegistry;
$('record-kind').onchange=recordTemplate;$('record-template').onclick=recordTemplate;$('record-save').onclick=()=>guard(async()=>{const kind=$('record-kind').value,definition=JSON.parse($('record-json').value);if(kind==='task')definition.reference=registryRef();if(kind==='suite'&&registryRef){const selected=registryRef();if(selected.length)definition.tasks=selected;}const r=await api('put',{kind,definition});say('Saved '+r.id);await loadRegistry();});
$('measure-mechanisms').onchange=designChanged;
$('experiment-fields').oninput=designChanged;$('experiment-fields').onchange=designChanged;$('experiment-kind').addEventListener('change',()=>{variantFields();designChanged();});$('build-matrix').onclick=()=>guard(async()=>{try{await build();}catch(error){$('matrix-status').textContent='Matrix not built. Check the design and try again.';throw error;}},$('build-matrix'),'Opening trial choices…');
$('experiment-preview').onclick=()=>guard(async()=>{
 invalidate();const raw=spec(),epoch=experimentEpoch;
 const preview=await api('preview',{spec:raw});
 if(epoch!==experimentEpoch||!ApolloResearchView.stillCurrent(spec,raw))throw Error('Design or references changed during preview. Preview again.');
 frozen={raw,id:preview.id};showPreview(preview);designActions();
 $('manifest-view').textContent=JSON.stringify(preview,null,2);$('preview-details').hidden=false;$('preview-details').open=false;
 if(activeView==='compare')$('experiment-register').focus();
},$('experiment-preview'),'Preparing review…');
$('experiment-register').onclick=()=>guard(async()=>{
 if(!frozen||!ApolloResearchView.stillCurrent(spec,frozen.raw))throw Error('Preview changed. Preview again.');
 const approved=frozen, selection=$('experiment-select').value, epoch=resultEpoch;invalidate();
 const r=await api('register',{spec:approved.raw,approval:approved.id});await loadRegistry();
 if(epoch===resultEpoch&&selection===$('experiment-select').value&&[...$('experiment-select').options].some(o=>o.value===r.id)){
  $('experiment-select').value=r.id;clearResult();const inspectEpoch=resultEpoch;const record=await api('inspect',{id:r.id});
  if(inspectEpoch===resultEpoch&&show(record)&&activeView==='compare')showView('results',$('lab-results-heading'));
 }
 say('Registered exact manifest '+r.id.slice(0,8)+'. Start remains separate.');
},$('experiment-register'),'Registering…');
$('replay-change').oninput=()=>{
  $('replay-observations').hidden=true;
  $('replay-outcome').textContent='';
};
$('replay-compare').onclick=()=>guard(async()=>{
  const text=$('replay-change').value;
  const request={id:"explain",mode:"steer",kind:"answer",at:"during-tool",text:"Which readers still depend on this?"};
  const data=await api("replay-input",{version:1,events:[
    {id:"initial",mode:"steer",at:"brief",kind:"work",text:"Remove the old column."},
    request,request,
    {id:"later",mode:"queue",at:"before-checkpoint",kind:"work",text:"Check the second export."},
    {id:"change",mode:"steer",at:"during-reset",kind:"constraint",text,replaces:"initial"},
    {id:"repeat",mode:"steer",at:"before-reply",kind:"constraint",text}
  ],expected:{steer:["explain","change","repeat"],queue:["later"],answers:["explain"]}});
  if(text!==$('replay-change').value)return;
  const ok=data.same_projection && data.rows.every(row=>row.mechanism==="pass");
  $('replay-outcome').textContent=ok?
    "Both kept the correction, the repeated instruction, one follow-up and one question. The retry added no extra work. Model behavior is unmeasured.":
    "At least one path missed the expected instructions. Inspect the retained counts.";
  $('replay-data').textContent=JSON.stringify(data,null,2);
  $('replay-observations').hidden=false;
});
$('experiment-copy').onclick=()=>guard(async()=>{
  const id=$('experiment-select').value,epoch=experimentEpoch;
  const {draft}=await api('blueprint',{id});
  if(id!==$('experiment-select').value||epoch!==experimentEpoch)throw Error('Selection changed. Choose the comparison again.');
  const design=draft.design;
  const uiKind=design.kind==='multi-arm' && design.variants.length===4 ? (design.variants[0].mode?'modes':'four-arm') : design.kind;
  if(design.variants.length!==variantCount(uiKind) ||
     design.variants.some((v,i)=>v.levels && (v.levels[0]!==Math.floor(i/2)||v.levels[1]!==i%2)))
    throw Error('Use research blueprint in the CLI for this custom variant order.');
  const has=(field,id)=>[...$(field).options].some(item=>item.value===id);
  if(!has('experiment-suite',draft.suite) || draft.screening_suite&&!has('screening-suite',draft.screening_suite) ||
    (draft.source_versions||[]).some(id=>!has('experiment-sources',id)))throw Error('Load the referenced registry pages first.');
  if(!confirm('Replace the design draft? You will need to choose new runs.'))return;
  invalidate();built=null;matrix=[];matrixRoute=null;
  $('trial-matrix').replaceChildren();$('experiment-preview').disabled=true;
  for(const [field,value] of Object.entries({title:draft.title,question:draft.question,suite:draft.suite,kind:uiKind,
      order:design.order,seed:design.seed,repeats:design.repeats,effect:design.smallest_effect,budget:draft.max_activations})){
    $('experiment-'+field).value=value;
  }
  $('measure-mechanisms').checked=Boolean(draft.measure_mechanisms);
  $('comparison-basis').value=draft.comparison_basis||'descriptive';
  $('screening-suite').value=draft.screening_suite||'';
  for(const option of $('experiment-sources').options)option.selected=(draft.source_versions||[]).includes(option.value);
  variantFields(design);clearResult();
  $('matrix-status').textContent='Copied the design. Build a new matrix and choose fresh references.';
  showView('compare',$('experiment-question'));
});
$('analysis-scope').onchange=renderAnalysis;
$('experiment-select').onchange=clearResult;
$('experiment-inspect').onclick=()=>guard(async()=>{const id=$('experiment-select').value;clearResult();const epoch=resultEpoch;const record=await api('inspect',{id});if(epoch===resultEpoch&&show(record))say('Results loaded.');},$('experiment-inspect'),'Loading results…');
$('experiment-start').onclick=()=>guard(async()=>{
 if(!result||result.id!==$('experiment-select').value||ApolloResearchView.startBlock(result))throw Error('Inspect fresh eligible selected runs first.');
 if(!confirm(`Start ${result.dispatch_coverage.selected} selected fresh approved local-check cells for ${result.id}?`))return;
 const id=result.id;clearResult();const epoch=resultEpoch;say('Running the approved local checks…');
 if(activeView==='results')$('experiment-inspect').focus();
 const record=await api('execute',{id,approval:id});
 if(epoch===resultEpoch&&show(record)){
  say('The comparison results are available.');
  if(activeView==='results')$('comparison-takeaway').focus();
 }
},$('experiment-start'),'Starting checks…');
$('subset-compare').onclick=()=>guard(async()=>{const record=result,suite=$('subset-suite').value;if(!record||record.id!==$('experiment-select').value)throw Error('Inspect the full experiment first.');$('subset-result').textContent='';const data=await api('subset',{id:record.id,suite});if(record===result&&suite===$('subset-suite').value)$('subset-result').textContent=JSON.stringify(data,null,2);});
$('subset-suite').onchange=()=>{$('subset-result').textContent='';};
$('experiment-export').onclick=()=>guard(async()=>{const record=result;if(!record||record.id!==$('experiment-select').value)throw Error('Inspect the selected experiment first.');$('export-details').hidden=true;const exported=await api('export',{id:record.id,expect_record:record.record_sha256});if(record!==result)return;$('export-view').textContent=JSON.stringify(exported,null,2);$('export-details').hidden=false;$('export-details').open=true;});$('trial-filter').onchange=renderRows;
// G10 shares the same scoped API; no automatic execution or default change.
let strategyRefs=[], optimizationPreview=null;
function invalidateStrategy(){++strategyEpoch;$('strategy-details').hidden=true;$('strategy-result').hidden=true;$('strategy-summary').textContent='';}
const showJSON=(id,data)=>{const box=$(id);box.hidden=false;box.textContent=JSON.stringify(data,null,2);};
const strategyRequest=()=>{if(!strategyRefs.length||strategyRefs.length!==Number($('strategy-count').value))throw Error('Build the current candidate selection first.');return {task:$('strategy-task').value,candidates:strategyRefs.map(ref=>ref()),max_activations:Number($('strategy-cap').value),preference:$('strategy-preference').value,...($('strategy-policy').value?{policy:$('strategy-policy').value}:{}),...($('strategy-override').value?{override:$('strategy-override').value.trim()}: {})};};
$('strategy-count').oninput=$('strategy-count').onchange=()=>{invalidateStrategy();$('strategy-recommend').disabled=true;$('strategy-load-request').disabled=true;};
for(const id of ['strategy-task','strategy-preference','strategy-cap','strategy-policy','strategy-override'])for(const event of ['input','change'])$(id).addEventListener(event,invalidateStrategy);
$('strategy-build').onclick=()=>guard(async()=>{const count=Number($('strategy-count').value);if(!Number.isInteger(count)||count<1||count>8)throw Error('Choose one to eight candidates.');const box=$('strategy-candidates');box.replaceChildren();strategyRefs=[];for(let i=0;i<count;i++){const f=el('fieldset');f.className='cell';f.append(el('legend',`Candidate ${i+1}`));strategyRefs.push(referencePicker(f,{route:'local-catalog',onChange:invalidateStrategy}));box.append(f);}$('strategy-recommend').disabled=false;$('strategy-load-request').disabled=false;$('strategy-summary').textContent='Choose fresh approved plans. No work starts.';$('strategy-result').hidden=true;});
$('strategy-recommend').onclick=()=>guard(async()=>{const raw=strategyRequest(),epoch=++strategyEpoch;$('strategy-details').hidden=true;const data=await api('recommend',raw);if(epoch!==strategyEpoch||!ApolloResearchView.stillCurrent(strategyRequest,raw))return;$('strategy-summary').textContent=`${data.selected?'Suggested run '+data.selected.reference.run.slice(0,12):'No eligible recommendation'} · ${data.blocked.length} blocked.`;showJSON('strategy-result',data);$('strategy-details').hidden=false;$('strategy-details').open=false;});
function clearOptimization(){++optimizationEpoch;optimizationPreview=null;$('optimization-approve').disabled=true;$('optimization-result').hidden=true;}
function optimizationTemplate(){clearOptimization();const action=$('optimization-action').value;const templates={
 'policy-status':{},'policy-fit':{experiments:[],max_activations:4,preference:'ordered',minimum_tasks:5,smallest_effect:.1},
 'policy-evaluate':{policy:'',experiments:[],smallest_effect:.1},'policy-replay':{evaluation:''},'policy-promote':{evaluation:''},'policy-rollback':{},
 'calibration-preview':{spec:{full:'',subset:'',tolerance:0.1,minimum_task_clusters:5}},'calibration-evaluate':{id:''},
 'strategy-comparison':{title:'Search allocation',recommendation:{task:'',candidates:[],max_activations:4},budget:8,trials:2,seed:0},
 'strategy-search':{recommendation:{task:'',candidates:[],max_activations:4},budget:8,trials:2,method:'focused',seed:0},
 'information-value':{task:'',actions:[{id:'check',kind:'targeted-test',reference:{project:'',run:'',evaluator:''},benefit:[.3,.6]}],remaining_activations:4,protected_reserve:1,hard_requirement:false,claim_penalty:.1},
 'procedure-inspect':{id:''},'procedure-package':{id:'',project:'',role:'',role_version:''},
 'procedure-preview':{task:'',project:'',profile:'',seat:'',conditions:''},'procedure-review':{id:'',decision:'retain-for-manual-review',reason:''},
 recommend:{task:'',candidates:[],max_activations:4,preference:'ordered'}};$('optimization-json').value=JSON.stringify(templates[action],null,2);}
$('strategy-load-request').onclick=()=>guard(async()=>{$('optimization-action').value='recommend';clearOptimization();$('optimization-json').value=JSON.stringify(strategyRequest(),null,2);$('optimization-controls').open=true;$('optimization-json').focus();});
$('optimization-action').onchange=optimizationTemplate;$('optimization-template').onclick=optimizationTemplate;$('optimization-json').oninput=clearOptimization;
$('optimization-run').onclick=()=>guard(async()=>{clearOptimization();const action=$('optimization-action').value,raw=$('optimization-json').value,args=JSON.parse(raw);if(Object.hasOwn(args,'approval'))throw Error('Use the separate exact-preview approval control.');const epoch=optimizationEpoch,data=await api(action,args);if(epoch!==optimizationEpoch||action!==$('optimization-action').value||raw!==$('optimization-json').value)return;showJSON('optimization-result',data);if((action==='calibration-preview' && data.registered===false) || data.preview&&data.saved===false&&['policy-promote','policy-rollback','procedure-preview','procedure-review','strategy-comparison'].includes(action)){optimizationPreview={action,raw,args,id:data.id};$('optimization-approve').disabled=false;}else if(data.kind)await loadRegistry();say('Optimization operation returned. No run started.');});
$('optimization-approve').onclick=()=>guard(async()=>{const pending=optimizationPreview;if(!pending||pending.action!==$('optimization-action').value||pending.raw!==$('optimization-json').value)throw Error('Request changed; preview again.');if(!confirm(`Approve the exact recommendation/procedure record ${pending.id}? No run or profile default is changed.`))return;clearOptimization();const epoch=optimizationEpoch;const data=await api(pending.action==='procedure-preview'?'procedure-register':pending.action==='calibration-preview'?'calibration-register':pending.action,pending.action==='procedure-preview'?{spec:pending.args,approval:pending.id}:{...pending.args,approval:pending.id});if(epoch===optimizationEpoch)showJSON('optimization-result',data);await loadRegistry();say('Reviewed record saved. No run started or profile default changed.');});
guard(async()=>{await ApolloProjects.init(()=>busy?'Wait for the current research operation.':'');await loadRegistry();variantFields();recordTemplate();clearResult();say('Registry ready.',{routine:true});});
})();
