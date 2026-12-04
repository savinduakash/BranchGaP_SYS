function populationView() {
  return heading('Population Intelligence', 'GN boundaries, census linkage review, and evidence coverage.') +
    '<div id="population-workspace" aria-live="polite"><p>Loading datasets…</p></div>';
}

const gnOptions = (records, value, label) => records.map(record =>
  `<option value="${esc(value(record))}">${esc(label(record))}</option>`).join('');

function gnCard(title, content) {
  return `<section class="card"><div class="cardhead"><h2>${title}</h2></div><div class="cardbody">${content}</div></section>`;
}

async function gnEncode(file) {
  if (file.size > 3500000) throw Error('File exceeds 3.5 MB.');
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = '';
  for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i+8192));
  return btoa(binary);
}

function gnUpload() {
  modal('Import GN boundaries', 'Upload Polygon or MultiPolygon GeoJSON in longitude and latitude. A boundary import confers no census linkage verification.',
    '<label>GeoJSON file<input name="file" type="file" accept=".geojson,.json" required></label>' +
    input('Boundary source', 'source', 'text', 'required maxlength="300"') +
    input('License or permission', 'license', 'text', 'required maxlength="300"') +
    input('Retrieved at', 'retrieved_at', 'datetime-local', 'required'),
    async form => {
      const file = form.get('file');
      await api('/gn/boundaries', 'POST', {
        filename:file.name, source:form.get('source'), license:form.get('license'),
        retrieved_at:new Date(form.get('retrieved_at')).toISOString(), raw_base64:await gnEncode(file)
      });
      toast('Boundary dataset imported');
    }, 'Import boundaries');
}

