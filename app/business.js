const businessIndustries = Object.entries({...assessmentIndustries,hardware:'Hardware'});
const businessLead = ['NEW','CONTACTED','QUALIFIED','PROPOSAL_SENT','WON','LOST'];
const businessPackages = ['AREA_SCREENING','SITE_ASSESSMENT','SITE_COMPARISON','LOCATION_DISCOVERY','CUSTOM_RESEARCH'];
const businessTransitions = {
  LEAD:['SCOPING','CANCELLED'],SCOPING:['LEAD','AWAITING_APPROVAL','CANCELLED'],
  AWAITING_APPROVAL:['SCOPING','ACTIVE','CANCELLED'],ACTIVE:['DATA_COLLECTION','ANALYSIS','CANCELLED'],
  DATA_COLLECTION:['ANALYSIS','CANCELLED'],ANALYSIS:['DATA_COLLECTION','IN_REVIEW','CANCELLED'],
  IN_REVIEW:['ANALYSIS','DATA_COLLECTION','CANCELLED']
};
const businessTitle = value => value.toLowerCase().replaceAll('_',' ').replace(/^./,c=>c.toUpperCase());
const businessChoices = values => values.map(v=>[v,businessTitle(v)]);
const businessTextarea = (label,name) => `<label>${label}<textarea name="${name}"></textarea></label>`;
const businessUrl = (resource,id) => '/' + resource + '/' + encodeURIComponent(id);

function clientsView() {
  return heading('Clients','Client contacts and leads.',button('Add client','business-add-client','primary'))+
    '<form id="business-client-search" class="toolbar"><label>Search clients<input name="q" maxlength="200"></label><button class="btn">Search</button></form><div id="business-list"></div>';
}

function projectsView() {
  return heading('Projects','Project scope, linked studies and evidence readiness.',
    button('Create New Client Project','business-add-project','primary'))+'<div id="business-list"></div>';
}

function businessFormValues(values) {
  if (!values) return;
  const form = $('#dialog-form');
  for (const [key,value] of Object.entries(values)) {
    if (form.elements[key]) form.elements[key].value = value ?? '';
  }
}

function editBusinessClient(client, startingProject=false) {
  modal(client?'Edit client':'Add client',startingProject
    ? 'No clients yet. Create your first client to start a project. After saving, choose Create Project for This Client.'
    : 'Contact details are available within the analyst workspace.',
    input('Business or organisation','name','text','required minlength="2" maxlength="180"')+
    input('Contact person','contact')+input('Phone','phone','tel')+input('Email','email','email')+
    select('Industry','industry',businessIndustries)+input('District','district')+input('Town','town')+
    select('Customer type','customer_type',['individual','SME','enterprise'])+input('Lead source','lead_source')+
    select('Lead status','lead_status',businessChoices(businessLead))+businessTextarea('Notes','notes'),
    async form=>{
      await api(client?businessUrl('clients',client.id):'/clients',client?'PUT':'POST',Object.fromEntries(form));
      if (startingProject) toast('Client saved. Choose Create Project for This Client to continue.');
    });
  businessFormValues(client);
}

async function editBusinessProject(project, clientId) {
  const clients = await api('/clients');
  if (!clients.length) {
    view='clients';
    render();
    editBusinessClient(null,true);
    return;
  }
  modal(project?'Edit project':'Create New Client Project','Site, financial and geographic assessment requirements are kept in the linked study.',
    select('Client','client_id',clients.map(c=>[c.id,c.name]))+
    input('Project name','name','text','required minlength="3" maxlength="180"')+
    select('Industry','industry',businessIndustries)+select('Service package','package',businessChoices(businessPackages))+
    select('Decision workflow','workflow',[['KNOWN_LOCATION','Known location'],['DISCOVERY','Find locations']])+
    input('Target district','district')+input('Target town','town')+
    input('Requested completion','requested_completion','date')+input('Agreed delivery','agreed_delivery','date')+
    businessTextarea('Contracted scope','scope')+businessTextarea('Exclusions','exclusions')+
    input('Quoted fee (LKR)','quoted_fee','number','min="0" step="0.01"')+
    businessTextarea('Business objective','objective')+select('Branch','branch',['unspecified','new','existing'])+
    businessTextarea('Required access','access')+businessTextarea('Parking preferences','parking')+
    businessTextarea('Required utilities','utilities')+businessTextarea('Preferred surrounding facilities','facilities')+
    businessTextarea('Other customer requirements','requirements_notes'),
    async form=>{
      const data=Object.fromEntries(form);
      for (const name of ['requested_completion','agreed_delivery','quoted_fee']) data[name] ||= null;
      const saved=await api(project?businessUrl('projects',project.id):'/projects',project?'PUT':'POST',data);
      view='projects';
      businessProjectId=saved.id;
    });
  const client=clients.find(c=>c.id===clientId)||clients[0];
  businessFormValues(project||{client_id:client.id,industry:client.industry,district:client.district,town:client.town});
}

