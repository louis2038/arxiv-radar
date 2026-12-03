const $ = id => document.getElementById(id);
const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let data = {axes:[], articles:[], job:{}},  chosen = new Set(), selected = new Set(), page = 0, loaded = false, polling = false;
const size = 30;
const sciteBadge = a => a.scite_indicator
 ? `<span class="scite-badge maturity-${escape(a.scite_indicator.maturity)}" title="${escape(a.scite_indicator.tooltip)}">${escape(a.scite_indicator.label)}</span>`
 : '<span class="metadata" title="No timestamped SciRate observation. Refresh with the collector.">—</span>';
const fixed = n => n == null ? '—' : n.toFixed(2);
let reviewId=null;
const fmt = value => value === null || value === undefined ? '—' : value.toFixed(1);
function notice(message, error=false){$('notice').textContent=message; $('notice').classList.toggle('error',error);}
async function api(path, body){
 const response = await fetch(path,body === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':document.querySelector('meta[name="veille-token"]').content},body:JSON.stringify(body)});
 if(response.status===401){
  const error=await response.json().catch(()=>({}));
  location.assign(error?.code==='delegation_expired'?'/admin/':'/login');
  throw new Error('Sign in required.');
 }
 const result=await response.json(); if(!response.ok) throw new Error(result.error || 'Server error.'); return result;
}
function axisControls(){
 $('axes-active').innerHTML=data.axes.map(a=>`<label class="inline"><input type="checkbox" data-active-axis="${a.id}" ${chosen.has(a.id)?'checked':''}> ${escape(a.name)}</label>`).join('') || '<p>No research axes yet.</p>';
 $('axes-active').querySelectorAll('[data-active-axis]').forEach(el=>el.onchange=()=>{
  const id=Number(el.dataset.activeAxis);
  el.checked?chosen.add(id):chosen.delete(id);page=0;axisControls();render();
 });
 const sort=$('sort-axis'), previous=sort.value;
 sort.innerHTML='<option value="">Choose an axis</option>'+columnsForAxes(data.axes,chosen).map(a=>`<option value="${a.id}">${escape(a.name)}</option>`).join('');
 sort.value=chosen.has(Number(previous))?previous:'';
 if(!sort.value && $('sort').value==='score')$('sort').value='date';
}
function lists(){
 const previous=$('list-filter').value;
 const options=(data.lists??[]).map(l=>`<option value="${l.id}">${escape(l.name)} (${l.count})</option>`).join('');
 $('list-filter').innerHTML='<option value="">All papers</option>'+options;
 $('list-filter').value=(data.lists??[]).some(l=>String(l.id)===previous)?previous:'';
}
function columnsForAxes(axes, activeIds){return axes.filter(axis=>activeIds.has(axis.id));}
function buildReview(ids, activeIds, force){return {ids:[...ids],axis_ids:[...activeIds],force};}
function displayScore(e){return e?.score==null?'—':e.score.toFixed(1);}
function canEvaluate(pairs,job,modelError){return pairs>0 && job.status!=='running' && !modelError;}
const filterScore = (a,id) => $('score-basis').value==='upper' ? a.evaluations[id]?.upper : a.evaluations[id]?.score;

function filtered(){
 const term=$('search').value.toLowerCase().trim(), category=$('category').value;
 const min=$('min').value,max=$('max').value, axes=[...chosen];
 return data.articles.filter(a=>{
  if($('list-filter').value && !(a.list_ids??[]).includes(Number($('list-filter').value)))return false;
  if(term && ![a.title,a.abstract,a.arxiv_id,...a.authors].join(' ').toLowerCase().includes(term))return false;
  if($('from').value && a.date<$('from').value)return false;
  if($('to').value && a.date>$('to').value)return false;
  if(category && !a.categories.includes(category))return false;
  if($('scites-min').value!=='' && (a.scites==null || a.scites<Number($('scites-min').value)))return false;
  const maturity=$('maturity').value;
  if(maturity && (a.scite_indicator?.maturity ?? 'unknown')!==maturity)return false;
  if(!axes.length)return true;
  const scores=axes.map(id=>filterScore(a,id));
  const hasScore=axes.some(id=>a.evaluations[id]?.score!=null);
  const state=$('scored').value;
  if(state==='missing' && hasScore)return false;
  if(state==='existing' && !hasScore)return false;
  if(min!=='' || max!==''){
   const matches=s=>s!=null && s>=(min===''?0:Number(min)) && s<=(max===''?100:Number(max));
   if(!($('match').value==='all' ? scores.every(matches) : scores.some(matches)))return false;
  }
  return true;
 }).sort((a,b)=>{
  if($('sort').value==='title')return a.title.localeCompare(b.title);
  const sortAxis=Number($('sort-axis').value);
  if($('sort').value==='score' && chosen.has(sortAxis)){
   return (filterScore(b,sortAxis)??-1)-(filterScore(a,sortAxis)??-1)||b.date.localeCompare(a.date);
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
 const rows=filtered(), axes=columnsForAxes(data.axes,chosen);
 const pages=Math.max(1,Math.ceil(rows.length/size));page=Math.min(page,pages-1);
 $('count').textContent=`${rows.length} / ${data.articles.length}`;
 $('head').innerHTML=`<tr><th>Select</th><th>Paper</th><th>Published</th><th>Scites</th><th>Categories</th>${axes.map(axis=>`<th>${escape(axis.name)} / 100</th>`).join('')}</tr>`;
 $('papers').innerHTML=rows.slice(page*size,(page+1)*size).map(a=>`<tr><td><input aria-label="Select ${escape(a.arxiv_id)}" data-id="${escape(a.arxiv_id)}" type="checkbox" ${selected.has(a.arxiv_id)?'checked':''}></td><td class="title"><button data-detail="${escape(a.arxiv_id)}">${richText(a.title,true,true)}</button><div class="metadata">${escape(a.arxiv_id)} · ${escape(a.authors.slice(0,3).join(', '))}${a.authors.length>3?'…':''}</div></td><td>${escape(a.date)}</td><td>${sciteBadge(a)}</td><td>${a.categories.map(escape).join(', ')}</td>${axes.map(axis=>{const e=a.evaluations[axis.id];return `<td><span class="score">${displayScore(e)}</span>${e?`<div class="metadata">${e.outdated?`Previous axis version v${e.version_number} · `:''}${e.context<data.min_context?'Needs context':e.confidence<data.min_confidence?'Low confidence':''}</div><button class="text-button" data-more="${escape(a.arxiv_id)}" data-axis="${axis.id}">Details</button>`:''}</td>`;}).join('')}</tr>`).join('') || `<tr><td colspan="${5+axes.length}" class="empty">No papers match these filters.</td></tr>`;
 $('papers').querySelectorAll('[data-id]').forEach(el=>el.onchange=()=>{el.checked?selected.add(el.dataset.id):selected.delete(el.dataset.id);selection();});
 $('papers').querySelectorAll('[data-detail]').forEach(el=>el.onclick=()=>detail(el.dataset.detail));
 $('papers').querySelectorAll('[data-more]').forEach(el=>el.onclick=()=>more(el.dataset.more,Number(el.dataset.axis)));
 $('page').textContent=`Page ${page+1} / ${pages}`;$('prev').disabled=page===0;$('next').disabled=page>=pages-1;
 selection();
}
function selection(){
 const visible=new Set(filtered().map(a=>a.arxiv_id));
 const hidden=[...selected].filter(uid=>!visible.has(uid)).length;
 let pairs=0;
 data.articles.filter(a=>selected.has(a.arxiv_id)).forEach(a=>chosen.forEach(id=>{if($('force').checked || !a.evaluations[id])pairs++;}));
 $('selection').textContent=`${selected.size} selected papers${hidden?` (${hidden} outside current filters)`:''} · ${chosen.size} axes · ${pairs} evaluations`;
 $('save-list').disabled=!selected.size;
 $('remove-list').hidden=!$('list-filter').value;
 $('remove-list').disabled=!data.articles.some(a=>selected.has(a.arxiv_id) && (a.list_ids??[]).includes(Number($('list-filter').value)));
 $('run').disabled=!canEvaluate(pairs,data.job,data.model_error);
 if(data.model_error)notice(data.model_error,true);
}
function detail(uid){
 const a=data.articles.find(a=>a.arxiv_id===uid);
 const history=a.history.filter(h=>chosen.has(h.axis_id));
 $('detail-content').innerHTML=`<h2>${richText(a.title,true)}</h2><p>${escape(a.authors.join(', '))}</p><p>${escape(a.date)} · ${a.categories.map(escape).join(', ')} · <a href="https://arxiv.org/abs/${escape(uid)}" target="_blank" rel="noopener">arXiv ${escape(uid)}</a></p><aside class="scite-reminder"><strong>Don’t forget to Scite!</strong> <a href="https://scirate.com/arxiv/${escape(uid)}" target="_blank" rel="noopener">View this paper on SciRate ↗</a></aside><div class="abstract rich-text">${richText(a.abstract)}</div><h3>Version history of active axes</h3>${history.length?`<table><tr><th>Axis</th><th>Score / 100</th><th>Confidence</th><th>Context</th><th>Axis version</th><th>Evaluated (UTC)</th></tr>${history.map(h=>`<tr><td>${escape(data.axes.find(axis=>axis.id===h.axis_id)?.name)}</td><td>${fmt(h.score)}</td><td>${fixed(h.confidence)}</td><td>${fixed(h.context)}</td><td>${axisVersionButton(h)}</td><td>${escape(h.evaluated_at)}</td></tr>`).join('')}</table>`:'<p>No evaluations saved for active axes.</p>'}`;
 bindVersionLinks();$('detail').showModal();
}
async function refresh(){
 try{
  const next=await api('/api/data');data=next;
  if(!loaded){data.axes.forEach(a=>chosen.add(a.id));loaded=true;}
  const axisIds=new Set(data.axes.map(a=>a.id));chosen=new Set([...chosen].filter(id=>axisIds.has(id)));
  const ids=new Set(data.articles.map(a=>a.arxiv_id));selected=new Set([...selected].filter(uid=>ids.has(uid)));
  const old=$('category').value,categories=[...new Set(data.articles.flatMap(a=>a.categories))].sort();
  $('category').innerHTML='<option value="">All</option>'+categories.map(c=>`<option value="${escape(c)}">${escape(c)}</option>`).join('');$('category').value=categories.includes(old)?old:'';
  if(!settingsDirty){
   data.area_weights.forEach((w,i)=>$('weight-'+i).value=w);
   $('threshold-context').value=data.min_context;$('threshold-confidence').value=data.min_confidence;
  }
  axisControls();lists();syncEditorOptions();render();
  if(!data.model_error && data.job.status!=='idle')notice(`${data.job.message} ${data.job.done}/${data.job.total} papers · ${data.job.scores} evaluations saved. Input tokens: ${data.job.input_tokens ?? 'unavailable'}.`,data.job.status==='error');
  if(data.job.status==='running'&&!polling){polling=true;setTimeout(async()=>{polling=false;await refresh();},2000);}
 }catch(e){notice(e.message,true);}
}
['search','from','to','category','scored','min','max','sort','sort-axis','scites-min','maturity','match','score-basis','list-filter'].forEach(id=>{const update=()=>{page=0;render();};$(id).oninput=update;$(id).onchange=update;});
$('axes-all').onclick=()=>{chosen=new Set(data.axes.map(a=>a.id));page=0;axisControls();render();};
$('axes-none').onclick=()=>{chosen.clear();page=0;axisControls();render();};
$('force').onchange=selection;
$('select-all').onclick=()=>{filtered().forEach(a=>selected.add(a.arxiv_id));render();};
$('clear').onclick=()=>{selected.clear();render();};
$('prev').onclick=()=>{page--;render();};$('next').onclick=()=>{page++;render();};
$('close-saved-axis').onclick=()=>$('saved-axis').close();
$('close').onclick=()=>$('detail').close();$('refresh').onclick=refresh;
$('run').onclick=async()=>{
 try{
  const review=await api('/api/review',buildReview(selected,chosen,$('force').checked));
  reviewId=review.review_id;
  $('review-content').innerHTML=`<p>Axes: ${review.axes.map(a=>`${escape(a.name)} (v${a.version_number})`).join(', ')}</p><ul>${review.papers.map(a=>`<li>${escape(a.title)} (${escape(a.arxiv_id)})</li>`).join('')}</ul><p>${review.force?'Recalculate with the axis versions shown above.':'Saved evaluations, including previous axis versions, will be reused.'}</p>`;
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
function axisVersionButton(e){return `<button class="text-button" data-view-version="${e.version_id}">v${e.version_number}${e.outdated?' (previous)':''}</button>`;}
function more(uid,axisId){
 const a=data.articles.find(a=>a.arxiv_id===uid),e=a.evaluations[axisId],axis=data.axes.find(axis=>axis.id===axisId);
 $('detail-content').innerHTML=`<h2>${escape(axis.name)} · ${richText(a.title,true)}</h2><p>Score: ${fmt(e.score)} ± ${fmt(e.uncertainty)} / 100 · Version ${axisVersionButton(e)}<br>Confidence: ${fixed(e.confidence)} · Context: ${fixed(e.context)} · Raw Jev score: ${fixed(e.raw_score)} / 3<br>Model: ${escape(e.model??'unavailable')} · Input tokens (whole request): ${e.input_tokens??'unavailable'}</p><table><tr><th>Relevance level</th><th>Jev probability</th></tr>${data.area_rubric.map((label,i)=>`<tr><td>${escape(label)}</td><td>${escape(e.probabilities[i]??0)}</td></tr>`).join('')}</table><p><strong>Axis score:</strong> ${areaCalculation(e)} = ${fmt(e.score)} / 100</p><details><summary>Raw values</summary><pre class="description">${escape(JSON.stringify(e,null,2))}</pre></details>`;
 bindVersionLinks();$('detail').showModal();
}
function bindVersionLinks(){
 $('detail-content').querySelectorAll('[data-view-version]').forEach(el=>el.onclick=()=>{
  const id=Number(el.dataset.viewVersion),axis=data.axes.find(axis=>axis.versions.some(v=>v.id===id));
  const version=axis?.versions.find(v=>v.id===id);
  if(!version)return;
  $('saved-axis-content').innerHTML=`<h2>${escape(axis.name)} · v${version.version_number}</h2>${axisVersionPreview(version)}`;
  $('saved-axis').showModal();
 });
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
initAxisEditor();
refresh();
