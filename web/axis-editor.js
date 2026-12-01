let editorId=null, editorRevision=null, editorDirty=false;

function syncEditorOptions(){
 const select=$('editor-axis');
 select.innerHTML='<option value="">Choose an axis</option>'+data.axes.map(axis=>`<option value="${axis.id}">${escape(axis.name)}</option>`).join('');
 select.value=editorId??'';
}
function axisVersionPreview(version){
 return `<div class="rich-text">${richText(version.context)}</div><ol>${version.questions.map(q=>`<li>${richText(q,true)}</li>`).join('')}</ol>`;
}
function editorQuestions(){return [...$('editor-questions').querySelectorAll('textarea')].map(q=>q.value);}
function editorChanged(){
 editorDirty=true;
 $('editor-status').textContent='Unsaved changes';
 $('editor-preview').innerHTML=axisVersionPreview({context:$('editor-context').value,questions:editorQuestions()});
}
function renderQuestions(questions){
 $('editor-questions').innerHTML=questions.map((q,i)=>`<div class="editor-question"><label>Question ${i+1}<textarea rows="3">${escape(q)}</textarea></label><button class="text-button" data-drop-question="${i}" ${questions.length===1?'disabled':''}>Remove question</button></div>`).join('');
 $('editor-questions').querySelectorAll('textarea').forEach(el=>el.oninput=editorChanged);
 $('editor-questions').querySelectorAll('[data-drop-question]').forEach(el=>el.onclick=()=>{
  const values=editorQuestions();values.splice(Number(el.dataset.dropQuestion),1);renderQuestions(values);editorChanged();
 });
}
function loadEditor(axis){
 editorId=axis?.id??null;editorRevision=axis?.version_id??null;editorDirty=false;
 $('editor-axis').value=editorId??'';
 $('editor-body').hidden=false;
 $('editor-delete').hidden=!axis;
 $('editor-version').textContent=axis?`Current version: v${axis.version_number}`:'New axis';
 $('editor-history').innerHTML=(axis?.versions??[]).map(v=>`<option value="${v.id}">v${v.version_number}</option>`).join('');
 $('editor-name').value=axis?.name??'';$('editor-context').value=axis?.context??'';
 $('editor-status').textContent='';
 $('editor-history-preview').innerHTML=axis?axisVersionPreview(axis):'';
 $('editor-preview').innerHTML=axis?axisVersionPreview(axis):'';
 renderQuestions(axis?.questions??['']);
}
function initAxisEditor(){
 const discard=()=>!editorDirty || confirm('Discard unsaved axis changes?');
 $('editor-axis').onchange=()=>{
  if(!discard()){$('editor-axis').value=editorId??'';return;}
  const id=Number($('editor-axis').value);
  if(id)loadEditor(data.axes.find(a=>a.id===id));
  else{editorDirty=false;editorId=null;$('editor-body').hidden=true;}
 };
 $('editor-new').onclick=()=>{if(discard()){loadEditor(null);$('editor-name').focus();}};
 $('editor-name').oninput=$('editor-context').oninput=editorChanged;
 $('editor-add-question').onclick=()=>{renderQuestions([...editorQuestions(),'']);editorChanged();};
 $('editor-history').onchange=()=>{
  const version=data.axes.find(a=>a.id===editorId)?.versions.find(v=>v.id===Number($('editor-history').value));
  if(version)$('editor-history-preview').innerHTML=axisVersionPreview(version);
 };
 $('editor-save').onclick=async()=>{
  $('editor-save').disabled=true;
  try{
   const saved=await api('/api/axes',{axis_id:editorId,expected_version:editorRevision,name:$('editor-name').value,context:$('editor-context').value,questions:editorQuestions()});
   if(editorId===null)chosen.add(saved.id);
   await refresh();loadEditor(saved);$('editor-status').textContent='Axis saved.';
  }catch(e){$('editor-status').textContent=e.message;}
  finally{$('editor-save').disabled=false;}
 };
 $('editor-delete').onclick=async()=>{
  if(!confirm('Delete this axis and all its evaluations?'))return;
  try{
   await api('/api/delete-axis',{axis_id:editorId,expected_version:editorRevision});
   editorId=null;editorDirty=false;$('editor-body').hidden=true;await refresh();notice('Axis deleted.');
  }catch(e){$('editor-status').textContent=e.message;}
 };
 window.addEventListener('beforeunload',event=>{if(editorDirty){event.preventDefault();event.returnValue='';}});
}
