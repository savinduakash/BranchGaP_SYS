const assessmentIndustries = {grocery:'Groceries',pharmacy:'Pharmacy',cafe:'Food service',retail:'Retail',
  healthcare:'Healthcare',education:'Education',warehouse:'Distribution',industrial:'Industrial',
  tourism:'Tourism',vehicle:'Vehicle services',custom:'Custom'};
const assessmentPath = (study, suffix='') => '/studies/' + encodeURIComponent(study.id) + '/assessment' + suffix;
const assessmentCandidate = (study, id) => [...study.sites,...(study.areas||[])].find(site=>site.id===id);
const assessmentDate = value => value ? new Date(value).toISOString() : null;
const assessmentOption = (value,label,selected=false) => `<option value="${esc(value)}" ${selected?'selected':''}>${esc(label)}</option>`;
const assessmentNumber = value => value === '' || value == null ? null : Number(value);

function applicableAssessmentCriteria(profile, isZone) {
  return profile.criteria.filter(criterion => !isZone || criterion.scope !== 'property');
}

function assessmentMetricEntries(profile, result) {
  const entries = Object.entries(result.metrics);
  if (!profile || result.kind !== 'area') return entries;
  const applicable = new Set(applicableAssessmentCriteria(profile, true).map(criterion => criterion.id));
  return entries.filter(([id]) => applicable.has(id));
}

function assessmentPanel(study) {
  const profile = study.assessment_profile;
  const controls = `<div class="toolbar">${button('Assessment profile','assessment-profile')}
    ${profile?button('Revise profile weights','assessment-weights')+button('Browse saved inventory','assessment-inventory'):''}</div>`;
  if (!profile) return controls;
  const results = study.run?.results || [];
  return controls + gnCard('Versioned industry assessment', `
    <p>${esc(profile.label)} · ${esc(profile.id)} · Minimum qualified coverage ${profile.minimum_coverage}%</p>
    <p>${esc(profile.rationale)}</p>
    <p>${Object.entries(profile.weights).map(([key,w])=>esc(profile.categories[key])+' '+w+'%').join(' · ')}</p>
    ${study.run? `<p>${esc(study.run.ranking)}</p>
      <p>${study.run.sensitivity.length?'Sensitivity scenarios: '+study.run.sensitivity.length:'Sensitivity needs comparable eligible candidates.'}</p>
      ${study.mode==='DISCOVERY_NO_SITE'&&!study.run.eligible_properties.length?
        '<p class="notice">No suitable available property was identified among the assessed inventory candidates.</p>':''}`:''}
    ${results.map(result=>assessmentResult(profile,result)).join('')}`);
}

function assessmentResult(profile, result) {
  const geographic = result.geographic_evidence;
  return `<details><summary>${esc(result.label)} · ${esc(result.disposition)} · ${result.coverage}% qualified coverage</summary>
    <p>Suitability ${result.score ?? 'Unavailable'}${result.rank?' · Rank '+result.rank:''}</p>
    ${geographic?`<p>Observed competitors ${geographic.observed_competitors ?? 'Unavailable'} · ${esc(geographic.coverage)}
      ${geographic.radius_m?' · '+geographic.radius_m+' m radial catchment':''}</p>
      ${geographic.sources.map(([source,at])=>`<small>${esc(source)} · ${date(at)}</small>`).join('')}`:''}
    <div class="tablewrap"><table><thead><tr><th>Category</th><th>Weight</th><th>Covered weight</th><th>Score</th></tr></thead>
    <tbody>${Object.entries(result.categories).map(([k,c])=>`<tr><td>${esc(profile.categories[k])}</td>
      <td>${c.weight}%</td><td>${c.covered_weight}%</td><td>${c.score ?? 'Unavailable'}</td></tr>`).join('')}</tbody></table></div>
    <details><summary>Indicator evidence status</summary>${assessmentMetricEntries(profile, result).map(([k,m])=>
      `<p>${esc(k.replaceAll('_',' '))} · ${esc(m.evidence_state||m.verification)}
      ${m.mapped_observation!=null?' · '+esc(JSON.stringify(m.mapped_observation)):''}
      ${m.qualification_note?'<small>'+esc(m.qualification_note)+'</small>':''}</p>`).join('')}</details>
    <ul>${Object.values(result.constraints).map(g=>`<li>${esc(g.label)} · ${esc(g.status.replaceAll('_',' '))}
      ${g.reason?' · '+esc(g.reason):''}${g.observed_at?' · '+date(g.observed_at):''}</li>`).join('')}</ul>
    ${result.financial?`<p>Monthly cost ${result.financial.monthly_cost_lkr ?? 'Unavailable'} LKR · Lease upfront
      ${result.financial.lease_upfront_lkr ?? 'Unavailable'} LKR · Acquisition upfront
      ${result.financial.acquisition_upfront_lkr ?? 'Unavailable'} LKR${result.financial.current?'':' · Historical quote, refresh before using'}</p>`:''}
    </details>`;
}