async function loadPopulation(root) {
  try {
    const [datasets, saved] = await Promise.all([api('/gn/datasets'), api('/gn/catchments')]);
    if (!root.isConnected) return;
    const datasetOptions = gnOptions(datasets.boundaries, d=>d.version, d=>d.filename);
    const censusOptions = gnOptions(datasets.census, d=>d.import_version, d=>d.import_version);
    const targets = state.properties.filter(p=>p.coordinates).map(p=>({...p, study_id:null}));
    for (const study of state.studies) {
      targets.push(...study.sites.filter(site=>site.coordinates).map(site=>({...site, study_id:study.id})));
    }
    root.innerHTML = gnCard('Datasets', `
      <button class="btn primary" id="gn-upload">Import GN polygons</button>
      <ul>${datasets.boundaries.map(d=>`<li><strong>${esc(d.filename)}</strong> · ${d.feature_count} features · ${esc(d.version)}
        <small>${esc(d.source)} · ${esc(d.license)} · ${esc(d.crs)} · Imported ${date(d.imported_at)}</small>
        <small>SHA-256 ${esc(d.checksum)}</small></li>`).join('')}</ul>
      <ul>${datasets.census.map(d=>`<li><strong>Census ${esc(d.import_version)}</strong> · ${d.row_count} records · ${d.first_year}
        <small>${esc(d.filename)} · SHA-256 ${esc(d.sha256)}</small></li>`).join('')}</ul>`) +
      gnCard('Authoritative boundary verification', '<div id="gn-authority"></div>') +
      gnCard('District verification priorities', '<div id="gn-priority"></div>') +
      gnCard('Analysis inputs', `<div class="twocol"><label>Boundary version<select id="gn-boundary">${datasetOptions}</select></label>
        <label>Census version<select id="gn-census">${censusOptions}</select></label></div>`) +
      gnCard('GN linkage review', `<p>Verify a link only with an authoritative boundary-to-census code reference.</p>
        <div class="toolbar"><button class="btn" id="gn-propose">Propose matches</button>
        <label>Status<select id="gn-status"><option value="">All</option>
          ${gnOptions(['verified','candidate','ambiguous','unmatched','rejected'], s=>s, s=>s)}</select></label></div>
        <div id="gn-matches"></div>`) +
      gnCard('Catchment calculation', `<form id="gn-calculate">
        <label>Property or candidate site<select name="target" required><option value="">Choose a site</option>
          ${gnOptions(targets.map((target, index)=>({target,index})), x=>String(x.index),
            x=>x.target.label + (x.target.study_id ? ' · Candidate site' : ' · Saved property'))}</select></label>
        <label>Radius<select name="radius"><option value="500">500 m</option>
          <option value="1000">1 km</option><option value="3000">3 km</option></select></label>
        <label><input type="checkbox" name="provisional"> Include development-only candidate estimate</label>
        <button class="btn primary" type="submit">Calculate population</button></form>
        <label>Saved calculations<select id="gn-saved"><option value="">Choose a calculation</option>
        ${gnOptions(saved, r=>r.id, r=>`${r.label} · ${r.radius_m} m · ${date(r.calculated_at)}`)}</select></label>
        <div id="gn-result"></div>`) + '<div id="gn-map" class="map" hidden></div>';
    root.querySelector('#gn-upload').onclick = gnUpload;
    gnAuthority(root.querySelector('#gn-authority'), datasets);
    gnPriority(root.querySelector('#gn-priority'), datasets).catch(error=>toast(error.message));
    const versions = () => ({
      boundary_version:root.querySelector('#gn-boundary').value,
      census_version:root.querySelector('#gn-census').value
    });
    let offset = 0;
    let requestNumber = 0;
    const refreshMatches = async () => {
      const current = ++requestNumber;
      const selectedVersions = versions();
      if (!Object.values(selectedVersions).every(Boolean)) {
        root.querySelector('#gn-matches').textContent = 'Import boundary and census datasets to start review.';
        return;
      }
      const official = datasets.authoritative?.find(d=>d.version===selectedVersions.boundary_version);
      if (official && official.census_version!==selectedVersions.census_version) {
        root.querySelector('#gn-matches').textContent = 'Select census version ' + official.census_version + '.';
        return;
      }
      const query = new URLSearchParams({...selectedVersions, offset, status:root.querySelector('#gn-status').value});
      const data = await api('/gn/matches?' + query);
      if (current !== requestNumber || !root.isConnected) return;
      const list = root.querySelector('#gn-matches');
      list.innerHTML = `<div class="tablewrap"><table><thead><tr><th>Boundary</th><th>Census link</th><th>Status</th><th>Review</th></tr></thead>
        <tbody>${data.items.map((r,i)=>`<tr><td>${esc(r.gn_name || r.boundary_id)}<small>${esc(r.ds_name)}</small></td>
        <td>${r.census_names ? esc(r.census_names.gn_name + ' · ' + r.census_names.ds_name) : 'Unlinked'}
          <small>${esc(r.match ? [r.match.district_code,r.match.ds_code,r.match.gn_code].filter(Boolean).join(' / ') : '')}</small></td>
        <td>${esc(r.status)}</td><td>${official ? '' : `<button class="btn small" data-gn-decision="${i}">Review</button>`}
          <button class="btn small" data-gn-preview="${i}">Map</button></td></tr>`).join('')}</tbody></table></div>
        <div class="toolbar"><button class="btn small" id="gn-prev" ${offset?'':'disabled'}>Previous</button>
        <span>${data.total ? offset+1 : 0}–${offset+data.items.length} of ${data.total}</span>
        <button class="btn small" id="gn-next" ${offset+data.items.length<data.total?'':'disabled'}>Next</button></div>`;
      list.querySelector('#gn-prev').onclick = () => {offset-=20; refreshMatches().catch(e=>toast(e.message));};
      list.querySelector('#gn-next').onclick = () => {offset+=20; refreshMatches().catch(e=>toast(e.message));};
      for (const b of list.querySelectorAll('[data-gn-decision]')) b.onclick = () =>
        gnDecision(selectedVersions, data.items[Number(b.dataset.gnDecision)]).catch(e=>toast(e.message));
      for (const b of list.querySelectorAll('[data-gn-preview]')) b.onclick = async () => {
        try {
          const r = data.items[Number(b.dataset.gnPreview)];
          const feature = await gnFeature(selectedVersions.boundary_version, r.boundary_id);
          gnMap(root, null, [feature]);
        } catch(e) { toast(e.message); }
      };
    };
    for (const selector of ['#gn-boundary','#gn-census','#gn-status']) {
      root.querySelector(selector).onchange = () => {offset=0; refreshMatches().catch(e=>toast(e.message));};
    }
    root.querySelector('#gn-propose').onclick = async e => {
      e.target.disabled = true;
      try {
        const counts = await api('/gn/matches/propose', 'POST', versions());
        toast(Object.entries(counts).map(([name,count])=>count+' '+name).join(' · '));
        await refreshMatches();
      } catch(error) { toast(error.message); }
      finally {e.target.disabled = false;}
    };
    root.querySelector('#gn-calculate').onsubmit = async e => {
      e.preventDefault();
      const form = new FormData(e.target);
      const target = targets[Number(form.get('target'))];
      if (!target || !form.get('target')) return;
      e.submitter.disabled = true;
      try {
        const result = await api('/gn/catchments', 'POST', {...versions(), target_id:target.id,
          study_id:target.study_id, radius:Number(form.get('radius')), include_candidates:form.has('provisional')});
        const select = root.querySelector('#gn-saved');
        select.add(new Option(result.target.label + ' · ' + result.radius_m + ' m', result.id));
        select.value = result.id;
        await gnResult(root, result);
      } catch(error) { toast(error.message); }
      finally {e.submitter.disabled = false;}
    };
    root.querySelector('#gn-saved').onchange = async e => {
      try {
        if (e.target.value) await gnResult(root, await api('/gn/catchments/' + encodeURIComponent(e.target.value)));
      } catch(error) { toast(error.message); }
    };
    await refreshMatches();
  } catch(error) { root.textContent = error.message; }
}

