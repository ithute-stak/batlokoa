'use strict';
const $=s=>document.querySelector(s), modal=$('dialog'), panel=$('article');
// The Flutter host owns navigation. Publish only authorized menu keys.
// No credentials, staff claims or financial records leave this document.
const hostFrame = location.pathname.endsWith('/workspace.html') ? window.frameElement : null;
function syncMenu(){
 if(!hostFrame)return;
 const keys=Array.from($('nav').children,n=>n.dataset.view);
 hostFrame.dataset.pages=keys.join(',');
 hostFrame.dataset.selected=keys.includes(view)?view:'';
 hostFrame.dispatchEvent(new Event('batlokoa-menu'));
}
if(hostFrame){
 document.body.classList.add('integrated');
 hostFrame.addEventListener('batlokoa-navigate',()=>{
   const key=hostFrame.dataset.destination;
   const item=Array.from($('nav').children).find(n=>n.dataset.view===key);
   if(!access||!item||posting||item.disabled)return;
   if(modal.open)modal.close();
   item.click();
 });
}
const views={
 dashboard:['Company dashboard',''],
 'admin-branches':['Branches',''], 'admin-staff':['Staff directory',''], 'admin-roles':['Roles and permissions',''],
 loans:['Loan portfolio','loan_reference folio_number status balance maturity_date'],
 overdue:['Arrears','loan_reference status balance maturity_date'],
 clients:['Clients','account_reference full_name status'],
 applications:['Applications','application_reference borrower_name requested_amount status'],
 cases:['Credit committee','case_reference borrower_name requested_amount status'],
 products:['Loan products','name min_amount max_amount is_active'],
 contracts:['Contracts','contract_number version status'], reports:['Reports','']
};
const amounts=new Set('monthly_income existing_loan_total opening_fee_amount verified_income household_expenses existing_debt_installments proposed_installment maximum_affordable_installment headroom amount balance total_repayable amount_paid principal_amount requested_amount approved_amount min_amount max_amount installment_amount processing_fee total_due paid_amount settlement_amount unearned_interest_rebate original_balance loan_balance_before loan_balance_after amount_applied amount_tendered change_amount'.split(' '));
const money=v=>'M '+Number(v).toLocaleString('en-LS',{minimumFractionDigits:2,maximumFractionDigits:2});
const pretty=s=>s.replaceAll('_',' ').replace(/^./,c=>c.toUpperCase());
const value=(k,v)=>v==null?'—':amounts.has(k)?money(v):typeof v==='boolean'?(v?'Yes':'No'):Array.isArray(v)?v.join(', '):k==='status'?pretty(v):String(v);
function el(tag,text='',cls=''){const e=document.createElement(tag);e.textContent=text;e.className=cls;return e}
let access,view='dashboard',page=0,rows=[],generation=0,posting=false,query='',filter='',serverQuery='';
function message(e){
 const node=modal.open?$('#alert'):$('#notice');node.classList.add('error');node.textContent=e.message||'Unable to contact LoanHub.';
}
function button(title,action,cls=''){
 const b=el('button',title,cls);b.type='button';b.onclick=async()=>{
 if(b.disabled||posting)return;b.disabled=true;
 try{await action()}catch(e){message(e)}finally{b.disabled=false}
 };return b
}
function expire(){generation++;portfolioFilters=null;rows=[];modal.close();panel.replaceChildren();for(const n of ['nav','#toolbar','#metrics','#records','footer'])$(n).replaceChildren();access=null;syncMenu();$('#scope').textContent='Sign in again through Staff home'}
let initialProof;
function readProof(){return document.cookie.split('; ').find(x=>x.startsWith('__Host-batlokoa_staff_csrf='))?.split('=')[1]}
setInterval(()=>{if(access&&readProof()!==initialProof)expire()},2000);
async function call(op,payload={},pdf=false,retry=true){
 const requested=generation;
 const proof=readProof();if(!initialProof)initialProof=proof;
 if(!proof||proof!==initialProof){expire();throw Error('Staff sign-in required.')}
 const file=payload.file;
 const route=op==='create-staff'?'../manage/members':file?'upload/'+payload.target+'/'+payload.choice:op;
 const headers={'Content-Type':file?file.type:'application/json','X-CSRF-Token':decodeURIComponent(proof)};
 if(file)headers['X-Account-Reference']=payload.confirm;
 const res=await fetch('./'+route,{method:'POST',credentials:'same-origin',cache:'no-store',redirect:'error',headers,body:file||JSON.stringify(payload),signal:AbortSignal.timeout(35000)});
 if(requested===generation && op.endsWith('-overview')){
   const ref=res.headers.get('X-Batlokoa-Request');
   if(ref)$('#receipt').textContent='Gateway '+res.status+' · Ref '+ref;
 }
 if(res.status===429 && retry && op.endsWith('-overview') && requested===generation){
   const seconds=Number(res.headers.get('Retry-After')||60);
   if(Number.isInteger(seconds)&&seconds>0&&seconds<=90){
     $('#notice').textContent='LoanHub is busy. Retrying this view in '+seconds+' seconds…';
     await new Promise(resolve=>setTimeout(resolve,seconds*1000));
     if(requested!==generation)return null;
     return call(op,payload,pdf,false);
   }
 }
 if(res.status===409&&op.endsWith('-overview'))throw Error('Records changed while loading. Refresh to try again.');
 if(res.status===401)expire();
 if(res.status===403){
 const reason=await res.json().catch(()=>null);
 if(reason?.code==='STAFF_IDENTITY_UNVERIFIED'){
 expire();
 $('#scope').textContent='Staff verification required';
 throw Error('LoanHub requires verification of your staff account before you can use lending. Contact your LoanHub platform administrator.');
 }
 }
 if(op==='verify-kyc'){
 if(res.status===409)throw Error('The record changed or is ineligible. Reopen KYC review and check the current status.');
 if(res.status===422)throw Error('Check the evidence reference and all four verification checks.');
 if(res.status===403)throw Error('An authorised company manager must verify this account. Check your role and branch.');
 }
 if(res.status===409&&op==='score')throw Error('Refresh the review and check consent, product, active policy and a fresh Experian report for this application.');
 if(res.status===409&&op==='register')throw Error('Check the directory for an existing national ID or phone number before trying again.');
 if(!res.ok)throw Error(({413:'File exceeds 5 MiB.',415:'Choose a PDF, PNG or JPEG.',401:'Session expired. Return to Staff home.',403:'Access denied for this role, branch or session.',404:'Record unavailable.',409:'LoanHub blocked this action. Refresh and check policy requirements.',422:'Check the amount, dates, reference and required fields.',429:'Please wait before trying again.',503:'Lending is unavailable for this deployment or session.'})[res.status]||'LoanHub did not confirm this request.');
 if(pdf){
  const blob=await res.blob();if(!['application/pdf','image/jpeg','image/png'].includes(blob.type))throw Error('Document unavailable.');
  const a=el('a');a.href=URL.createObjectURL(blob);a.download='Batlokoa-'+op+'.'+({'image/jpeg':'jpg','image/png':'png'}[blob.type]||'pdf');a.click();setTimeout(()=>URL.revokeObjectURL(a.href),10000);return
 }
 return res.json()
}
function details(obj){
 const list=el('dl');for(const [k,v] of Object.entries(obj)){
 if(k==='revision'||k==='id'||k==='schedule'||v==null)continue;
 list.append(el('dt',pretty(k)),el('dd',value(k,v)))
 }return list
}
function table(data,fields,action){
 const wrap=el('div','','scroll'),t=el('table'),h=t.createTHead().insertRow(),body=t.createTBody();
 const keys=fields.split(' ');for(const k of keys)h.append(el('th',pretty(k)));if(action)h.append(el('th','Actions'));
 for(const row of data){
 const tr=body.insertRow();
 for(const k of keys){const cell=tr.insertCell();cell.dataset.label=pretty(k);let v=value(k,row[k]);
 if(k==='status'){if(row.is_overdue)v+=' · Overdue';cell.append(el('span',v,'badge '+(row.is_overdue||v==='Overdue'?'late':['Active','Paid','Approved','Completed'].includes(v)?'good':'')))}
 else cell.textContent=v}
 if(action){const cell=tr.insertCell();cell.className='action';cell.append(action(row))}
 }wrap.append(t);return wrap
}
function show(title,...children){
 $('h2').textContent=title;panel.replaceChildren(...children);$('#alert').textContent='';
 if(!modal.open)modal.showModal();modal.scrollTop=0
}
$('#close').onclick=()=>{if(!posting)modal.close()};
modal.onclose=()=>{panel.replaceChildren();modal.querySelector("h2").textContent=''};
modal.oncancel=e=>{if(posting)e.preventDefault()};
function controls(...items){const d=el('div','','actions');d.append(...items.filter(Boolean));return d}
function draw(){
 const data=rows.filter(row=>(!filter||row.status===filter)&&(!query||Object.values(row).some(v=>typeof v==='string'&&v.toLowerCase().includes(query.toLowerCase()))));
 const metrics=$('#metrics');metrics.replaceChildren();
 function metric(label,val){const d=el('div','','metric');d.append(el('small',label),el('b',val));metrics.append(d)}
 metric('Records shown',data.length);
 if(view==='applications'){metric('Drafts shown',data.filter(r=>r.status==='draft').length);metric('Awaiting review',data.filter(r=>r.status==='submitted').length)}
 $('#records').replaceChildren(data.length?table(data,views[view][1],row=>button('Open',()=>openRow(row))):el('p','No matching records on this page.'));
}
async function load(initial=null){
 if(!access||posting)return;
 const gen=++generation;
 if(!initial)$('#receipt').textContent='';
 for(const k of ['#records','#toolbar','#metrics','footer'])$(k).replaceChildren();
 rows=[];$('#notice').className='';$('#notice').textContent='Loading…';
 $('h1').textContent=views[view][0];
 for(const n of $('nav').children)n.classList.toggle('active',n.dataset.view===view);
 syncMenu();
 if(view.startsWith('admin-'))return loadAdministration(gen);
 if(['dashboard','loans','overdue'].includes(view))return loadPortfolio(gen,initial);
 if(view==='reports'){reports();return}
 const data=await call(view,{page,search:serverQuery});if(gen!==generation)return;
 rows=data.rows;
 const search=el('input');search.type='search';search.placeholder=view==='clients'?'Name or account reference':'Filter records';search.value=view==='clients'?serverQuery:query;search.ariaLabel=search.placeholder;
 const tool=$('#toolbar');tool.append(search);
 if(view==='clients'){
 if(access.write)tool.append(button('Register client',registerClient,'primary'));
 const find=()=>{serverQuery=search.value.trim();return load()};
 tool.append(button('Find client',find,'primary'));search.onkeydown=e=>{if(e.key==='Enter')find().catch(message)}
 }else search.oninput=()=>{query=search.value.trim();draw()};
 if(view==='products'&&access.configure&&access.write)tool.append(button('New product',()=>form('Create inactive product',{},'new-product',[
  ['name','Product name'],select('choice','Calculation method',['micro_loan','simple_interest','flat_rate','compound_interest','reducing_balance','daily_accrual_reducing']),
  ['min_amount','Minimum amount','number'],['max_amount','Maximum amount','number'],['min_term_months','Minimum months','number'],['max_term_months','Maximum months','number'],
  ['interest_rate_percent','Interest rate (%)','number'],['processing_fee','Processing fee (LSL)','number']]),'primary'));
 const states=[...new Set(rows.map(r=>r.status).filter(Boolean))];
 if(states.length){const select=el('select');select.ariaLabel='Filter status';select.add(new Option('All statuses',''));for(const s of states)select.add(new Option(pretty(s),s));select.value=states.includes(filter)?filter:'';filter=select.value;select.onchange=()=>{filter=select.value;draw()};tool.append(select)}else filter='';
 const pages=view==='products';
 $('#notice').textContent=pages?'Page '+(page+1)+' · Metrics reflect the displayed records only.':data.at_limit?'LoanHub result limit reached. Some records may be omitted.':'';
 if(pages){if(page)$('footer').append(button('Previous',()=>{page--;filter=query='';return load()}));if(data.at_limit)$('footer').append(button('Next page',()=>{page++;filter=query='';return load()}))}
 draw()
}
function reports(){
 $('#notice').textContent='Select any date within the reporting week or month.';
 const d=el('input');d.type='date';d.ariaLabel='Reporting date';d.value=new Date().toISOString().slice(0,10);
 $('#records').append(d,controls(...['weekly','monthly','payments'].map(key=>button(key==='payments'?'Monthly payments PDF':pretty(key)+' cash statement PDF',()=>call(key==='payments'?key:'statement',{period:d.value,choice:key},true)))))
}
async function registerClient(){
 const branches=(await call('branches')).rows;
 if(!branches.length)throw Error('No active branch is available to this account.');
 form('Register client',{process:'Open a company account or link an existing client. Linking preserves existing profile details. LoanHub may accrue an opening fee. Customer sign-in requires separate verification.'},'register',[
 ['branch_id','Branch','select',branches.map(x=>[x.id,x.name])],
 ['national_id','National ID · 12 digits'],['first_name','First name'],['last_name','Surname'],
 ['date_of_birth','Date of birth','date'],select('gender','Gender',['female','male','other']),
 ['phone','Mobile number','tel'],['district','District'],['physical_address','Residential address'],
 select('employment_status','Employment',['employed','self_employed','unemployed','student','pensioner']),
 ['employer_name','Employer or business, if applicable'],['monthly_income','Monthly income (LSL)','number'],
 ['existing_loan_total','Outstanding loans (LSL)','number'],
 ['consent_to_share_profile','Client consented to sharing their profile','checkbox'],
 ['consent_to_credit_checks','Client consented to credit checks','checkbox'],
 ['acknowledged','I checked the identity and explained the applicable fees','checkbox']])
}
const documentTypes=['national_id','passport','payslip','bank_statement','proof_of_residence','employment_letter','cdas_affordability','loan_agreement','other'];
async function documents(row){
 const data=await call('documents',{target:row.id});
 const items=[details(row),data.rows.length?table(data.rows,'document_type reference created_at',
 item=>button('Download',()=>call('document',{target:row.id,quote:item.id},true))):el('p','No validated documents available.')];
 if(access.write)items.push(controls(button('Upload confidential file',()=>form('Upload document',row,'upload',[
 select('choice','Document type',documentTypes),['file','PDF, PNG or JPEG · up to 5 MiB','file'],
 ['acknowledged','I checked the client and have permission to upload this file','checkbox']
 ]),'primary')));
 show('Documents · '+row.full_name,...items)
}
async function underwriting(row){
 const data=await call('underwriting',{target:row.id});
 const items=[details(row),el('h3','Latest assessment'),data.latest?details(data.latest):el('p','No assessment recorded for this application.'),
 el('p','The policy score is advisory. Review affordability, conditions and committee requirements separately.')];
 if(access.write&&access.analyst&&row.application_type==='new_loan'&&['draft','submitted','under_review'].includes(row.status)){
 if(!data.policies.length)items.push(el('p','An active LoanHub credit policy is required.'));
 else items.push(controls(button('Assess affordability',()=>form('Assess and score',row,'score',[
 ['policy_id','Credit policy','select',data.policies.map(x=>[x.id,x.name+' · v'+x.version])],
 ['verified_income','Verified monthly net income (LSL)','number'],
 ['household_expenses','Monthly household expenses (LSL)','number'],
 ['existing_debt_installments','Monthly debt instalments (LSL)','number'],
 ['evidence','Budget evidence reference'],
 ['acknowledged','I checked the complete budget, credit consent and current bureau evidence','checkbox']
 ],{revision:data.revision}),'primary')))
 }
 show('Affordability and credit score',...items)
}
function form(title,row,op,fields,extra={}){
 const box=el('div'),inputs={},summary=details(row);
 const ref=row.contract_number||row.case_reference||row.application_reference||row.loan_reference||row.account_reference||row.name;
 for(const [k,label,kind,options] of fields){
 const input=el(kind==='select'?'select':kind==='textarea'?'textarea':'input');
 if(input.tagName==='INPUT')input.type=kind||'text';
 if(kind==='select'){input.add(new Option('Choose…',''));for(const [v,t] of options)input.add(new Option(t,v))}
 if(kind==='number'){input.min=['monthly_income','existing_loan_total','household_expenses','existing_debt_installments','processing_fee','interest_rate_percent'].includes(k)?'0':'0.01';input.step=k.endsWith('months')?'1':k==='interest_rate_percent'?'0.001':'0.01'}
 if(kind==='file')input.accept='application/pdf,image/jpeg,image/png';
 if(k==='national_id'){input.pattern='[0-9]{12}';input.inputMode='numeric'}
 if(k==='phone')input.pattern='([+]?266)?[0-9]{8}';
 if(k==='evidence'&&['score','verify-kyc'].includes(op))input.pattern='[A-Za-z0-9][A-Za-z0-9._\\/\\-]{3,119}';
 input.required=k!=='employer_name'&&!(op==='contract'&&k==='name');input.name=k;const l=el('label',label);l.append(input);box.append(l);inputs[k]=input
 }
 const data={target:row.id,confirm:ref,...extra};
 if(op==='verify-kyc')box.prepend(el('p','Review opens a confirmation screen. Select Confirm · Verify KYC there to save this verification.'));
 show(title,summary,box,controls(button('Review',async()=>{
 for(const [k,input] of Object.entries(inputs)){
 if(!input.reportValidity())return;
 if(input.type==='file'){
 const f=input.files[0];
 if(!['application/pdf','image/jpeg','image/png'].includes(f.type)||f.size>5242880||!f.size)throw Error('Choose a PDF, JPEG or PNG up to 5 MiB.');
 data.file=f;continue
 }
 data[k]=input.type==='checkbox'?input.checked:input.value.trim();
 }
 if(data.dates)data.dates=data.dates.split(/[\s,]+/);
 let preview;
 if(op==='repay'){
 preview=await call('preview',data);data.expected_balance=preview.loan_balance_after;
 if(preview.early_settlement_required||Number(preview.change_amount)>0){show('Review required',details(preview),el('p','Use the settlement process or enter the exact amount due.'));return}
 }
 if(['repay','disburse','settle'].includes(op))data.key=crypto.randomUUID();
 const visible=Object.fromEntries(Object.entries(data).filter(([k])=>!['target','key','quote','product'].includes(k)));
 for(const k of ['branch_id','policy_id'])if(inputs[k])visible[k]=inputs[k].selectedOptions[0].text;
 if(data.file)visible.file=data.file.name+' · '+Math.ceil(data.file.size/1024)+' KiB';
 if(inputs.product)visible.product=inputs.product.selectedOptions[0].text;
 const send=button('Confirm · '+title,async()=>{
 posting=true;$('#close').disabled=true;
 try{
 let payload=data;
 if(op==='register'){
 const {target,confirm,acknowledged,...registration}=data;
 payload={registration,acknowledged}
 }
 const result=await call(op,payload);
 if(op==='verify-kyc'){
 const saved=await call('kyc',{target:row.id});
 if(!verified(saved)||!saved.revision||saved.revision!==result.revision||saved.revision===data.revision){
 throw Error('LoanHub could not confirm the saved verification. Reopen KYC review before trying again.');
 }
 show('KYC saved',el('p','Verified account '+ref),details(saved),activationAction(row));
 return;
 }
 const items=[details(result)];
 if(op==='issue-access')items.push(el('p','Give this code privately to the verified customer in person. It expires in 10 minutes. Close this window after handover.'));
 if(op==='contract')items.push(controls(button('Download agreement PDF',()=>call('contract-pdf',{target:result.id},true),'primary')));
 if(op==='register')items.push(controls(button('Client documents',()=>documents(result),'primary')));
 if(op==='score')items.push(el('p','This advisory assessment does not approve or disburse a loan.'));
 show('LoanHub response',...items);
 }catch(e){
 if(access&&op==='verify-kyc')show('KYC save unconfirmed',el('p',ref),el('p',e.message),el('p','Check the current record before resubmitting.'),controls(button('Reopen client',()=>openRow(row))));
 else if(access)show('Check the record',el('p',e.message),el('p','If submission was interrupted, verify the record before trying again.'));
 else message(e)
 }finally{posting=false;$('#close').disabled=false;load().catch(message)}
 },'primary');
 show('Confirm action',details(visible),preview?details(preview):el('p','Review the reference and details before sending.'),controls(send,button('Cancel',()=>modal.close())))
 },'primary')))
}
const amount=['amount','Amount (LSL)','number'],reason=['note','Reason or review notes','textarea'];
const evidence=['evidence','Cash evidence reference'];
const select=(k,title,values)=>[k,title,'select',values.map(x=>[x,pretty(x)])];
function verified(review){
 return review.status==='verified'&&review.identity_verified===true&&review.address_verified===true&&review.phone_verified===true&&!!review.reviewed_at
}
function activationAction(r){
 return controls(button('Issue activation code',()=>form('Activate customer access',r,'issue-access',[
 ['acknowledged','I verified this customer in person and checked their registered phone and current KYC','checkbox']])))
}
async function openRow(r,fromClient=false){
 const view=fromClient?'loans':document.querySelector('nav .active').dataset.view;
 const a=access, target=r.id, actions=controls(), children=[details(r),actions];
 const add=(name,f)=>actions.append(button(name,f));
 const doc=(op,name)=>add(name,()=>call(op,{target},true));
 const act=(name,op,fields=[],extra={})=>add(name,()=>form(name,r,op,fields,extra));
 let title=r.case_reference||r.loan_reference||r.full_name||r.application_reference||r.name||r.contract_number;
 if(view==='clients'&&r.status==='active')add('Documents',()=>documents(r));
 if(!hostFrame&&view==='clients'&&r.status==='active')add('KYC review',async()=>{
 const review=await call('kyc',{target});
 const items=[details(r),details(review)];
 if(verified(review)){
 if(a.verify_kyc)items.push(activationAction(r))
 }else if(review.status==='verified'){
 items.push(el('p','The KYC record is incomplete. Request a compliance review before activation.'))
 }else if(review.eligible===true&&a.verify_kyc){
 items.push(el('p','Verify only after checking the supporting records. Enter the case reference without personal details.'),
 controls(button('Record verification',()=>form('Verify KYC',r,'verify-kyc',[
 ['evidence','Evidence reference (4–120 characters, e.g. CASE-1234)'],
 ['identity_verified','I checked identity documents','checkbox'],
 ['address_verified','I confirmed the current address','checkbox'],
 ['phone_verified','I confirmed the phone number','checkbox'],
 ['screening_clear','I reviewed screening and found no unresolved alerts','checkbox']
 ],{revision:review.revision}))));
 }else if(review.status!=='verified')items.push(el('p','Refer this review to an authorised manager or compliance officer.'));
 show('KYC · '+r.full_name,...items)
 });
 if(view==='clients'&&a.verify_kyc){
 add('Revoke portal access',()=>form('Revoke portal access',r,'revoke-access',[
 ['acknowledged','Disable customer access and outstanding codes. Recovery requires review.','checkbox']]));
 }
 if(view==='clients')add('Client loans',async()=>{
 const data=await call('client-loans',{target});
 show('Loans · '+r.full_name,data.rows.length?table(data.rows,views.loans[1],loan=>button('Open',()=>openRow(loan,true))):el('p','No loans on this account.'))
 });
 if(view==='clients'&&a.write&&r.status==='active')add('New application',async()=>{
 const products=(await call('products')).rows.filter(p=>p.is_active);
 if(!products.length)throw Error('No active products available.');
 form('Create draft',r,'create',[['product','Product','select',products.map(p=>[p.id,p.name+' · '+money(p.min_amount)+' – '+money(p.max_amount)+' · '+p.min_term_months+'–'+p.max_term_months+' months'])],amount,['note','Loan purpose','textarea'],['dates','Each due date (YYYY-MM-DD, one per line)','textarea']])
 });
 if(view==='applications'){
 if(r.channel==='credit_origination')add('Affordability and credit score',()=>underwriting(r));
 if(r.channel==='credit_origination')add('Check KYC and exposure',async()=>show('Application checks',details(await call('workspace',{target}))));
 if(a.write&&r.status==='draft'&&r.channel==='credit_origination')act('Submit for review','submit');
 if(a.write&&['submitted','under_review'].includes(r.status)){
 if(r.status==='submitted')act('Start review','review',[reason]);
 if(a.analyst&&r.credit_committee_required)act('Send to committee','intake');
 if(a.voter){if(r.application_type==='new_loan')act('Approve loan','approve',[amount,reason]);act('Reject application','reject',[reason])}
 }}
 if(view==='cases'){
 doc('memo','Credit memo PDF');
 if(a.write&&!r.final_decision){
 if(a.analyst)act('Record assessment','assessment',[select('risk','Risk grade',['low','medium','high','critical']),select('choice','Recommendation',['approve','refer','reject']),reason]);
 if(a.voter){act('Cast vote','vote',[select('choice','Decision',['approve','reject','abstain']),reason]);act('Finalize from votes','finalize',[reason])}
 }}
 if(view==='products'&&a.configure&&a.write)act(r.is_active?'Deactivate product':'Activate product',r.is_active?'deactivate':'activate');
 if(view==='contracts'){
 doc('contract-pdf','Contract PDF');
 if(a.write&&a.wide&&a.voter&&r.status==='borrower_signed')add('Review for countersignature',async()=>{
 const data=await call('company-review',{target});
 const bytes=Uint8Array.from(atob(data.pdf),ch=>ch.charCodeAt(0));
 const link=el('a');link.href=URL.createObjectURL(new Blob([bytes],{type:'application/pdf'}));
 link.download='Agreement-v'+r.version+'.pdf';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000);
 form('Countersign agreement',r,'company-sign',[
 ['name','Your registered full name'],
 ['acknowledged','I reviewed this downloaded agreement and sign it electronically for the company. This does not authorise payment.','checkbox']
 ],{quote:data.review_id,version:r.version})
 })
 }
 if(['loans','overdue'].includes(view)){
 children.push(el('h3','Current repayment schedule'),table(r.schedule,'installment_number due_date total_due paid_amount status',a.write&&a.lender?i=>['paid','waived'].includes(i.status)?el('span','—'):button('Change date',()=>form('Change instalment '+i.installment_number,r,'reschedule',[['period','Agreed due date','date'],['note','Agreement note','textarea']],{quote:i.id})):null));
 for(const op of ['loan-information','repayment-schedule','payment-history'])doc(op,pretty(op.replaceAll('-',' '))+' PDF');
 add('Receipts',async()=>{const x=await call('receipts',{target});show('Payment receipts',x.rows.length?table(x.rows,'receipt_number payment_method amount completed_at',item=>button('PDF',()=>call('receipt-pdf',{target,quote:item.payment_id},true))):el('p','No receipts recorded.'))});
 if(r.status==='approved'){
 add('Payout checks',async()=>show('Payout checks',details(await call('integrity',{target}))));
 if(a.write&&a.lender)act('Generate loan agreement','contract',[['name','Witness name, if applicable'],['acknowledged','I checked the approved terms and schedule. Generate the standard agreement without a debit mandate.','checkbox']]);
 if(a.cash&&a.finance)act('Record cash payout','disburse',[amount,evidence,['acknowledged','I verified the signed agreement and cash payout.','checkbox']])
 }
 if(a.finance)add('Pending settlement',async()=>{
 const {review}=await call('pending',{target});if(!review){show('Settlement review',el('p','No pending request.'));return}
 const buttons=controls();for(const choice of ['confirm','reject'])if(a.cash&&review['can_'+choice])buttons.append(button(pretty(choice),()=>form(pretty(choice)+' settlement',r,'decide',[['evidence','Full receipt number'],reason],{quote:review.approval_id,choice})));
 const {approval_id,...summary}=review;show('Settlement review',details(summary),buttons)
 });
 if(a.finance)add('Settlement history',async()=>{
 const x=await call('settlements',{target});show('Settlement history',x.rows.length?table(x.rows,'settlement_date settlement_amount status',q=>button('View',()=>{
 const settle=button('Record cash settlement',()=>form('Record cash settlement',r,'settle',[amount,evidence,reason,['acknowledged','Borrower agreed and I received the exact cash amount.','checkbox']],{quote:q.id}));
 show('Settlement',details(q),a.cash&&q.status==='quoted'?settle:el('p',''))
 })) : el('p','No quotes recorded.'))});
 if(['active','defaulted'].includes(r.status)){
 if(a.cash&&a.cashier)act('Record repayment','repay',[amount,evidence,['acknowledged','I received this cash payment.','checkbox']]);
 if(a.cash&&a.finance)act('Quote early settlement','quote')
 }}
 show(title,...children)
}
function applyAccess(current){
 access=current;
 $('nav').replaceChildren();
 if(hostFrame){
   access.cash=false;
   access.verify_kyc=false;
 }
 $('#scope').textContent=pretty(access.role.toLowerCase())+' · '+(access.wide?'All branches':'Assigned branch')+(!access.write&&!access.cash?' · Read only':'');
 for(const [k,[title]] of Object.entries(views)){
 if(['admin-branches','admin-staff'].includes(k)&&!access.wide&&access.role!=='BRANCH_MANAGER')continue;
 if(k==='contracts'&&!access.wide)continue;
 if(!access.lender&&!['dashboard','loans','overdue','reports','admin-roles'].includes(k))continue;
 const b=button(title,()=>{view=k;page=0;query=filter=serverQuery='';portfolioFilters=null;return load()});b.dataset.view=k;$('nav').append(b)
 }
 for(const n of $('nav').children)n.classList.toggle('active',n.dataset.view===view);
 syncMenu();
}
async function start(){
 $('#notice').textContent='Loading dashboard…';
 const gen=generation;
 const data=await call('dashboard-overview');
 if(gen!==generation || !data)return;
 applyAccess(data.access);
 await load(data)
}
const reloadButton=$('#reload');
async function refreshView(){
 if(posting||modal.open||reloadButton.disabled)return;
 if(!access){location.reload();return}
 reloadButton.disabled=true;
 try{await load()}catch(e){message(e)}finally{reloadButton.disabled=false}
}
reloadButton.onclick=refreshView;
if(hostFrame)hostFrame.addEventListener('batlokoa-refresh',refreshView);
window.addEventListener('pageshow',e=>{if(e.persisted)location.reload()});
start().catch(message)
