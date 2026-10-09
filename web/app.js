const $ = id => document.getElementById(id);
const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let data = {profiles:[], articles:[], job:{}}, chosen = new Set(), selected = new Set(), page = 0, loaded = false, polling = false;
const size = 30;
const sciteBadge = a => a.scite_indicator
 ? `<span class="scite-badge maturity-${escape(a.scite_indicator.maturity)}" title="${escape(a.scite_indicator.tooltip)}">${escape(a.scite_indicator.label)}</span>`
 : '<span class="metadata" title="No timestamped SciRate observation. Refresh with the collector.">—</span>';
const complete = e => e && e.confidence != null && e.context != null;
const fixed = n => n == null ? '—' : n.toFixed(2);
const displayScore = e => !e ? '—' : e.uncertainty==null ? fmt(e.score) : `${fmt(e.mean)} ± ${fmt(e.uncertainty)}`;
const meanScore = (a,p) => a.evaluations[p]?.mean ?? a.scores[p];
let reviewId=null;
const fmt = value => value === null || value === undefined ? '—' : value.toFixed(1);
function notice(message, error=false){$('notice').textContent=message; $('notice').classList.toggle('error',error);}
async function api(path, body){
 const response = await fetch(path,body === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json','X-Veille-Token':document.querySelector('meta[name="veille-token"]').content},body:JSON.stringify(body)});
 const result=await response.json(); if(!response.ok) throw new Error(result.error || 'Server error.'); return result;
}
function profiles(){
 $('people-chips').innerHTML=[...chosen].map(name=>`<button class="person-chip" data-remove-person="${escape(name)}" aria-label="Remove ${escape(name)}">${escape(name)} <span aria-hidden="true">×</span></button>`).join('');
 $('people-options').innerHTML=data.profiles.filter(p=>!chosen.has(p.name)).map(p=>`<option value="${escape(p.name)}"></option>`).join('');
 $('people-chips').querySelectorAll('[data-remove-person]').forEach(el=>el.onclick=()=>{
  chosen.delete(el.dataset.removePerson);page=0;profiles();render();
 });
}
function addPerson(){
 const value=$('people-search').value.trim();
 if(!value)return;
 const person=data.profiles.find(p=>p.name.toLowerCase()===value.toLowerCase());
 if(!person){$('people-error').textContent='Choose a person from the suggestions.';return;}
 chosen.add(person.name);$('people-search').value='';$('people-error').textContent='';page=0;profiles();render();
}
function lists(){
 const previous=$('list-filter').value;
 const options=(data.lists??[]).map(l=>`<option value="${l.id}">${escape(l.name)} (${l.count})</option>`).join('');
 $('list-filter').innerHTML='<option value="">All papers</option>'+options;
 $('list-filter').value=(data.lists??[]).some(l=>String(l.id)===previous)?previous:'';
}
const filterScore = (a,p) => $('score-basis').value==='upper' ? a.evaluations[p]?.upper : meanScore(a,p);

function filtered(){
 const term=$('search').value.toLowerCase().trim(), category=$('category').value;
 const min=$('min').value,max=$('max').value, people=[...chosen];
 return data.articles.filter(a=>{
  if($('list-filter').value && !(a.list_ids??[]).includes(Number($('list-filter').value)))return false;
  if(term && ![a.title,a.abstract,a.arxiv_id,...a.authors].join(' ').toLowerCase().includes(term))return false;
  if($('from').value && a.date<$('from').value)return false;
  if($('to').value && a.date>$('to').value)return false;
  if(category && !a.categories.includes(category))return false;
  if($('scites-min').value!=='' && (a.scites==null || a.scites<Number($('scites-min').value)))return false;
  const maturity=$('maturity').value;
  if(maturity && (a.scite_indicator?.maturity ?? 'unknown')!==maturity)return false;
  const scores=people.map(p=>filterScore(a,p)), existing=scores.filter(s=>s!=null);
  const hasScore=people.some(p=>meanScore(a,p)!=null);
  const state=$('scored').value;
  if(state!=='all' && !people.length)return false;
  if(state==='missing' && hasScore)return false;
  if(state==='existing' && !hasScore)return false;
  if(min!=='' || max!==''){
   const matches=s=>s!=null && s>=(min===''?0:Number(min)) && s<=(max===''?100:Number(max));
   if(!people.length || !($('match').value==='all' ? scores.every(matches) : scores.some(matches)))return false;
  }
  return true;
 }).sort((a,b)=>{
  if($('sort').value==='title')return a.title.localeCompare(b.title);
  if($('sort').value==='score'){
   const highest=a=>!people.length ? -1 : $('match').value==='all' ? Math.min(...people.map(p=>filterScore(a,p)??-1)) : Math.max(-1,...people.map(p=>filterScore(a,p)??-1));
   return highest(b)-highest(a)||b.date.localeCompare(a.date);
  }
  if($('sort').value==='scites')return (b.scites??-1)-(a.scites??-1)||b.date.localeCompare(a.date);
  if($('sort').value==='maturity'){
   const rank=a=>({A:3,B:2,C:1}[a.scite_indicator?.maturity]??0);
   return rank(b)-rank(a)||(b.scites??-1)-(a.scites??-1)||b.date.localeCompare(a.date);
  }
  return b.date.localeCompare(a.date)||b.arxiv_id.localeCompare(a.arxiv_id);
 });
}
function render(){
 const rows=filtered(), people=data.profiles.filter(p=>chosen.has(p.name));
 const pages=Math.max(1,Math.ceil(rows.length/size));page=Math.min(page,pages-1);
 $('count').textContent=`${rows.length} / ${data.articles.length}`;
 $('head').innerHTML=`<tr><th>Select</th><th>Paper</th><th>Published</th><th>Scites</th><th>Categories</th>${people.map(p=>`<th>${escape(p.name)} / 100</th>`).join('')}</tr>`;
 $('papers').innerHTML=rows.slice(page*size,(page+1)*size).map(a=>`<tr><td><input aria-label="Select ${escape(a.arxiv_id)}" data-id="${escape(a.arxiv_id)}" type="checkbox" ${selected.has(a.arxiv_id)?'checked':''}></td><td class="title"><button data-detail="${escape(a.arxiv_id)}">${richText(a.title,true,true)}</button><div class="metadata">${escape(a.arxiv_id)} · ${escape(a.authors.slice(0,3).join(', '))}${a.authors.length>3?'…':''}</div></td><td>${escape(a.date)}</td><td>${sciteBadge(a)}</td><td>${a.categories.map(escape).join(', ')}</td>${people.map(p=>{const e=a.evaluations[p.name];return `<td><span class="score">${displayScore(e)}</span>${e?`<div class="metadata">${e.context!=null&&e.context<data.min_context?'Needs context':!complete(e)?'Incomplete':e.confidence<data.min_confidence?'Low confidence':''}</div><button class="text-button" data-more="${escape(a.arxiv_id)}" data-person="${escape(p.name)}">Details</button>`:''}</td>`;}).join('')}</tr>`).join('') || `<tr><td colspan="${5+people.length}" class="empty">No papers match these filters.</td></tr>`;
 $('papers').querySelectorAll('[data-id]').forEach(el=>el.onchange=()=>{el.checked?selected.add(el.dataset.id):selected.delete(el.dataset.id);selection();});
 $('papers').querySelectorAll('[data-detail]').forEach(el=>el.onclick=()=>detail(el.dataset.detail));
 $('papers').querySelectorAll('[data-more]').forEach(el=>el.onclick=()=>more(el.dataset.more,el.dataset.person));
 $('page').textContent=`Page ${page+1} / ${pages}`;$('prev').disabled=page===0;$('next').disabled=page>=pages-1;
 selection();
}
function selection(){
 const visible=new Set(filtered().map(a=>a.arxiv_id));
 const hidden=[...selected].filter(uid=>!visible.has(uid)).length;
 let pairs=0;
 data.articles.filter(a=>selected.has(a.arxiv_id)).forEach(a=>chosen.forEach(p=>{if($('force').checked || !complete(a.evaluations[p]))pairs++;}));
 $('selection').textContent=`${selected.size} selected papers${hidden?` (${hidden} outside current filters)`:''} · ${chosen.size} people · ${pairs} evaluations`;
 $('save-list').disabled=!selected.size;
 $('remove-list').hidden=!$('list-filter').value;
 $('remove-list').disabled=!data.articles.some(a=>selected.has(a.arxiv_id) && (a.list_ids??[]).includes(Number($('list-filter').value)));
 $('run').disabled=!pairs || data.job.status==='running' || !!data.model_error;
 if(data.model_error)notice(data.model_error,true);
}
function detail(uid){
 const a=data.articles.find(a=>a.arxiv_id===uid);
 $('detail-content').innerHTML=`<h2>${richText(a.title,true)}</h2><p>${escape(a.authors.join(', '))}</p><p>${escape(a.date)} · ${a.categories.map(escape).join(', ')} · <a href="https://arxiv.org/abs/${escape(uid)}" target="_blank" rel="noopener">arXiv ${escape(uid)}</a></p><div class="abstract rich-text">${richText(a.abstract)}</div><h3>Version history</h3>${a.history.length?`<table><tr><th>Person</th><th>Score / 100</th><th>Confidence</th><th>Context</th><th>Version</th><th>Evaluated (UTC)</th></tr>${a.history.map(h=>`<tr><td>${escape(h.person)}</td><td>${fmt(h.score)}</td><td>${fixed(h.confidence)}</td><td>${fixed(h.context)}</td><td>${escape(h.version.slice(0,10))}</td><td>${escape(h.date)}</td></tr>`).join('')}</table>`:'<p>No evaluations saved.</p>'}`;
 $('detail').showModal();
}
async function refresh(){
 try{
  const next=await api('/api/data');data=next;
  if(!loaded){data.profiles.forEach(p=>chosen.add(p.name));loaded=true;}
  const names=new Set(data.profiles.map(p=>p.name));chosen=new Set([...chosen].filter(p=>names.has(p)));
  const ids=new Set(data.articles.map(a=>a.arxiv_id));selected=new Set([...selected].filter(uid=>ids.has(uid)));
  const old=$('category').value,categories=[...new Set(data.articles.flatMap(a=>a.categories))].sort();
  $('category').innerHTML='<option value="">All</option>'+categories.map(c=>`<option value="${escape(c)}">${escape(c)}</option>`).join('');$('category').value=categories.includes(old)?old:'';
  profiles();lists();render();
  if(!data.model_error && data.job.status!=='idle')notice(`${data.job.message} ${data.job.done}/${data.job.total} papers · ${data.job.scores} evaluations saved. Input tokens: ${data.job.input_tokens ?? 'unavailable'}.`,data.job.status==='error');
  if(data.job.status==='running'&&!polling){polling=true;setTimeout(async()=>{polling=false;await refresh();},2000);}
 }catch(e){notice(e.message,true);}
}
['search','from','to','category','scored','min','max','sort','scites-min','maturity','match','score-basis','list-filter'].forEach(id=>{const update=()=>{page=0;render();};$(id).oninput=update;$(id).onchange=update;});
$('people-add').onclick=addPerson;
$('people-search').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();addPerson();}};
$('people-search').onchange=()=>{if(data.profiles.some(p=>p.name.toLowerCase()===$('people-search').value.trim().toLowerCase()))addPerson();};
$('people-all').onclick=()=>{chosen=new Set(data.profiles.map(p=>p.name));page=0;profiles();render();};
$('people-none').onclick=()=>{chosen.clear();page=0;profiles();render();};
$('force').onchange=selection;
$('select-all').onclick=()=>{filtered().forEach(a=>selected.add(a.arxiv_id));render();};
$('clear').onclick=()=>{selected.clear();render();};
$('prev').onclick=()=>{page--;render();};$('next').onclick=()=>{page++;render();};
$('close').onclick=()=>$('detail').close();$('refresh').onclick=refresh;
$('run').onclick=async()=>{
 try{
  const review=await api('/api/review',{persons:[...chosen],ids:[...selected],force:$('force').checked});
  reviewId=review.review_id;
  $('review-content').innerHTML=`<p>${review.papers} selected papers · People: ${review.persons.map(escape).join(', ')}</p><p>${review.force?'Existing evaluations will be recalculated.':'Complete existing evaluations will be reused.'}</p>`;
  $('review').showModal();
 }catch(e){notice(e.message,true);}
};
$('cancel-review').onclick=()=>{reviewId=null;$('review').close();};
$('confirm-run').onclick=async()=>{
 $('confirm-run').disabled=true;
 try{await api('/api/run',{review_id:reviewId});reviewId=null;$('review').close();await refresh();}
 catch(e){$('review').close();notice(e.message,true);}
 finally{$('confirm-run').disabled=false;}
};
function more(uid,person){
 const a=data.articles.find(a=>a.arxiv_id===uid),e=a.evaluations[person];
 const levels=[
  'Different scientific problem; no identifiable connection.',
  'Broad research area shared; contribution does not address the research questions.',
  'Method or result could apply indirectly to a research question.',
  'Main contribution directly addresses a research question.',
  'Main contribution addresses the central research problem.',
 ];
 $('detail-content').innerHTML=`<h2>${escape(person)} · ${richText(a.title,true)}</h2><p>Score: ${displayScore(e)} / 100<br>Interval: ${fmt(e.lower)} – ${fmt(e.upper)}<br>Raw Jev score: ${fixed(e.raw_score)} / 4<br>Confidence: ${fixed(e.confidence)}<br>Probability of sufficient context: ${fixed(e.context)}<br>Input tokens (whole API request): ${e.input_tokens ?? 'unavailable'}<br>Model: ${escape(e.model ?? 'unavailable')}</p><p>The interval uses one standard deviation of the level distribution. It is not a calibrated confidence interval. Confidence describes the concentration of the model's score distribution, not the probability that the score is correct. Context is a separate judgment about whether the title, abstract and research profile provide enough information.</p><details><summary>Raw values</summary><pre class="description">${escape(JSON.stringify({score:e.raw_score,confidence:e.confidence,context:e.context,probabilities:e.probabilities},null,2))}</pre></details>${e.probabilities?`<table><tr><th>Relevance level</th><th>Probability</th></tr>${Object.entries(e.probabilities).map(([level,prob])=>`<tr><td>${escape(levels[Number(level)]??level)}</td><td>${fixed(prob)}</td></tr>`).join('')}</table>`:'<p>This older evaluation has no saved distribution. Recalculate it to get confidence and context.</p>'}`;
 $('detail').showModal();
}
let listSelection=[];
$('save-list').onclick=()=>{
 listSelection=[...selected];
 $('list-selection').textContent=`${listSelection.length} selected papers`;
 $('list-target').innerHTML='<option value="new">Create a new list</option>'+(data.lists??[]).map(l=>`<option value="${l.id}">${escape(l.name)}</option>`).join('');
 $('list-target').value=$('list-filter').value||'new';
 $('list-name').value='';$('list-name-label').hidden=$('list-target').value!=='new';$('list-error').textContent='';
 $('list-dialog').showModal();
};
$('list-target').onchange=()=>{$('list-name-label').hidden=$('list-target').value!=='new';};
$('list-cancel').onclick=()=>$('list-dialog').close();
$('list-save').onclick=async()=>{
 $('list-save').disabled=true;
 try{
  const target=$('list-target').value;
  const result=await api('/api/lists',{action:target==='new'?'create':'add',list_id:target==='new'?null:Number(target),name:$('list-name').value,ids:listSelection});
  $('list-dialog').close();await refresh();notice(`${result.changed} paper${result.changed===1?'':'s'} added to list.`);
 }catch(e){$('list-error').textContent=e.message;}
 finally{$('list-save').disabled=false;}
};
$('remove-list').onclick=async()=>{
 const list_id=Number($('list-filter').value);
 const ids=data.articles.filter(a=>selected.has(a.arxiv_id)&&(a.list_ids??[]).includes(list_id)).map(a=>a.arxiv_id);
 $('remove-list').disabled=true;
 try{
  const result=await api('/api/lists',{action:'remove',list_id,ids});
  ids.forEach(id=>selected.delete(id));await refresh();notice(`${result.changed} paper${result.changed===1?'':'s'} removed from list.`);
 }catch(e){notice(e.message,true);selection();}
};
refresh();
