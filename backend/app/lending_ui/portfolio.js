'use strict';

let portfolioFilters = null;

// One authenticated request per LoanHub page. Never publish partial financial totals.
async function portfolioPages(op, gen) {
  const result = [], seen = new Set();
  let date;
  for (let index = 0; index <= 10000; index++) {
    if (gen !== generation) return;
    const batch = await call(op, {page:index});
    if (gen !== generation) return;
    if (index && batch.as_of !== date) break;
    if (op==='portfolio' && !batch.as_of) throw Error('Portfolio date unavailable.');
    date = batch.as_of;
    for (const row of batch.rows) {
      if (seen.has(row.id)) throw Error('Records changed while loading. Refresh to try again.');
      seen.add(row.id);
      result.push(row);
    }
    if (!batch.at_limit) return {items:result, date};
    if (op === 'portfolio') $('#notice').textContent = 'Loading portfolio · '+result.length+' loans read…';
  }
  throw Error('Could not load a complete portfolio. Refresh to try again.');
}

function portfolioTotal(items, key) {
  const cents = items.reduce((n, item) => n + BigInt(item[key].replace('.', '')), 0n);
  const abs = cents < 0n ? -cents : cents;
  return (cents < 0n ? '−M ' : 'M ') + (abs/100n).toLocaleString('en-LS') + '.' +
    String(abs%100n).padStart(2,'0');
}

function exportPortfolio(items, date) {
  const fields = ['loan_reference','folio_number','branch','status','principal_amount','amount_paid',
    'balance','is_overdue','days_late','next_due','maturity_date','risk_level','origination_channel'];
  function cell(value) {
    const raw = String(value ?? '').replace(/[\r\n\t]/g,' ');
    const safe = /^\s*[=+@\-]/.test(raw) ? "'"+raw : raw;
    return '"'+safe.replaceAll('"','""')+'"';
  }
  const csv = [fields.join(','), ...items.map(row=>fields.map(k=>cell(row[k])).join(','))].join('\r\n');
  const link = el('a');
  link.href = URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
  link.download = 'Batlokoa-portfolio-'+date+'.csv';
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),30000);
}

