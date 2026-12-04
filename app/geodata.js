async function loadGeographicSources() {
  const panel = document.querySelector('#geographic-sources');
  if (!panel) return;
  try {
    const data = await api('/geodata/sources');
    if (!panel.isConnected) return;
    panel.innerHTML = data.versions.map(v=>`<p><strong>${esc(v.source_id)}</strong> · ${esc(v.version)}
      · ${v.active?'Active':'Archived'}<small>${esc(v.attribution)} · ${esc(v.license)} · Source ${date(v.source_at)}
      · Retrieved ${date(v.retrieved_at)}</small></p>`).join('') +
      (data.versions.length?'':'<p>No external geographic snapshots imported.</p>') +
      `<details><summary>Publisher registry and evidence gaps</summary>${data.registry.map(r=>
        `<p>${esc(r.publisher)} · ${esc(r.scope)}<small>${esc(r.conditions)} · ${esc(r.url)}</small></p>`).join('')}</details>
        <details><summary>Refresh history</summary>${data.refresh_log.map(r=>
          `<p>${esc(r.source_id)} · ${esc(r.status)} · ${date(r.at)}<small>${esc(r.detail)}</small></p>`).join('')}</details>`;
  } catch (error) { panel.textContent = error.message; }
}

async function openGeographicEvidence(study) {
  const [sources, runs] = await Promise.all([api('/geodata/sources'),api('/studies/'+study.id+'/geodata')]);
  const targets = [...study.sites.map(site=>({...site,kind:'site'})),
                   ...state.properties.map(property=>({...property,kind:'property'}))];
  $('#modal-body').innerHTML = `<h2>External geographic evidence</h2>
    <form id="geo-screen-form"><label>Location<select name="target" required>${targets.map((t,i)=>
      assessmentOption(i,t.label+' · '+t.kind)).join('')}</select></label>
    <label>Radius (m)<input name="radius" type="number" min="100" max="5000" required value="${Math.min(study.radius,5000)}"></label>
    <fieldset><legend>Dataset versions</legend>${sources.versions.map(v=>`
      <label><input type="checkbox" name="versions" value="${esc(v.version)}" ${v.active?'checked':''}>
      ${esc(v.source_id)} · ${esc(v.version)} · ${esc(v.license)}</label>`).join('')}</fieldset>
    <button type="submit" class="btn primary" ${targets.length&&sources.versions.length?'':'disabled'}>Calculate preview</button></form>
    <label>Saved screens<select id="geo-screen-run"><option value="">Choose a screen</option>${runs.map(r=>
      assessmentOption(r.id,r.target_label+' · '+date(r.generated_at))).join('')}</select></label>
    <div id="geo-screen-result" aria-live="polite"></div>`;
  const dialog = $('#modal');
  const output = $('#geo-screen-result');
  let map, request = 0;
  const clearMap = () => { if (map) {map.remove();map=null;} };
  dialog.addEventListener('close',clearMap,{once:true});
  const path = '/studies/'+encodeURIComponent(study.id)+'/geodata';
  const show = snapshot => {
    clearMap();
    const result = snapshot.result;
    output.innerHTML = `<h3>${esc(snapshot.target_label)}</h3>
      <p>Observed mapped counts · ${esc(Object.entries(result.observed_counts).map(([k,n])=>k+' '+n).join(' · ')||'Unavailable')}</p>
      <p>Nearest mapped road ${result.roads.nearest_m ?? 'Unavailable'} m · Nearest mapped transport
      ${result.roads.nearest_transport_m ?? 'Unavailable'} m</p>
      <p>Potential complementary mapped categories · ${esc(Object.entries(result.complementary_categories).map(([k,n])=>k+' '+n).join(' · ')||'Unavailable')}</p>
      <p>Census: ${esc(result.census.status)} ${result.census.estimate==null?'':result.census.estimate+' residents (estimate)'}</p>
      ${Object.entries(result.hazards).map(([k,entries])=>`<p>${esc(k)} · ${entries.map(e=>esc(e.status+(e.mapped_intersection?' · Mapped intersection':'')+' — '+e.verification)).join(' · ')}</p>`).join('')}
      ${result.sources.map(v=>`<p>${esc(v.attribution)} · ${esc(v.license)} · ${esc(v.version)} · ${date(v.source_at)}
      ${v.stale?' · Stale':''}${v.extent_contains_catchment?'':' · Incomplete extent'}</p>`).join('')}
      <div id="geo-screen-map" class="map"></div>
      <details><summary>Closest mapped observations</summary>${result.features.slice(0,30).map(row=>
        `<p>${esc(row.tags.name||row.id)} · ${esc(row.categories.join(', '))} · ${row.distance_m} m</p>`).join('')}</details>
      <p>Map preview: ${renderFeaturesCount(result)} of ${result.total_features} mapped features.</p>
      <button type="button" class="btn" id="geo-approve">Review and attach evidence</button>`;
    map = L.map(output.querySelector('#geo-screen-map'),{scrollWheelZoom:false});
    const layer = L.geoJSON(result.geometry,{style:{color:'#17644c',fillOpacity:0.06}}).addTo(map);
    const renderFeatures = result.features.filter(r=>r.geometry).map(r=>({type:'Feature',geometry:r.geometry}));
    L.geoJSON(renderFeatures,{style:{color:'#a76a17',fillOpacity:0.14},
      pointToLayer:(_,latlng)=>L.circleMarker(latlng,{radius:4,color:'#a76a17'})}).addTo(map);
    map.fitBounds(layer.getBounds(),{padding:[15,15]});
    output.querySelector('#geo-approve').onclick=()=>{
      dialog.close();
      modal('Review external evidence','Attach this versioned screen as study context. It does not change scores or pass safety constraints.',
        input('Reviewer','reviewer','text','required')+
        '<label>Evidence review<textarea name="evidence" required minlength="10"></textarea></label>',
        async f=>{await api(path+'/'+encodeURIComponent(snapshot.id)+'/approve','POST',Object.fromEntries(f));},'Attach reviewed context');
    };
  };
  $('#geo-screen-form').onsubmit=async event=>{
    event.preventDefault();
    const ticket=++request;
    const data=new FormData(event.target);
    const target=targets[Number(data.get('target'))];
    try {
      const snapshot=await api(path,'POST',{target_id:target.id,target_kind:target.kind,
        radius:Number(data.get('radius')),versions:data.getAll('versions')});
      if (!output.isConnected || ticket!==request) return;
      $('#geo-screen-run').add(new Option(snapshot.target_label,snapshot.id));
      $('#geo-screen-run').value=snapshot.id;
      show(snapshot);
    } catch (error) {toast(error.message);}
  };
  $('#geo-screen-run').onchange=async event=>{
    const ticket=++request;
    if (!event.target.value) return;
    try {
      const snapshot=await api(path+'/'+encodeURIComponent(event.target.value));
      if (output.isConnected && ticket===request) show(snapshot);
    } catch (error) {toast(error.message);}
  };
  dialog.showModal();
}

function renderFeaturesCount(result) { return result.features.filter(r=>r.geometry).length; }

function geographicStudyPanel(study) {
  return button('External geographic evidence','geographic-evidence') +
    Object.values(study.external_geodata||{}).map(item=>`<p>${esc(item.target_label)} · Reviewed geographic context
      · ${esc(item.approval.reviewer)} · ${date(item.approval.reviewed_at)}</p>`).join('');
}