async function chooseAssessmentProfile(study) {
  const profiles = await api('/assessment/profiles');
  modal('Choose assessment profile','Selecting a profile invalidates the current sign-off. Evidence needs review against the selected version.',
    `<label>Industry profile<select name="profile_id">${assessmentOption('','Existing scoring profile',!study.assessment_profile)}
      ${profiles.map(p=>assessmentOption(p.id,p.label+(p.parent?' · revised':' · default'),p.id===study.assessment_profile?.id)).join('')}
      </select></label>`,
    async f=>{await api(assessmentPath(study,'/profile'),'PUT',{profile_id:f.get('profile_id')||null});});
}

function reviseAssessmentProfile(study) {
  const profile = study.assessment_profile;
  const fields = Object.entries(profile.weights).map(([key,w])=>
    `<label>${esc(profile.categories[key])} (%)<input type="number" name="weight-${key}" value="${w}" required min="0" max="100"></label>`).join('');
  modal('Revise assessment profile','Save a new version with a documented reason. Weights must total 100%.',
    `<label>Version label<input name="label" required maxlength="1000" value="${esc(profile.label)}"></label>` +
    '<label>Reason for the changes<textarea name="rationale" minlength="10" required></textarea></label>' + fields,
    async f=>{
      const weights = Object.fromEntries(Object.keys(profile.weights).map(key=>[key,Number(f.get('weight-'+key))]));
      const next = await api('/assessment/profiles','POST',{parent:profile.id,label:f.get('label'),rationale:f.get('rationale'),weights});
      await api(assessmentPath(study,'/profile'),'PUT',{profile_id:next.id});
    },'Save version and select');
}

function recordAssessmentEvidence(study, id) {
  const site = assessmentCandidate(study,id);
  const criteria = applicableAssessmentCriteria(study.assessment_profile, Boolean(site.geometry));
  const fields = `<label>Indicator<select name="indicator_id">${criteria.map(c=>assessmentOption(c.id,c.label)).join('')}
    </select></label><p id="indicator-guidance"></p>` +
    input('Raw observation and units','value','text','required maxlength="1000"') +
    input('Source reference','source','text','required maxlength="1000"') +
    input('Observation date and time','observed_at','datetime-local','required') +
    input('Suitability score (0–100)','score','number','min="0" max="100" step="any"') +
    '<label>Comparable rubric and justification<textarea name="rule" required minlength="8"></textarea></label>' +
    input('Reviewer','reviewer','text','maxlength="1000"') +
    (study.assessment_profile.industry==='pharmacy' && (study.external_geodata?.[id] || study.external_geodata?.[site.inventory_id])?
      '<details><summary>Use reviewed geographic context with independent field evidence</summary><label><input type="checkbox" name="use_geographic"> Reference the matching reviewed screen</label><label>Independent field findings<textarea name="field_findings" minlength="15"></textarea></label><label>Survey scope and completeness limitations<textarea name="source_scope_review" minlength="15"></textarea></label><p>Anchored ratings: 0 unacceptable, 25 major deficiencies, 50 mixed, 75 suitable with minor gaps, 100 fully meets the documented indicator requirements. Explain the rating in the rubric field.</p></details>':'') +
    '<label><input type="checkbox" name="reviewed"> I reviewed the source and rubric</label>';
  modal('Record indicator evidence','Use a dated source. Population and household context carries no score.',fields,async f=>{
    const data=Object.fromEntries(f);
    const {use_geographic,field_findings,source_scope_review,...observation}=data;
    const rubric={competitive_gap:'pharmacy-competition-v1',road_access:'pharmacy-road-access-v1',pedestrian_transit:'pharmacy-transit-v1'};
    const entry=study.external_geodata?.[id] || study.external_geodata?.[site.inventory_id];
    if(use_geographic && !rubric[data.indicator_id]) throw Error('Choose competition, road access or pedestrian/transit access.');
    await api(assessmentPath(study,'/'+encodeURIComponent(id)+'/evidence'),'POST',{
      ...observation,...(use_geographic?{geographic_review_id:entry.id,geographic_rubric:rubric[data.indicator_id],
        field_findings,source_scope_review}:{}),score:assessmentNumber(data.score),reviewer:data.reviewer||null,
      reviewed:f.has('reviewed'),observed_at:assessmentDate(data.observed_at)
    });
  });
  const selector = $('#dialog-form [name=indicator_id]');
  const update = () => {
    const c = criteria.find(entry=>entry.id===selector.value);
    $('#indicator-guidance').textContent = c.required_source + ' · ' + c.unit + ' · Freshness ' + c.max_age_days + ' days';
    const form = $('#dialog-form');
    const prior = site.assessment_observations?.[c.id];
    for (const name of ['value','source','score','rule','reviewer']) form.elements[name].value = prior?.[name] ?? '';
    form.elements.observed_at.value = prior?.observed_at ? localInputDate(prior.observed_at) : '';
    form.elements.reviewed.checked = prior?.profile_id===study.assessment_profile.id && prior?.reviewed===true;
    form.elements.score.disabled = !c.category;
  };
  selector.onchange=update;
  update();
}