let businessProjectId=null;

async function loadBusinessClients(panel) {
  const form=$('#business-client-search');
  let request=0;
  const load=async()=>{
    const ticket=++request;
    try {
      const data=await api('/clients?'+new URLSearchParams(new FormData(form)));
      if (!panel.isConnected || ticket!==request) return;
      panel.innerHTML=data.length?data.map((client,i)=>`<section class="card"><div class="cardbody">
        <h2>${esc(client.name)}</h2><p>${esc(client.industry)} · ${esc(businessTitle(client.lead_status))}</p>
        <div class="toolbar"><button class="btn" data-client-index="${i}">View client profile</button>
        <button class="btn" data-create-client-project="${i}">Create Project for This Client</button></div></div></section>`).join('')
        : (form.elements.q.value.trim()?'<p>No matching clients.</p>':'<p>No clients yet. Create your first client to start a project.</p>');
      panel.querySelectorAll('[data-create-client-project]').forEach(button=>button.onclick=()=>{
        editBusinessProject(null,data[Number(button.dataset.createClientProject)].id).catch(error=>toast(error.message));
      });
      panel.querySelectorAll('[data-client-index]').forEach(button=>button.onclick=async()=>{
        try { await showBusinessClient(data[Number(button.dataset.clientIndex)].id); }
        catch(error) { toast(error.message); }
      });
    } catch(error) { panel.textContent=error.message; }
  };
  form.onsubmit=e=>{e.preventDefault();load();};
  await load();
}

async function showBusinessClient(id) {
  const client=await api(businessUrl('clients',id));
  $('#modal-body').innerHTML=`<h2>${esc(client.name)}</h2><p>${esc(client.contact||'Contact person not recorded')}</p>
    <p>${esc(client.email)} ${esc(client.phone)}</p>
    <p>${esc(client.industry)} · ${esc(client.customer_type)} · ${esc([client.town,client.district].filter(Boolean).join(', '))}
    · ${esc(businessTitle(client.lead_status))}</p>
    <p>Lead source · ${esc(client.lead_source||'Unrecorded')}</p><p>${esc(client.notes)}</p>
    <h3>Projects</h3>${client.projects.map((p,i)=>`<p><button class="btn" data-client-project="${i}">${esc(p.name)}</button></p>`).join('')||'<p>No projects yet.</p>'}
    <div class="toolbar"><button class="btn" id="business-edit-client">Edit client</button><button class="btn" id="business-client-project">Create Project for This Client</button></div>`;
  $('#modal').showModal();
  $('#business-edit-client').onclick=()=>{$('#modal').close();editBusinessClient(client);};
  $('#business-client-project').onclick=()=>{$('#modal').close();editBusinessProject(null,id).catch(e=>toast(e.message));};
  $('#modal-body').querySelectorAll('[data-client-project]').forEach(button=>button.onclick=()=>{
    $('#modal').close();
    businessProjectId=client.projects[Number(button.dataset.clientProject)].id;
    view='projects';
    render();
  });
}

async function loadBusinessProjects(panel) {
  try {
    if (businessProjectId) {
      await showBusinessProject(panel,businessProjectId);
      return;
    }
    const projects=await api('/projects');
    if (!panel.isConnected) return;
    panel.innerHTML=projects.map((p,i)=>`<section class="card"><div class="cardbody">
      <button class="study-link" data-project-index="${i}">${esc(p.name)}</button>
      <p>${esc(businessTitle(p.status))} · ${p.study_ids.length} linked study/studies</p></div></section>`).join('')||'<p>No projects yet.</p>';
    panel.querySelectorAll('[data-project-index]').forEach(button=>button.onclick=()=>{
      businessProjectId=projects[Number(button.dataset.projectIndex)].id;
      render();
    });
  } catch(error) { panel.textContent=error.message; }
}

