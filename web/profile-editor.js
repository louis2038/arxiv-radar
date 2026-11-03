let editorDraft=[],editorRevision=null,editorLoadedName='',editorDirty=false;
function syncEditorOptions(){
 const select=$('editor-person'),current=select.value;
 select.innerHTML='<option value="">Choose a person</option>'+data.profiles.map(p=>`<option value="${escape(p.name)}">${escape(p.name)}${p.error?' (invalid format)':''}</option>`).join('');
 select.value=data.profiles.some(p=>p.name===current)?current:'';
}
function editorMarkdown(){
 return editorDraft.map((d,i)=>`# ${String.fromCharCode(65+i)}\n${d.description.trim()}\n\n`+d.questions.map((q,j)=>`## ${j+1}\n${q.trim()}\n`).join('\n')).join('\n');
}
function editorChanged(){
 editorDirty=true;$('editor-status').textContent='Unsaved changes';
 const source=editorMarkdown();$('editor-source').textContent=source;
 $('editor-preview').innerHTML=richText(source);
}
function renderEditor(){
 $('editor-areas').innerHTML=editorDraft.map((d,i)=>`<details class="editor-area" ${editorDraft.length===1?'open':''}><summary>Area ${String.fromCharCode(65+i)} · ${d.questions.length} questions</summary><label>Research area description<textarea data-area="${i}" rows="5" placeholder="Describe this research area and its assumptions">${escape(d.description)}</textarea></label>${d.questions.map((q,j)=>`<div class="editor-question"><label>Question ${String.fromCharCode(65+i)}${j+1}<textarea data-question="${i}:${j}" rows="3" placeholder="Describe an open research question">${escape(q)}</textarea></label><button class="text-button" data-remove-question="${i}:${j}">Remove question</button></div>`).join('')}<div class="actions"><button class="secondary" data-add-question="${i}">Add question</button><button class="text-button" data-remove-area="${i}">Remove area</button></div></details>`).join('');
 $('editor-areas').querySelectorAll('[data-area]').forEach(el=>el.oninput=()=>{editorDraft[Number(el.dataset.area)].description=el.value;editorChanged();});
 $('editor-areas').querySelectorAll('[data-question]').forEach(el=>el.oninput=()=>{const [i,j]=el.dataset.question.split(':').map(Number);editorDraft[i].questions[j]=el.value;editorChanged();});
 $('editor-areas').querySelectorAll('[data-add-question]').forEach(el=>el.onclick=()=>{const i=Number(el.dataset.addQuestion);editorDraft[i].questions.push('');renderEditor();$('editor-areas').children[i].open=true;editorChanged();});
 $('editor-areas').querySelectorAll('[data-remove-question]').forEach(el=>el.onclick=()=>{const [i,j]=el.dataset.removeQuestion.split(':').map(Number);if(editorDraft[i].questions.length===1){$('editor-status').textContent='Each area needs at least one question.';return;}editorDraft[i].questions.splice(j,1);renderEditor();$('editor-areas').children[i].open=true;editorChanged();});
 $('editor-areas').querySelectorAll('[data-remove-area]').forEach(el=>el.onclick=()=>{if(editorDraft.length===1){$('editor-status').textContent='Keep at least one area.';return;}const i=Number(el.dataset.removeArea);if((editorDraft[i].description||editorDraft[i].questions.some(Boolean))&&!confirm('Remove this area from the draft?'))return;editorDraft.splice(i,1);renderEditor();editorChanged();});
 const source=editorMarkdown();$('editor-source').textContent=source;$('editor-preview').innerHTML=richText(source);
 $('editor-add-area').disabled=editorDraft.length>=26;
}
function loadEditor(name){
 const profile=data.profiles.find(p=>p.name===name);
 editorLoadedName=name;editorRevision=profile?.revision??null;editorDirty=false;
 editorDraft=profile?.domains.length?profile.domains.map(d=>({description:d.description,questions:d.questions.map(q=>q.text)})):[{description:'',questions:['']}];
 $('editor-version').textContent=profile?`Current profile: v${profile.version_number}`:'New profile';
 $('editor-history').innerHTML=profile?profile.versions.map(v=>`<option value="${escape(v.version)}">v${escape(v.version_number)}${v.version===profile.version?' (current)':''} · ${escape(v.created_at)} UTC</option>`).join(''):'';
 $('editor-history').value=profile?.version??'';
 $('editor-history-preview').innerHTML=profile?richText(profile.description):'';
 $('editor-body').hidden=false;$('editor-name').value=name;$('editor-name').readOnly=!!profile;
 $('editor-status').textContent=profile?.error?`Saved file has invalid formatting: ${profile.error}. Its contents will be backed up when repaired.`:'';
 $('editor-delete').hidden=!profile;$('editor-discard').disabled=!profile;renderEditor();
 if(profile?.error){$('editor-source').textContent=profile.description;$('editor-preview').innerHTML=richText(profile.description);}
}
function initProfileEditor(){
 $('editor-delete').onclick=async()=>{
  if(!confirm(`Delete ${editorLoadedName}, their saved profiles and all their evaluations?`))return;
  try{
   await api('/api/delete-person',{name:editorLoadedName,version:editorRevision});
   editorDirty=false;editorLoadedName='';$('editor-body').hidden=true;await refresh();notice('Person deleted.');
  }catch(e){$('editor-status').textContent=e.message;}
 };
 $('editor-download').onclick=()=>{
  const url=URL.createObjectURL(new Blob([editorMarkdown()],{type:'text/markdown;charset=utf-8'}));
  const link=document.createElement('a');link.href=url;link.download=($('editor-name').value.trim()||'profile')+'.md';link.click();URL.revokeObjectURL(url);
 };
 $('editor-history').onchange=()=>{
  const saved=data.profiles.find(p=>p.name===editorLoadedName)?.versions.find(v=>v.version===$('editor-history').value);
  $('editor-history-preview').innerHTML=saved?richText(saved.description):'';
 };
 $('editor-person').onchange=()=>{if(editorDirty&&!confirm('Discard unsaved profile changes?')){$('editor-person').value=editorLoadedName;return;}if($('editor-person').value)loadEditor($('editor-person').value);else{editorDirty=false;editorLoadedName='';$('editor-body').hidden=true;}};
 $('editor-new').onclick=()=>{if(editorDirty&&!confirm('Discard unsaved profile changes?'))return;$('editor-person').value='';loadEditor('');$('editor-name').focus();};
 $('editor-name').oninput=editorChanged;
 $('editor-add-area').onclick=()=>{if(editorDraft.length>=26)return;editorDraft.push({description:'',questions:['']});renderEditor();$('editor-areas').lastElementChild.open=true;editorChanged();};
 $('editor-discard').onclick=async()=>{if(editorDirty&&!confirm('Discard unsaved profile changes?'))return;await refresh();loadEditor(editorLoadedName);};
 $('editor-save').onclick=async()=>{
  $('editor-save').disabled=true;
  try{
   const saved=await api('/api/profiles',{name:$('editor-name').value.trim(),expected_revision:editorRevision,domains:editorDraft});
   editorDirty=false;await refresh();$('editor-person').value=saved.name;loadEditor(saved.name);
   $('editor-status').textContent='Profile saved. Existing scores are kept with their original versions.';
  }catch(e){$('editor-status').textContent=e.message;}
  finally{$('editor-save').disabled=false;}
 };
 window.addEventListener('beforeunload',e=>{if(editorDirty){e.preventDefault();e.returnValue='';}});
}
