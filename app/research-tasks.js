const researchCategories = [
  'DATA_IMPORT','SOURCE_REVIEW','COMPETITOR_VERIFICATION','PROPERTY_VERIFICATION','SITE_INSPECTION',
  'CUSTOMER_SURVEY','ROAD_ACCESS_CHECK','HAZARD_REVIEW','REGULATORY_CHECK','COST_VERIFICATION','ANALYST_REVIEW'
];
const researchStatuses = ['TODO','IN_PROGRESS','BLOCKED','SUBMITTED','COMPLETED','CANCELLED'];
const researchPriorities = ['LOW','MEDIUM','HIGH','CRITICAL'];
const researchTransitions = {
  TODO:['IN_PROGRESS','BLOCKED','SUBMITTED','COMPLETED','CANCELLED'],
  IN_PROGRESS:['TODO','BLOCKED','SUBMITTED','COMPLETED','CANCELLED'],
  BLOCKED:['TODO','IN_PROGRESS','SUBMITTED','CANCELLED'],
  SUBMITTED:['IN_PROGRESS','BLOCKED','COMPLETED','CANCELLED']
};
const researchLabels = {SUBMITTED:'Submit for review',COMPLETED:'Complete task',CANCELLED:'Cancel task'};

function researchTaskPanel(panel, project, studies) {
  const path=businessUrl('projects',project.id)+'/tasks';
  panel.innerHTML=`<div class="toolbar"><button class="btn" id="task-add">Add task</button>
    <button class="btn primary" id="task-generate">Generate Research Tasks</button></div>
    <p class="sub">Task completion tracks work. Qualify observations in the linked study’s evidence review.</p>
    <form id="research-task-filter" class="toolbar">
    ${select('Status','status',[['','All statuses'],...businessChoices(researchStatuses)])}
    ${select('Priority','priority',[['','All priorities'],...businessChoices(researchPriorities)])}
    ${select('Category','category',[['','All categories'],...businessChoices(researchCategories)])}
    </form><div id="research-task-list" aria-live="polite"></div>`;
  const filter=panel.querySelector('#research-task-filter');
  const output=panel.querySelector('#research-task-list');
  let request=0;
  async function load() {
    const ticket=++request;
    try {
      const query = new URLSearchParams([...new FormData(filter)].filter(([,value])=>value));
      const {items,summary,scope_review}=await api(path+'?'+query);
      if(ticket!==request || !output.isConnected) return;
      output.innerHTML=`<p>${summary.outstanding} outstanding · ${summary.completed} completed · ${summary.due_soon} due soon
        · ${summary.overdue} overdue · ${summary.critical} critical blockers · ${summary.submitted} submitted for review</p>
        ${scope_review?'<p class="notice">Overdue critical work needs a scope review or a documented report limitation.</p>':''}
        ${items.map((task,i)=>`<div class="candidate-card"><h4>${esc(task.title)}</h4>
        <p>${esc(businessTitle(task.category))} · ${esc(businessTitle(task.priority))} · ${esc(businessTitle(task.status))}
        · ${esc(task.analyst||'Unassigned')} · Due ${esc(task.due_date||'not set')}${task.overdue?' · OVERDUE':''}</p>
        <p>Evidence · ${esc(task.evidence_status)}</p><p>${esc(task.required_evidence).replaceAll('\n','<br>')}</p>
        ${task.notes?`<p>Analyst notes · ${esc(task.notes)}</p>`:''}
        <div class="toolbar"><button class="btn small" data-task-edit="${i}">Edit task</button>
        ${(researchTransitions[task.status]||[]).map(s=>`<button class="btn small" data-task-index="${i}" data-task-status="${s}"
          ${s==='SUBMITTED'&&!task.evidence_id?'disabled title="Link an evidence item first"':''}>${researchLabels[s]||businessTitle(s)}</button>`).join('')}</div></div>`).join('')||'<p>No research tasks in this view.</p>'}`;
      output.querySelectorAll('[data-task-edit]').forEach(b=>b.onclick=()=>editResearchTask(path,studies,items[Number(b.dataset.taskEdit)]));
      output.querySelectorAll('[data-task-status]').forEach(b=>b.onclick=()=>{
        const task=items[Number(b.dataset.taskIndex)];
        modal(researchLabels[b.dataset.taskStatus]||businessTitle(b.dataset.taskStatus),task.title,
          '<p>Assessment evidence qualification stays in the linked study.</p>',
          async()=>{await api(path+'/'+encodeURIComponent(task.id)+'/status','PUT',{status:b.dataset.taskStatus});});
      });
    } catch(error) {if(ticket===request) output.textContent=error.message;}
  }
  filter.onchange=load;
  panel.querySelector('#task-add').onclick=()=>editResearchTask(path,studies);
  panel.querySelector('#task-generate').onclick=async e=>{
    e.target.disabled=true;
    try {
      const result=await api(path+'/generate','POST');
      toast(result.next_action||`${result.created} created · ${result.existing} existing`);
      await load();
    } catch(error) {toast(error.message);}
    finally {e.target.disabled=false;}
  };
  load();
}