async function showBusinessProject(panel,id) {
  const path=businessUrl('projects',id);
  const project=await api(path);
  const client=await api(businessUrl('clients',project.client_id));
  if (!panel.isConnected) return;
  const studies=state.studies.filter(s=>project.study_ids.includes(s.id));
  panel.innerHTML=`<section class="card"><div class="cardbody">
    <div class="toolbar"><button class="btn" id="business-project-back">All projects</button>
      <button class="btn" id="business-project-edit">Edit project</button>
      <button class="btn" id="business-project-link">Link existing study</button>
      ${businessTransitions[project.status]?.length?'<button class="btn" id="business-project-status">Change project status</button>':''}</div>
    <h2>${esc(project.name)}</h2>
    <p>${esc(client.name)} · ${esc(project.industry)} · ${esc(businessTitle(project.status))} · ${esc(businessTitle(project.package))}</p>
    <p>${esc(project.scope||'Contracted scope pending')} · Requested completion ${esc(project.requested_completion||'pending')}</p>
    <details><summary>Requirements and scope</summary>
    ${Object.entries({objective:'Business objective',branch:'Branch',access:'Required access',parking:'Parking preferences',
      utilities:'Required utilities',facilities:'Preferred facilities',requirements_notes:'Other requirements',
      exclusions:'Exclusions',agreed_delivery:'Agreed delivery',quoted_fee:'Quoted fee (LKR)'}).map(([key,label])=>
      `<p>${label} · ${esc(project[key]??'Unrecorded')}</p>`).join('')}</details>
    <h3>Linked Location Studies</h3>${studies.map(s=>`<p><button class="study-link" data-study="${esc(s.id)}">${esc(s.title)}</button>
      · Rent ceiling ${s.budget??'not recorded'} · Minimum usable area ${s.min_area??'not recorded'} m²</p>`).join('')||'<p>Link an existing Location Study. Edit its requirements in the study.</p>'}
    <h3>Data Readiness</h3><button class="btn" id="business-check-readiness">Check evidence readiness</button><div id="business-readiness" aria-live="polite"></div>
    <h3>Research Tasks</h3><div id="business-research-tasks"></div>
    </div></section>`;
  researchTaskPanel(panel.querySelector('#business-research-tasks'),project,studies);
  panel.querySelector('#business-project-back').onclick=()=>{businessProjectId=null;render();};
  panel.querySelector('#business-project-edit').onclick=()=>editBusinessProject(project).catch(e=>toast(e.message));
  panel.querySelector('#business-project-link').onclick=()=>{
    const options=state.studies.filter(s=>!project.study_ids.includes(s.id) &&
      (s.assessment_profile?.industry||s.sector)===project.industry &&
      (s.mode==='DISCOVERY_NO_SITE')===(project.workflow==='DISCOVERY'));
    if (!options.length) return toast('Create a compatible Location Study first, then return here to link it.');
    modal('Link existing study','Choose a study for the same client requirements and industry.',
      select('Location study','study_id',options.map(s=>[s.id,s.title])),
      async form=>{await api(path+'/studies','POST',{study_id:form.get('study_id')});},'Link study');
  };
  const change=panel.querySelector('#business-project-status');
  if (change) change.onclick=()=>modal('Change project status','Choose the next step.',
    select('Status','status',businessChoices(businessTransitions[project.status])),
    async form=>{await api(path+'/status','PUT',{status:form.get('status')});});
  panel.querySelector('#business-check-readiness').onclick=async event=>{
    const output=panel.querySelector('#business-readiness');
    event.target.disabled=true;
    try {
      const result=await api(path+'/readiness');
      if (output.isConnected) output.innerHTML=businessReadiness(result);
    } catch(error) {output.textContent=error.message;}
    finally {event.target.disabled=false;}
  };
}

function businessReadiness(result) {
  if (result.next_action) return `<p>${esc(result.next_action)}</p>`;
  return result.studies.map(study=>`<h4>${esc(study.title)}</h4><p>Profile ${esc(study.profile_version)} · Minimum coverage ${study.minimum_coverage}%</p>
    ${study.next_action?`<p>${esc(study.next_action)}</p>`:''}
    ${study.candidates.map(c=>`<details><summary>${esc(c.label)} · ${c.coverage}% qualified · ${c.scoring_allowed?'Numeric score supported':'Numeric score unavailable'}</summary>
      <p>Blockers · ${esc(c.blockers.join(', ')||'None recorded')}</p><p>Unresolved · ${esc(c.unresolved.join(', ')||'None recorded')}</p>
      <p>${esc(c.geographic_note)}</p>${c.sources.map(s=>`<p>${esc(s.publisher)} · ${esc(s.source_at)} · ${esc(s.license)}
        · ${s.extent_contains_catchment?'Catchment within declared extent':'Insufficient geographic extent'}${s.stale?' · Stale':''}</p>`).join('')}
      <div class="tablewrap"><table><thead><tr><th>Indicator</th><th>Status</th><th>Source / next action</th></tr></thead><tbody>
      ${c.factors.map(f=>`<tr><td>${esc(f.label)} · ${f.weight}%</td><td>${esc(f.state)}</td>
        <td>${esc(f.source||'Source unavailable')} ${esc(f.observed_at||'')}<small>${esc(f.next_action||'')}</small></td></tr>`).join('')}
      </tbody></table></div></details>`).join('')}`).join('');
}
