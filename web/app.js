const $ = id => document.getElementById(id);
const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let data = {profiles:[], articles:[], job:{}}, chosen = new Set(), selected = new Set(), page = 0, loaded = false, polling = false;
const size = 30;
const sciteBadge = a => a.scite_indicator
 ? `<span class="scite-badge maturity-${escape(a.scite_indicator.maturity)}" title="${escape(a.scite_indicator.tooltip)}">${escape(a.scite_indicator.label)}</span>`
 : '<span class="metadata" title="No timestamped SciRate observation. Refresh with the collector.">—</span>';
const complete = e => e && e.domains?.length && e.confidence!=null && e.context!=null;
const fixed = n => n == null ? '—' : n.toFixed(2);
const displayScore = e => !e ? '—' : fmt(e.score);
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
  const scores=people.map(p=>filterScore(a,p));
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
 $('papers').innerHTML=rows.slice(page*size,(page+1)*size).map(a=>`<tr><td><input aria-label="Select ${escape(a.arxiv_id)}" data-id="${escape(a.arxiv_id)}" type="checkbox" ${selected.has(a.arxiv_id)?'checked':''}></td><td class="title"><button data-detail="${escape(a.arxiv_id)}">${richText(a.title,true,true)}</button><div class="metadata">${escape(a.arxiv_id)} · ${escape(a.authors.slice(0,3).join(', '))}${a.authors.length>3?'…':''}</div></td><td>${escape(a.date)}</td><td>${sciteBadge(a)}</td><td>${a.categories.map(escape).join(', ')}</td>${people.map(p=>{const e=a.evaluations[p.name];return `<td><span class="score">${displayScore(e)}</span>${e?`<div class="metadata">${e.outdated?`Previous profile version v${escape(e.version_number)} · `:''}${e.winning_domain?`Area ${escape(e.winning_domain)} · `:''}${e.context!=null&&e.context<data.min_context?'Needs context':!complete(e)?'Incomplete':e.confidence<data.min_confidence?'Low confidence':''}</div><button class="text-button" data-more="${escape(a.arxiv_id)}" data-person="${escape(p.name)}">Details</button>`:''}</td>`;}).join('')}</tr>`).join('') || `<tr><td colspan="${5+people.length}" class="empty">No papers match these filters.</td></tr>`;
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
 $('detail-content').innerHTML=`<h2>${richText(a.title,true)}</h2><p>${escape(a.authors.join(', '))}</p><p>${escape(a.date)} · ${a.categories.map(escape).join(', ')} · <a href="https://arxiv.org/abs/${escape(uid)}" target="_blank" rel="noopener">arXiv ${escape(uid)}</a></p><aside class="scite-reminder"><strong>Don’t forget to Scite!</strong> <a href="https://scirate.com/arxiv/${escape(uid)}" target="_blank" rel="noopener">View this paper on SciRate ↗</a></aside><div class="abstract rich-text">${richText(a.abstract)}</div><h3>Version history</h3>${a.history.length?`<table><tr><th>Person</th><th>Score / 100</th><th>Confidence</th><th>Context</th><th>Profile version</th><th>Evaluated (UTC)</th></tr>${a.history.map(h=>`<tr><td>${escape(h.person)}</td><td>${fmt(h.score)}</td><td>${fixed(h.confidence)}</td><td>${fixed(h.context)}</td><td><button class="text-button" data-view-profile="${escape(h.version)}">v${escape(h.version_number)}${h.outdated?' (previous)':''}</button></td><td>${escape(h.date)}</td></tr>`).join('')}</table>`:'<p>No evaluations saved.</p>'}`;
 bindProfileLinks();$('detail').showModal();
}
async function refresh(){
 try{
  const next=await api('/api/data');data=next;
  if(!loaded){data.profiles.forEach(p=>chosen.add(p.name));loaded=true;}
  const names=new Set(data.profiles.map(p=>p.name));chosen=new Set([...chosen].filter(p=>names.has(p)));
  const ids=new Set(data.articles.map(a=>a.arxiv_id));selected=new Set([...selected].filter(uid=>ids.has(uid)));
  const old=$('category').value,categories=[...new Set(data.articles.flatMap(a=>a.categories))].sort();
  $('category').innerHTML='<option value="">All</option>'+categories.map(c=>`<option value="${escape(c)}">${escape(c)}</option>`).join('');$('category').value=categories.includes(old)?old:'';
  if(!settingsDirty){
   data.area_weights.forEach((w,i)=>$('weight-'+i).value=w);
   $('threshold-context').value=data.min_context;$('threshold-confidence').value=data.min_confidence;
  }
  profiles();lists();syncEditorOptions();render();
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
$('close-saved-profile').onclick=()=>$('saved-profile').close();
$('close').onclick=()=>$('detail').close();$('refresh').onclick=refresh;
$('run').onclick=async()=>{
 try{
  const review=await api('/api/review',{persons:[...chosen],ids:[...selected],force:$('force').checked});
  reviewId=review.review_id;
  $('review-content').innerHTML=`<p>${review.papers} selected papers · People: ${review.persons.map(escape).join(', ')}</p><p>${review.force?'Selected evaluations will use the current profiles.':'Saved evaluations, including previous profile versions, will be reused.'}</p>`;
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
function areaCalculation(domain){
 const probabilities=data.area_weights.map((_,i)=>domain.probabilities[i]??0);
 const terms=data.area_weights.map((points,i)=>`${probabilities[i]} × ${points}`).join(' + ');
 const total=probabilities.reduce((sum,p)=>sum+p,0);
 return Math.abs(total-1)<1e-12 ? terms : `(${terms}) / ${Number(total.toPrecision(12))}`;
}
function more(uid,person){
 const a=data.articles.find(a=>a.arxiv_id===uid),e=a.evaluations[person];
 $('detail-content').innerHTML=`<h2>${escape(person)} · ${richText(a.title,true)}</h2><p>Score: ${fmt(e.score)} / 100 · Best area: ${escape(e.winning_domain??'—')}<br>Profile: <button class="text-button" data-view-profile="${escape(e.version)}">v${escape(e.version_number)}${e.outdated?' · Previous profile version':''}</button><br>Model: ${escape(e.model??'unavailable')} · Input tokens (whole request): ${e.input_tokens??'unavailable'}</p>`+(e.domains??[]).map(d=>`<details class="domain-result" ${d.id===e.winning_domain?'open':''}><summary>Area ${escape(d.id)} · ${fmt(d.score)} / 100 ${d.id===e.winning_domain?'· highest score':''}</summary><div class="rich-text">${richText(d.description)}</div><ul>${d.questions.map(q=>`<li><strong>${escape(q.id)}</strong> ${richText(q.text,true)}</li>`).join('')}</ul><p>Score: ${fmt(d.score)} ± ${fmt(d.uncertainty)}<br>Confidence: ${fixed(d.confidence)}<br>Raw Jev score: ${fixed(d.raw_score)} / 3</p><table><tr><th>Relevance level</th><th>Jev probability</th></tr>${data.area_rubric.map((label,i)=>`<tr><td>${escape(label)}</td><td>${escape(d.probabilities[i]??0)}</td></tr>`).join('')}</table><p><strong>Area score:</strong> ${areaCalculation(d)} = ${fmt(d.score)} / 100</p><p>Jev estimates a ${Math.round(100*d.s1)}% chance of a link to this area, a ${Math.round(100*d.s2)}% chance of a link to a listed question, and a ${Math.round(100*d.s3)}% chance of a direct answer to at least part of one.</p><p><strong>Context question</strong><br>${escape(e.context_question??'Original question unavailable.')}<br>Jev’s probability of “yes”: ${Math.round(100*d.context)}%</p></details>`).join('')+`<details><summary>Raw values</summary><pre class="description">${escape(JSON.stringify(e,null,2))}</pre></details>`;
 bindProfileLinks();$('detail').showModal();
}
function bindProfileLinks(){
 $('detail-content').querySelectorAll('[data-view-profile]').forEach(el=>el.onclick=()=>showSavedProfile(el.dataset.viewProfile));
}
function showSavedProfile(version){
 const person=data.profiles.find(p=>p.versions.some(v=>v.version===version));
 const saved=person?.versions.find(v=>v.version===version);
 if(!saved)return;
 $('saved-profile-content').innerHTML=`<h2>${escape(person.name)} · Profile v${escape(saved.version_number)}</h2><p>Saved ${escape(saved.created_at)} UTC</p><div class="rich-text">${richText(saved.description)}</div><details><summary>Markdown source</summary><pre class="description">${escape(saved.description)}</pre></details>`;
 $('saved-profile').showModal();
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
let settingsDirty=false;
$('settings-form').oninput=()=>{settingsDirty=true;};
$('settings-form').onsubmit=async event=>{
 event.preventDefault();
 try{
  await api('/api/settings',{area_weights:[0,1,2,3].map(i=>Number($('weight-'+i).value)),min_context:Number($('threshold-context').value),min_confidence:Number($('threshold-confidence').value)});
  settingsDirty=false;await refresh();$('settings-status').textContent='Settings saved.';
 }catch(e){$('settings-status').textContent=e.message;}
};
initProfileEditor();
refresh();