function editResearchTask(path,studies,task) {
  const locked=task?.automatically_generated || task?.status==='SUBMITTED';
  modal(task?'Edit task':'Add task','Use a saved assessment evidence item when submitting for review.',
    input('Task title','title','text','required minlength="3" maxlength="180"')+
    businessTextarea('Description','description')+select('Category','category',businessChoices(researchCategories))+
    select('Priority','priority',businessChoices(researchPriorities))+input('Assigned analyst','analyst')+
    input('Due date','due_date','date')+
    select('Location study','study_id',[['','Project only'],...studies.map(s=>[s.id,s.title])])+
    '<label>Candidate<select name="candidate_id"><option value="">Whole study</option></select></label>'+
    input('Indicator or constraint ID (optional)','subject')+businessTextarea('Required evidence','required_evidence')+
    '<label>Saved evidence item<select name="evidence_id"><option value="">None linked</option></select></label>'+
    input('Shared geographic source version','source_version')+input('Source link','source_link','url')+
    businessTextarea('Analyst notes','notes'),
    async f=>{
      const data=Object.fromEntries(f);
      if (locked) for (const k of ['study_id','candidate_id','subject','evidence_id','category']) {
        if (!(k in data)) data[k]=task[k];
      }
      for (const k of ['study_id','candidate_id','subject','evidence_id','due_date','source_version']) data[k] ||= null;
      await api(task?path+'/'+encodeURIComponent(task.id):path,task?'PUT':'POST',data);
    });
  businessFormValues(task||{priority:'MEDIUM'});
  const form=$('#dialog-form');
  const study=form.elements.study_id;
  const candidate=form.elements.candidate_id;
  const evidence=form.elements.evidence_id;
  if (task?.evidence_id) evidence.add(new Option('Previously linked item',task.evidence_id,true,true));
  let request=0;
  async function loadEvidence(selected) {
    const ticket=++request;
    const options=study.value?await api(path+'/evidence-options?'+new URLSearchParams(
      {study_id:study.value,...(candidate.value?{candidate_id:candidate.value}:{})})):[];
    if (!form.isConnected || ticket!==request) return;
    evidence.innerHTML=assessmentOption('','None linked')+options.map(item=>
      assessmentOption(item.id,item.indicator+' · '+date(item.observed_at)+' · '+item.id.slice(0,8),item.id===selected)).join('');
    if(selected && !options.some(item=>item.id===selected)) evidence.add(new Option('Previously linked item',selected,true,true));
  }
  function loadCandidates(selected, evidenceId) {
    const found=studies.find(s=>s.id===study.value);
    const targets=found?[...found.sites,...(found.areas||[])]:[];
    candidate.innerHTML=assessmentOption('','Whole study')+targets.map(item=>
      assessmentOption(item.id,item.label,item.id===selected)).join('');
    loadEvidence(evidenceId).catch(error=>toast(error.message));
  }
  study.onchange=()=>loadCandidates();
  candidate.onchange=()=>loadEvidence().catch(error=>toast(error.message));
  loadCandidates(task?.candidate_id,task?.evidence_id);
  if (locked) {
    study.disabled=true;candidate.disabled=true;form.elements.subject.disabled=true;
    if(task.automatically_generated) form.elements.category.disabled=true;
    if(task.status==='SUBMITTED') evidence.disabled=true;
  }
}