async function gnDecision(versions, row) {
  const history = await api('/gn/matches/history?' + new URLSearchParams({...versions,boundary_id:row.boundary_id}));
  const match = row.match || {};
  const key = ['district_code','ds_code','gn_code'];
  modal('Review GN link', row.gn_name + ' · ' + row.ds_name,
    `<p>Current status: ${esc(row.status)}</p><p>Proposed census keys: ${esc(JSON.parse(match.alternatives || '[]').map(k=>k.join(' / ')).join(', ') || 'None')}</p>
    <label>Decision<select name="status">${['candidate','verified','rejected','unmatched','ambiguous'].map(s=>
      `<option ${s===row.status?'selected':''}>${s}</option>`).join('')}</select></label>
    ${key.map((k,i)=>`<label>${['District','DS','GN'][i]} code<input name="${k}" value="${esc(match[k]||'')}" maxlength="300"></label>`).join('')}
    ${input('Reviewer', 'reviewer', 'text', 'required maxlength="300"')}
    ${input('Evidence source', 'source', 'text', 'required maxlength="300"')}
    <label>Supporting evidence<textarea name="evidence" required minlength="10" maxlength="2000"></textarea></label>
    <label><input type="checkbox" name="authority"> I checked an authoritative boundary-to-census code reference</label>
    <label>Reviewed duplicate-key exception, if applicable<textarea name="exception_reason" maxlength="2000"></textarea></label>
    <details><summary>Decision history</summary>${history.map(h=>
      `<p>${esc(h.status)} · ${esc(h.reviewer || h.method)} · ${date(h.recorded_at)}<br>
      ${esc(h.source)} ${esc(h.evidence || '')}</p>`).join('')}</details>`,
    async form => {
      const codes = key.map(k=>form.get(k).trim());
      if (codes.some(Boolean) && !codes.every(Boolean)) throw Error('Enter all three census codes or leave them blank.');
      await api('/gn/matches/review', 'POST', {...versions, boundary_id:row.boundary_id,
        status:form.get('status'), key:codes.every(Boolean)?codes:null, reviewer:form.get('reviewer'),
        source:form.get('source'), evidence:form.get('evidence'), authoritative_code_evidence:form.has('authority'),
        exception_reason:form.get('exception_reason').trim() || null, expected_revision:match.revision ?? 0});
      toast('GN linkage decision recorded');
    }, 'Save decision');
}

function gnFeature(version, id) {
  return api('/gn/boundaries/' + encodeURIComponent(version) + '/feature?' + new URLSearchParams({identifier:id}));
}

function gnMap(root, run, features) {
  if (!root.isConnected) return;
  if (workspaceMap) workspaceMap.remove();
  const container = root.querySelector('#gn-map');
  container.hidden = false;
  workspaceMap = L.map(container, {scrollWheelZoom:false});
  const layer = L.featureGroup().addTo(workspaceMap);
  for (const feature of features) {
    L.geoJSON(feature, {style:{color:'#a76a17', weight:2, fillOpacity:0.15}}).addTo(layer);
  }
  if (run) {
    L.geoJSON(run.catchment_geometry, {style:{color:'#17644c', weight:2, fillOpacity:0.12}}).addTo(layer);
    L.circleMarker([...run.target.coordinates].reverse(), {radius:5,color:'#17644c'}).addTo(layer);
  }
  workspaceMap.fitBounds(layer.getBounds(), {padding:[20,20]});
  if (!run) container.scrollIntoView({block:'nearest'});
}