function reviewAssessmentGate(study, id) {
  const site = assessmentCandidate(study,id);
  const gates = Object.values(study.assessment_profile.constraints).filter(g=>!site.geometry||g.scope!=='property');
  modal('Review assessment constraint','Review individual conditions. Pass, fail and permitted waivers require dated findings.',
    `<label>Condition<select name="gate">${gates.map(g=>assessmentOption(g.id,g.label)).join('')}</select></label>
    <label>Status<select name="status"></select></label>` +
    input('Finding and source','evidence','text','maxlength="1000"') +
    input('Observed date and time','observed_at','datetime-local') + input('Reviewer','reviewer'),
    async f=>{
      await api(assessmentPath(study,'/'+encodeURIComponent(id)+'/gates'),'PUT',{
        [f.get('gate')]:{status:f.get('status'),evidence:f.get('evidence')||null,
          observed_at:assessmentDate(f.get('observed_at')),reviewer:f.get('reviewer')||null}
      });
    });
  const form=$('#dialog-form');
  const update=()=>{
    const gate=gates.find(g=>g.id===form.elements.gate.value);
    const prior=site.assessment_gates?.[gate.id];
    const statuses={unresolved:'Unresolved',pass:'Passed',fail:'Failed',...(gate.waivable?{not_applicable:'Not applicable'}:{})};
    form.elements.status.innerHTML=Object.entries(statuses).map(([k,v])=>assessmentOption(k,v,k===prior?.status)).join('');
    for (const key of ['evidence','reviewer']) form.elements[key].value=prior?.[key]||'';
    form.elements.observed_at.value=prior?.observed_at?localInputDate(prior.observed_at):'';
  };
  form.elements.gate.onchange=update;
  update();
}

function assessmentFinances(study,id) {
  const values = assessmentCandidate(study,id).assessment_financial || {};
  const fields = {monthly_rent:'Monthly rent (LKR)',monthly_operating:'Monthly operating costs (LKR)',
    deposit:'Refundable deposit (LKR)',setup:'Upfront setup (LKR)',purchase_price:'Purchase price (LKR)',
    measured_area_m2:'Measured required floor or land area (m²)'};
  modal('Record property costs and terms','Enter zero only when a source confirms zero. Totals with missing inputs remain unavailable.',
    `<label>Actual transaction<select name="transaction">${assessmentOption('','Unresolved')}
      ${[['rent','Rent'],['buy','Purchase'],['land','Development land']].map(([v,label])=>assessmentOption(v,label,v===values.transaction)).join('')}</select></label>` +
    Object.entries(fields).map(([key,label])=>input(label,key,'number',`min="0" step="any" value="${values[key]??''}"`)).join('') +
    input('Dated source reference','source','text',`required value="${esc(values.source||'')}"`) +
    input('Observed date and time','observed_at','datetime-local',`required value="${values.observed_at?localInputDate(values.observed_at):''}"`),
    async f=>{
      const body=Object.fromEntries(Object.keys(fields).map(k=>[k,assessmentNumber(f.get(k))]));
      await api(assessmentPath(study,'/'+encodeURIComponent(id)+'/financial'),'PUT',{
        ...body,transaction:f.get('transaction')||null,source:f.get('source'),observed_at:assessmentDate(f.get('observed_at'))
      });
    });
}

