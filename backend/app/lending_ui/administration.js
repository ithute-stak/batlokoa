'use strict';

async function loadAdministration(gen) {
  const staff = view === 'admin-staff';
  const matrix = view === 'admin-roles';
  const manage = access.write && access.configure && access.wide;
  const records = $('#records'), toolbar = $('#toolbar'), notice = $('#notice');
  const [policy, directory, members] = await Promise.all([
    call('admin-roles'), matrix ? null : portfolioPages('admin-branches', gen),
    staff ? portfolioPages('admin-staff', gen) : null
  ]);
  if (gen !== generation) return;
  const title = code => pretty(code.toLowerCase());
  if (matrix) {
    notice.textContent = 'LoanHub defines these roles. Assignment also depends on your access and the selected membership.';
    const roles = policy.roles.map(r => ({...r, role:title(r.role)}));
    records.append(table(roles,'role scope administration lending sign_in assignable'),
      el('p', access.write ? 'Review and change assignments in Staff directory when permitted.' : 'Administration is read only.'),
      el('p', access.cash ? 'Separate cash permissions apply.' : 'Disbursements and repayments are disabled.'));
    return;
  }

  const branches = directory.items;
  const names = new Map(branches.map(b => [b.id,b.name]));
  const list = (staff ? members.items : branches).map(r => ({
    ...r, status:r.is_active ? 'Active' : staff ? 'Suspended' : 'Inactive',
    ...(staff ? {position:title(r.role), branch:r.branch_id ? names.get(r.branch_id) || 'Unavailable' :
      policy.roles.find(p=>p.role===r.role)?.scope==='Company' ? 'Company-wide' : 'Unassigned',
      membership:r.id.slice(0,8)} : {headquarters:r.is_headquarters})
  }));
  const search = el('input'), state = el('select');
  search.type='search';
  search.placeholder=staff ? 'Search name, membership, role or branch' : 'Search branch, town or district';
  search.setAttribute('aria-label',search.placeholder);
  state.setAttribute('aria-label','Filter by status');
  state.add(new Option('All statuses',''));
  for(const label of new Set(list.map(r=>r.status)))state.add(new Option(label,label));
  toolbar.append(search,state);
  if(!staff && manage)toolbar.append(button('Add branch',()=>branchForm()));
  if(staff && manage && access.create_staff)toolbar.append(button('Add staff',()=>assignmentForm()));
  const active=list.filter(r=>r.is_active).length;
  for(const [label,count] of [[staff?'Memberships':'Branches',list.length],['Active',active],
      [staff?'Suspended':'Inactive',list.length-active]]){
    const box=el('div','','metric');
    box.append(el('small',label),el('strong',count));
    $('#metrics').append(box);
  }
  notice.textContent=(manage?'':'Read only. ')+(staff ?
    'Status applies to company membership. Account access and verification are separate.' :
    'Branch status does not change staff assignments.');
  const fields=staff?'name membership position branch status account_active verified':'name district town headquarters status';
  function render(){
    const matches=list.filter(r=>(!state.value||r.status===state.value) &&
      fields.split(' ').some(key=>String(r[key]??'').toLowerCase().includes(search.value.trim().toLowerCase())));
    records.replaceChildren(matches.length ? table(matches,fields,r=>button('Details',()=>inspect(r))) :
      el('p','No matching records.'));
    $('footer').textContent=matches.length+' of '+list.length;
  }
  search.oninput=state.onchange=render;
  render();

  function review(label, op, body, summary, row) {
    if(row)Object.assign(body,{target:row.id,revision:row.revision});
    if(op==='create-staff')body.confirm=true;
    else body.acknowledged=true;
    show('Review · '+label,details(summary),el('p',op==='create-staff' ?
      'This account requires separate verification.' : 'This change will be saved in LoanHub.'),
      button('Confirm '+label.toLowerCase(),async()=>{
        posting=true;
        try { await call(op,body); }
        finally { posting=false; }
        modal.close();
        await load();
      },'primary'));
  }
  function inspect(r){
    const info=staff ? {name:r.name,membership:r.id,role:r.position,branch:r.branch,status:r.status,
      account_active:r.account_active,verified:r.verified} :
      {district:r.district,town:r.town,address:r.address,phone:r.phone,email:r.email,status:r.status,headquarters:r.headquarters};
    const actions=controls();
    if(manage && (!staff || r.editable)){
      actions.append(staff ? button('Change assignment',()=>assignmentForm(r)) : button('Edit branch',()=>branchForm(r)));
      if(staff || !r.headquarters || !r.is_active){
        const verb=staff ? (r.is_active?'suspend':'restore') : (r.is_active?'deactivate':'activate');
        actions.append(button(pretty(verb)+(staff?' membership':' branch'),()=>
          review(verb+(staff?' membership':' branch'),(staff?'staff-':'branch-')+verb,{}, {name:r.name,...info},r)));
      }
    }
    show(r.name,details(info),actions);
  }

  function formView(label){
    const form=el('form');
    form.onsubmit=e=>e.preventDefault();
    show(label,form);
    function field(key, type='text', initial='', required=true){
      const control=el(type==='select'?'select':'input');
      if(type!=='select')control.type=type;
      control.name=key;
      control.required=required;
      control.value=initial??'';
      const wrapper=el('label',key==='branch_id'?'Branch':pretty(key));
      wrapper.append(control);
      form.append(wrapper);
      return control;
    }
    function finish(next){
      form.append(button('Review changes',()=>{
        if(form.reportValidity())next(Object.fromEntries(new FormData(form)));
      },'primary'));
    }
    return {field,finish};
  }
  function branchForm(r){
    const {field,finish}=formView(r?'Edit branch':'Add branch');
    for(const [key,max] of Object.entries({name:150,district:100,town:100,address:500,phone:30,email:150})){
      field(key,key==='email'?'email':'text',r?.[key],['name','district'].includes(key)).maxLength=max;
    }
    finish(data=>{
      for(const key in data)data[key]=data[key].trim()||null;
      review(r?'edit branch':'add branch',r?'branch-edit':'branch-create',{branch:data},data,r);
    });
  }
  function assignmentForm(r){
    const {field,finish}=formView(r?'Change assignment · '+r.name:'Add staff');
    if(!r){
      field('first_name'); field('last_name'); field('phone','tel'); field('email','email','',false);
      const password=field('password','password');
      password.autocomplete='new-password'; password.minLength=8; password.maxLength=128;
    }
    const role=field('role','select'), branch=field('branch_id','select');
    role.add(new Option('Select role',''));
    for(const p of policy.roles.filter(p=>p.assignable)){
      if(!r && ['COMPANY_OWNER_COPY','TREASURY_OFFICER'].includes(p.role))continue;
      role.add(new Option(title(p.role),p.role));
    }
    branch.add(new Option('Select active branch',''));
    for(const b of branches.filter(b=>b.is_active))branch.add(new Option(b.name,b.id));
    if(r){role.value=r.role;branch.value=r.branch_id||'';}
    role.onchange=()=>{
      branch.disabled=policy.roles.find(p=>p.role===role.value)?.scope==='Company';
      branch.parentElement.hidden=branch.disabled;
    };
    role.onchange();
    finish(data=>{
      data.branch_id=data.branch_id||null;
      const summary={name:r?.name||data.first_name+' '+data.last_name,
        membership:r?.id,previous_role:r?.position,previous_branch:r?.branch,
        role:title(data.role),branch:names.get(data.branch_id)||'Company-wide',phone:data.phone,email:data.email};
      if(r)review('change assignment','staff-assign',{assignment:data},summary,r);
      else review('add staff','create-staff',{...data,email:data.email||null},summary);
    });
  }
}