async function gnResult(root, run) {
  if (!root.isConnected) return;
  const percent = n => (n*100).toFixed(1) + '%';
  const number = n => n==null ? 'Unavailable' : Math.round(n).toLocaleString();
  const location = root.querySelector('#gn-result');
  location.innerHTML = `<h3>${esc(run.target.label)} · ${run.radius_m} m</h3>
    <p>${esc(run.method)} · ${esc(run.calculation_version)} · Census ${esc(run.census_years.join(', '))} · ${esc(run.census_version)}</p>
    <p>${esc(run.census_publishers.join(' | '))}</p>
    <p>Catchment area ${number(run.catchment_area_m2)} m² · Geographic coverage ${percent(run.geographic_coverage)}
      · Verified population evidence coverage ${percent(run.evidence_coverage)}</p>
    <p>GN-covered area ${number(run.geographic_area_m2)} m² · Verified area ${number(run.verified_area_m2)} m²
      · Candidate area ${number(run.candidate_area_m2)} m² · Unresolved area ${number(run.unresolved_area_m2)} m²
      · Geographic gaps ${number(run.geographic_gap_m2)} m² · Overlap excluded ${number(run.overlap_area_m2)} m²</p>
    <p><strong>${run.complete?'Verified-link estimate':'Verified portion only'}:</strong> ${number(run.verified_estimate)}</p>
    ${run.include_candidates?`<p><strong>Development only · candidate portion:</strong> ${number(run.development_only_candidate_estimate)}</p>`:''}
    ${run.complete?'':'<p class="notice">Incomplete population evidence. No whole-catchment population estimate is available.</p>'}
    <ul>${run.limitations.map(text=>`<li>${esc(text)}</li>`).join('')}</ul>
    <p>${run.approval ? 'Reviewed by '+esc(run.approval.reviewer)+' · '+date(run.approval.reviewed_at) : 'Awaiting analyst review'}</p>
    ${run.approval && run.target.kind!=='fixture'?'<button class="btn" id="gn-attach">Attach to study</button>':''}
    ${run.approval?'':'<button class="btn" id="gn-approve">Review calculation</button>'}
    <div class="tablewrap"><table><thead><tr><th>GN / DS</th><th>Link status</th><th>Intersection area</th><th>Contribution</th></tr></thead>
    <tbody>${run.contributions.map(r=>`<tr><td>${esc(r.gn_name)}<small>${esc(r.ds_name)}</small></td>
      <td>${esc(r.status)}<small>${esc(r.excluded_reason || '')}</small></td><td>${number(r.intersection_area_m2)} m²</td>
      <td>${number(r.population_contribution)}${r.status==='candidate'&&r.population_contribution!=null?' (development only)':''}</td></tr>`).join('')}</tbody>
    </table></div>`;
  const approveButton = location.querySelector('#gn-approve');
  if (approveButton) approveButton.onclick = () => modal('Review population calculation',
    'Approval records your review of the coverage, source versions, and limitations.',
    input('Reviewer', 'reviewer', 'text', 'required maxlength="300"') +
    '<label>Review rationale<textarea name="evidence" required minlength="10" maxlength="2000"></textarea></label>',
    async form => {
      await api('/gn/catchments/' + encodeURIComponent(run.id) + '/approve', 'POST', Object.fromEntries(form));
      toast('Population calculation reviewed. Reopen it under Saved calculations.');
    }, 'Approve review');
  const attachButton = location.querySelector('#gn-attach');
  if (attachButton) attachButton.onclick = () => {
    const studies = run.target.study_id ? state.studies.filter(s=>s.id===run.target.study_id) : state.studies;
    modal('Attach reviewed evidence', 'The study needs a fresh assessment and sign-off before PDF export.',
      `<label>Study<select name="study" required><option value="">Choose a study</option>
      ${gnOptions(studies,s=>s.id,s=>s.title)}</select></label>`,
      async form => {
        await api('/studies/' + encodeURIComponent(form.get('study')) + '/population-evidence', 'POST',
          {calculation_id:run.id});
        toast('Population evidence attached');
      }, 'Attach evidence');
  };
  if (run.contributions.length > 25) {
    const note = document.createElement('p');
    note.textContent = 'The map previews 25 GN boundaries. The table contains the full breakdown.';
    location.append(note);
  }
  const polygons = await Promise.all(run.contributions.slice(0,25).map(r=>gnFeature(run.boundary_version,r.boundary_id)));
  gnMap(root, run, polygons);
}

function gnStudyEvidence(study) {
  const count = Object.keys(study.population_catchments || {}).length;
  if (!count) return '';
  const results = Object.values(study.run?.snapshot?.population_evidence || {});
  return `<div class="cardbody"><h3>Population and catchment evidence</h3>
    ${results.length ? results.map(r=> {
      const coverage = (r.evidence_coverage*100).toFixed(1) + '% verified evidence coverage';
      const estimate = r.complete && r.approval && !r.stale ? Math.round(r.verified_estimate).toLocaleString() : 'Unavailable';
      return `<p>${esc(r.target.label)} · ${r.radius_m} m · ${coverage}
        <br>Whole-catchment estimate: ${estimate} · Census ${esc(r.census_version)}
        ${r.stale?' · GN decisions changed; recalculate':''}
        ${r.include_candidates?' · Candidate figures are available in Population Intelligence for development review':''}</p>`;
    }).join('') : `<p>${count} reviewed calculation(s) attached. Run an assessment to capture evidence in the study snapshot.</p>`}
    <button class="btn small" data-view="population">Open Population Intelligence</button></div>`;
}