async function assessmentInventory(study) {
  const checks={market_area:'Within search area',use_budget:'Meets stated budget',minimum_area:'Meets measured area requirement',
    industry_fit:'Advertised for this industry',reviewing:'Has study review',access:'Reviewed road access',
    parking:'Reviewed parking',utilities:'Reviewed utilities',planning:'Reviewed planning'};
  $('#modal-body').innerHTML=`<h2>Study inventory</h2><form id="assessment-inventory-filter">
    ${input('District, town or listing','locality')}
    <label>Transaction<select name="transaction"><option value="">All</option><option value="rent">Rent</option>
    <option value="buy">Sale</option><option value="land">Development land</option></select></label>
    ${input('Availability checked since','availability_since','datetime-local')}
    ${Object.entries(checks).map(([key,label])=>`<label><input type="checkbox" name="${key}" ${key==='market_area'?'checked':''}> ${label}</label>`).join('')}
    <button class="btn" type="submit">Filter inventory</button></form><div id="assessment-inventory-results"></div>`;
  const form=$('#assessment-inventory-filter');
  const output=$('#assessment-inventory-results');
  $('#modal').showModal();
  let request=0;
  const load=async()=>{
    const ticket=++request;
    const data=new FormData(form);
    const params=new URLSearchParams({market_area:String(data.has('market_area'))});
    for (const name of Object.keys(checks).filter(k=>k!=='market_area')) if (data.has(name)) params.set(name,'true');
    for (const name of ['transaction','locality','availability_since']) if (data.get(name)) {
      params.set(name,name==='availability_since'?assessmentDate(data.get(name)):data.get(name));
    }
    try {
      const groups=await api(assessmentPath(study,'/inventory?'+params));
      if (ticket!==request || !output.isConnected) return;
      const labels={confirmed:'Currently confirmed available',unverified:'Unverified leads',expired:'Expired confirmations',unavailable:'Unavailable'};
      const listings=Object.values(groups).flat();
      output.innerHTML=Object.entries(groups).map(([group,items])=>`<h3>${labels[group]}</h3>${items.map(item=>
        `<p>${esc(item.label)} · ${esc(item.transaction)} · ${esc(item.town||item.district||'')}
        <small>${item.transaction==='rent'?'Monthly rent '+(item.rent??'Unavailable'):'Asking price '+(item.asking_price??'Unavailable')}
        · Floor area ${item.floor_area??'Unavailable'} m² · Land area ${item.land_area??'Unavailable'} m²</small>
        <small>Checked ${date(item.verified_at)} · Review ${item.study_review?'recorded':'pending'}
        · ${Object.entries(item.eligibility).map(([k,v])=>esc(k+': '+v)).join(' · ')}</small>
        ${item.linked?'Already linked':`<button class="btn small" data-inventory-index="${listings.indexOf(item)}">Link for assessment</button>`}</p>`).join('')||'<p>No matching saved leads.</p>'}`).join('');
      output.querySelectorAll('[data-inventory-index]').forEach(b=>b.onclick=async()=>{
        b.disabled=true;
        try {
          await api(assessmentPath(study,'/inventory'),'POST',{property_id:listings[Number(b.dataset.inventoryIndex)].id});
          $('#modal').close();
          await refresh();
        } catch (error) {toast(error.message);b.disabled=false;}
      });
    } catch (error) {output.textContent=error.message;}
  };
  form.onsubmit=e=>{e.preventDefault();load();};
  await load();
}

function assessmentSignoff(study) {
  modal('Analyst sign-off','Review blocking conditions, evidence gaps and alternatives before publishing.',
    input('Analyst','analyst','text','required maxlength="150"') +
    '<label>Recommendation and reasons<textarea name="recommendation" required minlength="10" maxlength="2000"></textarea></label>',
    async form=>{await api('/studies/'+encodeURIComponent(study.id)+'/review','POST',Object.fromEntries(form));},
    'Approve assessment');
}