async function loadPortfolio(gen) {
  const dashboard = view === 'dashboard';
  const managers = access.wide && access.lender;
  let loans, directory, coverage, date;
  try {
    const optional = async op => {
      try { return (await portfolioPages(op,gen))?.items; }
      catch (error) {
        if (!access) throw error;
        return null;
      }
    };
    const book = await portfolioPages('portfolio', gen);
    if (gen !== generation) return;
    loans = book.items;
    date = book.date;
    directory = await optional('branch-directory');
    if (dashboard && managers) coverage = await optional('staff-coverage');
  } catch (error) {
    if (gen === generation || !access) message(error);
    return;
  }
  if (gen !== generation || !access) return;

  const branches = new Map((directory || []).map(b=>[b.id,b.name+(b.active?'':' (inactive)')]));
  const branchKey = r=>r.branch_id || 'none';
  for (const r of [...loans,...(coverage || [])]) {
    const id = branchKey(r);
    if (!branches.has(id)) branches.set(id, id==='none'?'Unassigned':'Branch '+id.slice(0,8));
    r.branch = branches.get(id);
  }
  const dueSoon = r=>r.next_due && r.next_due>=date && Date.parse(r.next_due)-Date.parse(date)<7*86400000;
  const live = r=>['active','defaulted'].includes(r.status);
  const age = r=>!r.days_late?'Unknown':r.days_late<=30?'1–30':r.days_late<=60?'31–60':r.days_late<=90?'61–90':'91+';
  const ages = ['1–30','31–60','61–90','91+','Unknown'];
  const tool = $('#toolbar'), records = $('#records'), metrics = $('#metrics'), footer = $('footer');
  function choice(title, options) {
    const field = el('select');
    field.ariaLabel = title;
    for (const [id,label] of options) field.add(new Option(label,id));
    field.onchange = reset;
    return field;
  }
  const branch = choice('Filter branch', [['',access.wide?'All branches':'Assigned branch'], ...branches]);
  const search = el('input');
  search.type='search';
  search.placeholder=search.ariaLabel='Loan reference or folio';
  search.oninput=reset;
  function dimension(key,title,allLabel) {
    const options = [...new Set(loans.map(r=>r[key]).filter(Boolean))].sort();
    return choice(title,[['',allLabel], ...options.map(s=>[s,pretty(s)])]);
  }
  const status = dimension('status','Filter status','All statuses');
  const risk = dimension('risk_level','Filter risk','All risk levels');
  const channel = dimension('origination_channel','Filter channel','All channels');
  const segment = choice('Filter due dates', [
    ['','All due dates'],['late','LoanHub overdue'],['soon','Due in next 7 days'],
    ...ages.map(a=>[a,a==='Unknown'?'Overdue · date unknown':a+' days late'])
  ]);
  const order = choice('Sort loans',[['latest','Newest first'],['balance','Largest balance'],['late','Longest overdue'],['next_due','Next due first'],['maturity_date','Maturing first']]);
  const filters = [branch,status,segment,risk,channel,order];
  const all = view==='overdue'?loans.filter(r=>r.is_overdue):loans;
  let offset=0, filtered=[];
  function reset() { offset=0; render(); }
  function drill(id='', bucket='', state='') {
    view = 'loans';
    $('h1').textContent = views.loans[0];
    for (const n of $('nav').children) n.classList.toggle('active',n.dataset.view===view);
    syncMenu();
    branch.value=id;
    segment.value=bucket;
    status.value=state;
    setupList();
  }
  function setupList() {
    const download=button('Export CSV',()=>exportPortfolio(filtered,date));
    download.dataset.export='csv';
    tool.replaceChildren(search,...filters,button('Reset filters',()=>{
      search.value='';
      for(const item of filters) item.selectedIndex=0;
      reset();
    }),download);
    tool.append(button('Find exact reference',async()=>{
      const ref=search.value.trim();
      if(!ref)throw Error('Enter a full loan reference.');
      const result=await call('reference',{search:ref});
      if(gen===generation)await openRow(result,true);
    }));
    reset();
  }
  function card(title, val, note) {
    const node=el('div','','metric');
    node.append(el('small',title),el('b',String(val)),el('small',note));
    metrics.append(node);
  }
  function render() {
    if(gen!==generation)return;
    portfolioFilters = {view, term:search.value, values:filters.map(f=>f.value)};
    const overview=view==='dashboard';
    const term=search.value.trim().toLowerCase();
    filtered=all.filter(r=>(!branch.value||branchKey(r)===branch.value) &&
      (!status.value||status.value===r.status) &&
      (!risk.value||risk.value===r.risk_level) &&
      (!channel.value||channel.value===r.origination_channel) &&
      (!term||[r.loan_reference,r.folio_number].some(s=>s?.toLowerCase().includes(term))) &&
      (!segment.value||(segment.value==='soon'?dueSoon(r):r.is_overdue &&
        (segment.value==='late'||age(r)===segment.value))));
    const key=order.value;
    if(key==='balance')filtered.sort((a,b)=>Number(b.balance)-Number(a.balance));
    else if(key==='late')filtered.sort((a,b)=>(b.days_late||0)-(a.days_late||0));
    else if(key!=='latest')filtered.sort((a,b)=>(a[key]||'~').localeCompare(b[key]||'~'));
    const book=filtered.filter(live), late=filtered.filter(r=>r.is_overdue);
    metrics.replaceChildren();
    records.replaceChildren();
    footer.replaceChildren();
    card('Loans',filtered.length,book.length+' active or defaulted');
    card('Outstanding',portfolioTotal(book,'balance'),'Active and defaulted');
    card('Overdue exposure',portfolioTotal(late,'balance'),late.length+' flagged by LoanHub');
    card('Due in 7 days',filtered.filter(dueSoon).length,'Loans with instalments');
    $('#notice').textContent = 'LoanHub · '+date+' (Lesotho) · '+filtered.length+' of '+all.length+
      ' loans · '+(access.cash?'Cash mode enabled':'Cash operations disabled')+
      (!directory?' · Branch names unavailable':'');
    if(overview) return overviewPanels(book,late);
    const summary=el('div','','portfolio-summary');
    summary.append(el('strong','Principal '+portfolioTotal(filtered,'principal_amount')),
      el('strong','Paid '+portfolioTotal(filtered,'amount_paid')),el('span','Across all matches'));
    records.append(summary);
    tool.querySelector('[data-export]').disabled=!filtered.length;
    if(!filtered.length) { records.append(el('p','No loans match these filters.')); return; }
    const fields='loan_reference branch status balance '+(view==='overdue'?'days_late':'next_due')+' maturity_date';
    records.append(table(filtered.slice(offset,offset+25),fields,r=>button('Open',async()=>{
      const detail=await call('portfolio-detail',{target:r.id});
      if(gen===generation)await openRow(detail,true);
    })));
    if(offset)footer.append(button('Previous',()=>{offset-=25;render()}));
    footer.append(el('span',(offset+1)+'–'+Math.min(offset+25,filtered.length)+' of '+filtered.length));
    if(offset+25<filtered.length)footer.append(button('Next page',()=>{offset+=25;render()}));
  }
  const queues = el('div','','overview-grid');
  async function queueSummary(op,title,key) {
    const box=el('section','','breakdown');
    const heading=el('h3',title);
    box.append(heading,el('small','Loading…'));
    queues.append(box);
    try {
      const summary=await call(op);
      if (gen!==generation) return;
      box.replaceChildren(heading);
      if(summary.at_limit) box.append(el('small','LoanHub limit reached · latest records only'));
      if(!Object.keys(summary.counts).length)box.append(el('small','No records.'));
      for(const [label,count] of Object.entries(summary.counts)){
        box.append(button(pretty(label)+' · '+count,()=>{
          view=key;
          page=0;
          query=serverQuery='';
          filter=label;
          portfolioFilters=null;
          return load();
        },'queue-link'));
      }
    } catch(error) {
      if(!access)message(error);
      else if(gen===generation)box.replaceChildren(heading,el('small','Summary unavailable. Refresh to retry.'));
    }
  }
  function overviewPanels(book,late) {
    const group=el('div','','overview-grid');
    function breakdown(title, buckets, subset, select) {
      const box=el('section','','breakdown');
      box.append(el('h3',title));
      const totals=buckets.map(label=>subset(label).length);
      buckets.forEach((label,i)=>{
        const row=button('',()=>select(label),'distribution');
        const bar=el('meter');
        bar.min=0;bar.max=Math.max(1,...totals);bar.value=totals[i];
        bar.ariaLabel=label;
        row.append(el('span',pretty(label)),bar,el('strong',String(totals[i])));
        box.append(row);
      });
      if(!buckets.length)box.append(el('small','No loans in this scope.'));
      group.append(box);
    }
    breakdown('Loans by status',[...new Set(filtered.map(r=>r.status))].sort(),
      label=>filtered.filter(r=>r.status===label),label=>drill(branch.value,'',label));
    breakdown('Days overdue',ages,label=>late.filter(r=>age(r)===label),label=>drill(branch.value,label));
    records.append(group,el('small','Overdue exposure is the full balance of flagged loans. Age uses the oldest unpaid instalment on the current schedule.'));
    const shownBranches=(directory||[]).filter(b=>!branch.value||branch.value===b.id);
    records.append(el('h3','Branch coverage'));
    if(shownBranches.length)records.append(el('small',shownBranches.filter(b=>b.active).length+
      ' active of '+shownBranches.length+' branches · Outstanding includes active and defaulted loans'));
    if(managers && !coverage)records.append(el('p','Staff coverage unavailable. Refresh to retry.'));
    const groups=[...branches].filter(([id])=>!branch.value||branch.value===id).map(([id,name])=>{
      const at=r=>branchKey(r)===id;
      const staff=(coverage||[]).filter(at);
      return {id,branch:name,loans:filtered.filter(at).length,overdue:late.filter(at).length,
        outstanding:portfolioTotal(book.filter(at),'balance'),
        active_staff:staff.filter(r=>r.active).length+' / '+staff.length};
    });
    if(groups.length)records.append(table(groups,'branch loans overdue outstanding'+(coverage?' active_staff':''),
      row=>button('View loans',()=>drill(row.id))));
    else records.append(el('p','No branches available.'));
    if(coverage) {
      const members=coverage.filter(r=>!branch.value||branchKey(r)===branch.value);
      const roles=[...new Set(members.map(r=>r.role))].sort();
      records.append(el('h3','Staff by role'),el('small','Active memberships / total memberships'));
      const chips=el('div','','portfolio-summary');
      for(const role of roles){
        const team=members.filter(r=>r.role===role);
        chips.append(el('span',pretty(role.toLowerCase())+' · '+team.filter(r=>r.active).length+' / '+team.length,'badge'));
      }
      if(!members.length)chips.append(el('small','No staff assigned.'));
      records.append(chips);
    }
    if(access.lender && !branch.value)records.append(el('h3','Review queues'),queues);
    const links=controls();
    for(const key of ['clients','applications','cases','products','contracts','reports','admin-branches','admin-staff','admin-roles']){
      const nav=$('nav [data-view="'+key+'"]');
      if(nav)links.append(button(views[key][0]+' →',()=>nav.click()));
    }
    records.append(el('h3','Company tools'),links);
  }
  if(portfolioFilters?.view===view){
    search.value=portfolioFilters.term;
    filters.forEach((field,index)=>{
      const saved=portfolioFilters.values[index];
      if(saved && !Array.from(field.options).some(o=>o.value===saved)){
        field.add(new Option('Previous filter unavailable',saved));
      }
      field.value=saved;
    });
  }
  if(dashboard){
    if(access.lender){
      queueSummary('application-summary','Applications','applications');
      queueSummary('committee-summary','Credit committee','cases');
    }
    tool.append(branch,button('View portfolio',()=>drill(branch.value),'primary'),
      button('Review overdue',()=>drill(branch.value,'late')),
      button('Upcoming instalments',()=>drill(branch.value,'soon')));
    render();
  }else setupList();
}