function gnScoring(study) {
  const setting = study.population_scoring?.sector===study.sector ? study.population_scoring : null;
  modal('Population context scoring', 'Optional for this industry study. Set an evidence-backed target population range. Every candidate needs complete approved coverage. Population alone cannot establish purchasing demand or sales.',
    `<label><input type="checkbox" name="enabled" ${setting?'checked':''}> Enable population context scoring for ${esc(study.sector)}</label>
    <label>Weight (%)<input type="number" name="weight" min="1" max="20" value="${setting?.weight ?? ''}"></label>
    <label>Minimum population<input type="number" name="minimum" min="0" value="${setting?.minimum ?? ''}"></label>
    <label>Maximum population<input type="number" name="maximum" min="0" value="${setting?.maximum ?? ''}"></label>
    <label>Industry range rationale<textarea name="rationale" maxlength="1000">${esc(setting?.rationale ?? '')}</textarea></label>`,
    async form => {
      let setting;
      if (form.has('enabled')) {
        const fields = ['weight','minimum','maximum'];
        if (fields.some(k=>!form.get(k))) throw Error('Enter the weight and both population limits.');
        setting = Object.fromEntries(fields.map(k=>[k,Number(form.get(k))]));
        setting.rationale = form.get('rationale');
      }
      await api('/studies/' + encodeURIComponent(study.id) + '/population-scoring','PUT',setting);
      toast('Population scoring setting saved');
    }, 'Save setting');
}

function gnAuthority(panel, datasets) {
  const official = datasets.authoritative || [];
  const provisional = datasets.boundaries.filter(b=>!official.some(a=>a.version===b.version));
  panel.innerHTML = `<p>Import publisher-documented polygons with exact census codes, then review the geometry comparison and supporting evidence.</p>
    <div class="toolbar"><button id="gn-official-upload" class="btn" ${provisional.length&&datasets.census.length?'':'disabled'}>Import authoritative source</button>
    ${official.length?`<label>Authoritative release<select id="gn-official-version">
      ${gnOptions(official,a=>a.version,a=>a.release_reference)}</select></label>
      <button id="gn-official-export" class="btn">Export reconciliation JSON</button>`:''}</div>
    <div id="gn-official-queue"></div>`;
  panel.querySelector('#gn-official-upload').onclick = () => modal('Import authoritative GN boundaries',
    'Use the documented census code mapping for this release. Each feature must contain district_code, ds_code and gn_code as exact strings.',
    '<label>GeoJSON file<input name="file" type="file" accept=".geojson,.json" required></label>' +
    input('Publisher','source','text','required maxlength="300"') +
    input('Licence or permission reference','license','text','required maxlength="300"') +
    input('Publisher source URL','source_url','url','required maxlength="1000"') +
    input('Publication release or effective date reference','release_reference','text','required maxlength="300"') +
    input('Retrieved at','retrieved_at','datetime-local','required') +
    `<label>Source lineage and census code mapping<textarea name="provenance" required minlength="10" maxlength="2000"></textarea></label>
    <label>Census version<select name="census_version">${gnOptions(datasets.census,d=>d.import_version,d=>d.import_version)}</select></label>
    <label>Provisional comparison dataset<select name="provisional_version">${gnOptions(provisional,d=>d.version,d=>d.filename)}</select></label>`,
    async form => {
      const {file, retrieved_at, ...metadata} = Object.fromEntries(form);
      await api('/gn/authoritative-boundaries','POST',{...metadata,filename:file.name,
        retrieved_at:new Date(retrieved_at).toISOString(),raw_base64:await gnEncode(file)});
      toast('Imported and queued for verification');
    }, 'Import and reconcile');
  if (!official.length) return;
  const selector = panel.querySelector('#gn-official-version');
  const endpoint = () => '/gn/authoritative-boundaries/' + encodeURIComponent(selector.value);
  const queue = panel.querySelector('#gn-official-queue');
  let offset = 0;
  let request = 0;
  const show = async () => {
    const ticket = ++request;
    const path = endpoint();
    const report = await api(path + '/queue?' + new URLSearchParams({offset}));
    if (ticket!==request || !panel.isConnected) return;
    const release = report.dataset;
    queue.innerHTML = `<p>${esc(release.source)} · ${esc(release.license)} · ${esc(release.census_version)}<br>
      ${esc(release.source_url)} · ${esc(release.provenance)}</p>
      <p>${Object.entries(report.status_counts).map(([name,count])=>count+' '+esc(name)).join(' · ')}</p>
      <div class="tablewrap"><table><thead><tr><th>Official boundary / census codes</th><th>Comparison</th><th>Decision</th></tr></thead>
      <tbody>${report.items.map((item,i)=>`<tr><td>${esc(item.gn_name || item.boundary_id)}<small>${esc(item.ds_name)}
        · ${esc([item.match.district_code,item.match.ds_code,item.match.gn_code].join(' / '))}</small></td>
        <td>${esc(item.comparison.flags.join(', ').replaceAll('_',' ') || 'Aligned')}
        <small>${item.comparison.provisional_polygons.length?'Top IoU: '+
           (100*item.comparison.provisional_polygons[0].iou).toFixed(1)+'%':'No overlapping geometry'}</small></td>
        <td>${esc(item.match.status)} <button class="btn small" data-official-review="${i}">Review</button></td></tr>`).join('')}</tbody></table></div>
      <div class="toolbar"><button id="gn-official-prev" class="btn small" ${offset?'':'disabled'}>Previous</button>
      <span>${offset+1}–${offset+report.items.length} of ${report.total}</span>
      <button id="gn-official-next" class="btn small" ${offset+report.items.length<report.total?'':'disabled'}>Next</button></div>`;
    for (const button of queue.querySelectorAll('[data-official-review]')) {
      button.onclick = () => gnAuthorityReview(path, report.items[Number(button.dataset.officialReview)]);
    }
    queue.querySelector('#gn-official-prev').onclick = () => {offset-=20; show().catch(error=>toast(error.message));};
    queue.querySelector('#gn-official-next').onclick = () => {offset+=20; show().catch(error=>toast(error.message));};
  };
  selector.onchange = () => {offset=0; show().catch(error=>toast(error.message));};
  panel.querySelector('#gn-official-export').onclick = async () => {
    try {
      const report = await api(endpoint() + '/report');
      const url = URL.createObjectURL(new Blob([JSON.stringify(report,null,2)], {type:'application/json'}));
      const link = Object.assign(document.createElement('a'), {href:url, download:'gn-reconciliation.json'});
      link.click();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    } catch (error) { toast(error.message); }
  };
  show().catch(error=>{queue.textContent=error.message;});
}