async function openSuggestedScores(study, candidateId, calculate) {
  const path = '/studies/' + encodeURIComponent(study.id) + '/candidates/' +
    encodeURIComponent(candidateId) + '/score-proposals';
  if (calculate) await api(path, 'POST');
  const history = await api(path);
  const newest = history.at(-1);
  if (!newest) return toast('Calculate suggested scores to create the first measurement snapshot.');
  const renderRun = run => `<details class="score-run" ${run === newest ? 'open' : ''}>
    <summary>${esc(new Date(run.computed_at).toLocaleString())} ·
      ${run.stale ? 'Stale · Recalculate' : 'Current inputs'}</summary>
    <details class="score-disclosure"><summary>Run scope and limitations</summary>
      <p>${esc(run.version)} · ${run.scope.geometry_type === 'Polygon' ? 'Zone polygon' : esc(run.scope.radius_m) + ' m catchment'} ·
        Reference point ${esc(run.scope.reference_point.slice().reverse().join(', '))}</p>
      <p>Input hash <code>${esc(run.input_hash)}</code></p>
      <ul>${run.limitations.map(item => `<li>${esc(item)}</li>`).join('')}</ul>
    </details>
    <div class="score-indicators">${run.rows.map(row => {
      const review = run.reviews.filter(event => event.indicator === row.indicator).at(-1);
      const reviewStatus = run.stale ? 'STALE' : review?.status || row.status;
      const canAct = run === newest && !run.stale;
      const canReview = canAct && row.proposed_score != null && !['APPROVED','REJECTED'].includes(review?.status);
      return `<article class="score-indicator">
        <details ${run === newest && row.metrics.length ? 'open' : ''}>
          <summary>
            <span class="score-indicator-name">${esc(row.label)}
              <small>${esc(row.quality)} · ${esc(reviewStatus.toLowerCase().replaceAll('_',' '))}</small>
            </span>
            <span class="score-value"><small>Proposed score</small><strong>${esc(row.proposed_score ?? 'N/A')}</strong></span>
          </summary>
          <div class="score-indicator-body">
            <p>${esc(row.reason)}</p>
            ${row.metrics.length ? `<dl class="score-measurements">${row.metrics.map(metric => `
              <div><dt>${esc(metric.id.replaceAll('_',' '))}</dt>
                <dd><strong>${esc(typeof metric.value === 'object' ? JSON.stringify(metric.value) : metric.value)} ${esc(metric.unit)}</strong>
                  ${metric.feature ? ` · ${esc(metric.feature)}` : ''}
                  <small>${esc(metric.method)}</small></dd></div>`).join('')}</dl>` : ''}
            ${row.sources.length ? `<details class="score-disclosure"><summary>View sources (${row.sources.length})</summary>
              ${row.sources.map(source => `<div class="score-source">
                <p>${esc(source.source)}</p>
                <small>${date(source.retrieved_at)} · ${esc(source.verification || 'Unknown')}</small>
                <small>Source ID ${esc(source.id)}</small>
                ${source.coverage ? `<small>${esc(source.coverage)}</small>` : ''}
              </div>`).join('')}</details>` : ''}
            ${row.rubric ? `<details class="score-disclosure"><summary>View rubric</summary><pre>${esc(JSON.stringify(row.rubric, null, 2))}</pre></details>` : ''}
            ${review ? `<p class="source-detail">${esc(review.reviewer)} · ${date(review.reviewed_at)} · ${esc(review.justification)}</p>` : ''}
          </div>
        </details>
        ${canAct ? `<div class="score-actions"><button class="btn small" type="button"
          data-request-score-evidence="${esc(row.indicator)}">Request evidence</button>
          ${canReview ? `<button class="btn small" type="button" data-request-score-evidence="${esc(row.indicator)}"
            data-review-score="true">Review proposal</button>` : ''}</div>` : ''}
      </article>`;
    }).join('')}</div></details>`;
  const dialog = $('#modal');
  $('#modal-body').innerHTML = `<div class="suggested-scores">
    <header class="score-heading"><h2 id="suggested-scores-title">Suggested scores</h2></header>
    <div class="score-scroll" role="region" aria-label="Score runs and indicators" tabindex="0">
      ${history.slice().reverse().map(renderRun).join('')}
    </div>
    <footer class="score-footer"><button type="button" class="btn" id="close-score-history">Close</button></footer>
  </div>`;
  dialog.setAttribute('aria-labelledby', 'suggested-scores-title');
  dialog.addEventListener('close', () => {
    if (dialog.getAttribute('aria-labelledby') === 'suggested-scores-title') dialog.removeAttribute('aria-labelledby');
  }, {once:true});
  $('#close-score-history').onclick = () => dialog.close();
  for (const control of dialog.querySelectorAll('[data-request-score-evidence]')) {
    control.onclick = () => {
      const indicator = control.dataset.requestScoreEvidence;
      dialog.removeAttribute('aria-labelledby');
      dialog.close();
      const review = control.dataset.reviewScore;
      modal(review ? 'Review proposal' : 'Request evidence',
        review ? 'Review the measurement, source and calculation before recording your decision.' :
          'Describe the additional evidence needed for this indicator.', 
        (review ? select('Decision','decision',[['approve','Approve'],['reject','Reject']]) : '') +
        input('Reviewer', 'reviewer', 'text', 'required minlength="2" maxlength="200"') +
        '<label>Justification<textarea name="justification" required minlength="8" maxlength="1000"></textarea></label>',
        async form => {
          await api(path + '/' + encodeURIComponent(newest.id) + '/review', 'POST',
            {indicator, decision:'request_evidence', ...Object.fromEntries(form)});
          toast(review ? 'Proposal decision recorded' : 'Evidence request recorded');
        }, review ? 'Record decision' : 'Record evidence request');
    };
  }
  dialog.showModal();
}