function gnAuthorityReview(path, item) {
  const flags = item.comparison.flags;
  modal('Review authoritative GN link', item.gn_name || item.boundary_id,
    `<p>Current decision ${esc(item.match.status)} · ${esc(flags.join(', ').replaceAll('_',' ') || 'Aligned')}</p>
    ${item.match.reviewer?`<p>${esc(item.match.reviewer)} · ${date(item.match.reviewed_at)}<br>
      ${esc(item.match.source)} · ${esc(item.match.evidence)}</p>`:''}
    <ul>${item.comparison.provisional_polygons.slice(0,10).map(p=>
      `<li>${esc(p.gn_name || p.boundary_id)} · IoU ${(100*p.iou).toFixed(1)}% · Official area covered ${(100*p.official_coverage).toFixed(1)}%
      · Provisional area covered ${(100*p.provisional_coverage).toFixed(1)}%</li>`).join('')}</ul>
    <label>Decision<select name="decision"><option value="verified">Verify official geometry</option><option value="rejected">Reject</option></select></label>
    ${input('Reviewer','reviewer','text','required maxlength="300"')}
    ${input('Evidence URL','evidence_url','url','required maxlength="1000"')}
    <label>Retained evidence and rationale<textarea name="evidence" required minlength="10" maxlength="2000"></textarea></label>
    <label>Resolution of flagged differences<textarea name="discrepancy_resolution" maxlength="2000"></textarea></label>
    <label><input type="checkbox" name="source_confirmed"> I checked the publisher, licence and census code mapping</label>`,
    async form => {
      const data = Object.fromEntries(form);
      await api(path + '/review?' + new URLSearchParams({boundary_id:item.boundary_id}),'POST',{
        ...data, source_confirmed:form.has('source_confirmed'), expected_revision:item.match.revision,
        discrepancy_resolution:data.discrepancy_resolution.trim() || null
      });
      toast('Authoritative reconciliation decision recorded');
    }, 'Record decision');
}

let priorityMap = null;

function clearPriorityMap() {
  if (priorityMap) {
    priorityMap.remove();
    priorityMap = null;
  }
}

async function gnPriority(panel, datasets) {
  const towns = await api('/gn/priority-zones');
  if (!panel.isConnected) return;
  const official = datasets.authoritative || [];
  const boundaries = datasets.boundaries.filter(b=>!official.some(a=>a.version===b.version));
  panel.innerHTML = `<form id="gn-priority-form">
    <label>Provisional boundaries<select name="boundary_version">${gnOptions(boundaries,d=>d.version,d=>d.filename)}</select></label>
    <label>Census<select name="census_version">${gnOptions(datasets.census,d=>d.import_version,d=>d.import_version)}</select></label>
    <label>Authoritative evidence<select name="authority_version"><option value="">None selected</option>
      ${gnOptions(official,d=>d.version,d=>d.release_reference)}</select></label>
    <div class="toolbar"><button class="btn primary" type="submit" ${boundaries.length&&datasets.census.length?'':'disabled'}>Build district queue</button>
      <label>Priority filter<select id="gn-priority-filter"><option value="">All</option>
        <option>A</option><option>B</option><option>C</option><option>Discovered</option></select></label></div></form>
    <div class="toolbar"><button class="btn" id="gn-priority-export" disabled>Export town and GN report</button>
      <button class="btn" id="gn-priority-settings">Verification weights</button>
      <label>Configure town<select id="gn-priority-town"><option value="">Choose a town</option>
        ${gnOptions(towns,t=>t.id,t=>t.name)}</select></label></div>
    <div id="gn-priority-map" class="map"></div><div id="gn-priority-results"></div>`;
  let result;
  const weights = {population_households:25,businesses:20,transport:15,employment_institutions:15,
    growth:10,verified_properties:10,evidence:5};
  const colors = {A:'#17644c',B:'#326288',C:'#a76a17',Discovered:'#8a4172'};
  const map = () => {
    clearPriorityMap();
    priorityMap = L.map(panel.querySelector('#gn-priority-map'), {scrollWheelZoom:false});
    const layer = L.featureGroup().addTo(priorityMap);
    const filter = panel.querySelector('#gn-priority-filter').value;
    const entries = result ? result.zones.map(r=>r.zone) : towns;
    for (const zone of entries.filter(z=>z.coordinates && (!filter||filter===z.priority))) {
      const point = [...zone.coordinates].reverse();
      const color = colors[zone.priority];
      const label = document.createElement('span');
      label.textContent = zone.name;
      L.circleMarker(point,{color,radius:5,fillOpacity:0.8}).bindTooltip(label).addTo(layer);
      const computed = result?.zones.find(entry=>entry.zone.id===zone.id);
      if (computed) L.geoJSON(computed.geometry,{style:{color,fillOpacity:0.07,weight:1}}).addTo(layer);
    }
    const bounds = layer.getBounds();
    if (bounds.isValid()) priorityMap.fitBounds(bounds,{padding:[20,20],maxZoom:12});
    else priorityMap.setView([7.65,80.24],9);
  };
  const display = () => {
    const filter = panel.querySelector('#gn-priority-filter').value;
    const rows = result?.zones.filter(r=>!filter||r.zone.priority===filter) || [];
    const percent = n => (n*100).toFixed(1)+'%';
    const fmt = n => n==null?'Unavailable':Math.round(n).toLocaleString();
    panel.querySelector('#gn-priority-results').innerHTML = result ? `
      <p>${result.queue.length} distinct provisional boundary records and ${result.administrative_queue.length}
      distinct linked census identities. Customer-study zones appear first in the GN queue.</p>
      <p>Household source: ${esc(result.household_source.title)} · ${result.household_source.matching_administrative_records}
      composite census records. Business source snapshots: ${result.commercial_snapshots.length}.</p>
      <div class="tablewrap"><table><thead><tr><th>Research zone</th><th>GN coverage</th>
      <th>Population evidence</th><th>Commercial evidence</th><th>Verification priority</th></tr></thead>
      <tbody>${rows.map(r=>`<tr><td><strong>${esc(r.zone.name)}</strong> · ${esc(r.zone.priority)}
        <small>${r.zone.geometry?'Analyst polygon':r.zone.radius_m+' m'} · ${esc(r.zone.district_status)}</small>
        <small>${esc(r.zone.source)}</small>
        ${r.zone.discovery?.administrative_population!=null?`<small>Research lead from a provisional GN link.
        Administrative census total ${fmt(r.zone.discovery.administrative_population)}</small>`:''}</td>
        <td>${r.gn.length} provisional polygons · ${percent(r.geographic_coverage)} geographic
        <small>${Object.entries(r.counts).map(([s,n])=>n+' '+esc(s)).join(' · ')}</small></td>
        <td>${percent(r.verified_coverage)} independently verified<small>Catchment population ${fmt(r.census_catchment_estimate)}
        · Density ${fmt(r.residents_per_km2)} per km² · Households ${fmt(r.household_count)}
        · Household evidence ${percent(r.household_evidence_coverage)}</small></td>
        <td>Observed businesses ${fmt(r.observed_businesses)}
        <small>${Object.entries(r.evidence.categories).map(([s,n])=>esc(s)+' '+n).join(' · ') || 'No local source observations'}</small>
        ${r.evidence.sources.map(s=>`<small>${esc(s.source)} · ${date(s.observed_at)} · Snapshot coverage unknown</small>`).join('')}
        ${r.evidence.properties.length?`<button class="btn small" data-view="properties">Inventory · ${r.evidence.properties.length} confirmed leads</button>
        <small>${r.evidence.properties.filter(p=>p.suitable_studies.length).length} passed suitability review for a related study</small>`:''}
        ${r.evidence.studies.map(s=>`<button class="btn small" data-study="${esc(s.id)}">${esc(s.title)}</button>`).join('')}</td>
        <td>${r.priority.score ?? 'Insufficient evidence'}<small>${r.priority.observed_weight}% of configured weight observed</small></td></tr>`).join('')}</tbody></table></div>
      <ul>${result.limitations.map(l=>`<li>${esc(l)}</li>`).join('')}</ul>` : '<p>Build the district queue to see GN intersections and evidence coverage.</p>';
    map();
  };
  const form = panel.querySelector('#gn-priority-form');
  const submit = async e => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(form));
    e.submitter.disabled = true;
    try {
      result = await api('/gn/priority-zones/report','POST',{...body,authority_version:body.authority_version||null,weights});
      if (!panel.isConnected) return;
      panel.querySelector('#gn-priority-export').disabled = false;
      display();
    } catch (error) {toast(error.message);}
    finally {e.submitter.disabled=false;}
  };
  form.onsubmit = submit;
  panel.querySelector('#gn-priority-filter').onchange = display;
  panel.querySelector('#gn-priority-export').onclick = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}));
    Object.assign(document.createElement('a'),{href:url,download:'kurunegala-gn-priority.json'}).click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  };
  panel.querySelector('#gn-priority-settings').onclick = () => modal('Verification priority weights',
    'Unvalidated fieldwork weights. A score requires at least 70% observed weight. Commercial site suitability uses its existing scoring model.',
    Object.entries(weights).map(([k,v])=>`<label>${esc(k.replaceAll('_',' '))}<input name="${k}" type="number" required min="0" max="100" value="${v}"></label>`).join(''),
    async formData => {
      const next = Object.fromEntries([...formData].map(([k,v])=>[k,Number(v)]));
      if (Object.values(next).reduce((a,b)=>a+b,0)!==100) throw Error('Weights must total 100.');
      // The modal refreshes the workspace after saving; retain draft weights for this tab.
      sessionStorage.setItem('branchgap-gn-priority-weights',JSON.stringify(next));
    }, 'Save weights');
  Object.assign(weights, JSON.parse(sessionStorage.getItem('branchgap-gn-priority-weights') || '{}'));
  panel.querySelector('#gn-priority-town').onchange = event => {
    const town = towns.find(t=>t.id===event.target.value);
    if (!town) return;
    event.target.value='';
    modal('Configure '+town.name,'Use a sourced reference point and confirm district membership. The zone is for verification fieldwork.',
      `<label>Longitude<input name="longitude" type="number" step="any" required value="${town.coordinates?.[0] ?? ''}"></label>
      <label>Latitude<input name="latitude" type="number" step="any" required value="${town.coordinates?.[1] ?? ''}"></label>
      <label>Radius in metres<input name="radius" type="number" min="500" max="10000" required value="${town.radius_m}"></label>
      <label>Optional EPSG:4326 polygon geometry<textarea name="geometry">${town.geometry?esc(JSON.stringify(town.geometry)):''}</textarea></label>
      ${input('Coordinate and district evidence','source','text','required minlength="10" maxlength="2000"')}
      ${input('Reviewer','reviewer','text','required maxlength="300"')}
      <label><input type="checkbox" name="district_confirmed" required> I confirmed the point is in Kurunegala District</label>`,
      async data => {
        const geometry = data.get('geometry').trim();
        await api('/gn/priority-zones/'+encodeURIComponent(town.id),'PUT',{
          coordinates:[Number(data.get('longitude')),Number(data.get('latitude'))],radius_m:Number(data.get('radius')),
          source:data.get('source'),reviewer:data.get('reviewer'),district_confirmed:data.has('district_confirmed'),
          geometry:geometry?JSON.parse(geometry):null
        });
        toast('Priority zone configuration recorded');
      }, 'Save configuration');
  };
  display();
}
