window.initTecFormGenerator = function() {
'use strict';
const $=id=>document.getElementById(id), keys=['tender','part','qty','product'];
const DRAFT_KEY='hal_tec_form_draft_v3', TEMPLATE_KEY='hal_tec_form_templates_v1';
const SERVER_MODE=location.protocol==='http:'||location.protocol==='https:';
const referencePanel = $('referencePanel');
const MAX_REFERENCE_PAGES = 300;
let referenceAttachments = [];
let detailFields=[], rows=[], nextId=1, nextFieldId=1, previewURL=null, previewData=null, saveTimer=null, templateCache=[], centralFormId=null, centralFormNumber='', centralVersion=0;
const standardFields=[
  {id:'tender',label:'Tender / Enquiry number',placeholder:'Enter tender reference',required:true,maxLength:100},
  {id:'part',label:'Part number',placeholder:'Enter part number or NIL',required:true,maxLength:100},
  {id:'qty',label:'Quantity',placeholder:'e.g. 02 (Two)',required:true,maxLength:60},
  {id:'product',label:'Product description',placeholder:'Enter product name or description',required:true,maxLength:180,wide:true}
];
function status(message,error=false){$('status').textContent=message;$('status').classList.toggle('error',error)}
function pdfError(error){const message=error?.message||'The PDF could not be created.';status(message,true);alert('Cannot create the PDF:\n\n'+message)}
function clone(value){return JSON.parse(JSON.stringify(value))}
function defaultDetails(){return standardFields.map(f=>({...f,value:''}))}
function snapshot(withRecord=false){const data={version:3,detailFields:clone(detailFields),rows:clone(rows),referenceAttachments:clone(referenceAttachments),nextId,nextFieldId};if(withRecord)Object.assign(data,{formId:centralFormId,formNumber:centralFormNumber,formVersion:centralVersion});return data}
function saveNow(){clearTimeout(saveTimer);saveTimer=null;try{localStorage.setItem(DRAFT_KEY,JSON.stringify(snapshot(true)));$('saveState').textContent='Saved locally'}catch(e){$('saveState').textContent='Could not save';status('Browser storage is unavailable. Your draft may not survive a refresh.',true)}}
function scheduleSave(){$('saveState').textContent='Saving...';clearTimeout(saveTimer);saveTimer=setTimeout(saveNow,250)}
function addRow(text='',classification='Essential',required=true){rows.push({id:nextId++,text,classification,required});render();scheduleSave()}
function renderDetails(){const container=$('detailFields');container.replaceChildren();detailFields.forEach((f,i)=>{const card=document.createElement('div');card.className='field-card'+(f.wide?' wide':'');const top=document.createElement('div');top.className='field-label-row';const label=document.createElement('label');label.htmlFor='detail_'+f.id;label.textContent=f.label+(f.required?' *':'');const edit=document.createElement('button');edit.type='button';edit.className='icon-button';edit.textContent='Edit name';edit.onclick=()=>{const value=prompt('Field name',f.label);if(value&&value.trim()){f.label=value.trim().slice(0,100);renderDetails();scheduleSave()}};top.append(label,edit);const input=document.createElement('input');input.id='detail_'+f.id;input.value=f.value||'';input.maxLength=f.maxLength||300;input.placeholder=f.placeholder||'Enter '+f.label.toLowerCase();input.oninput=()=>{f.value=input.value;scheduleSave()};const options=document.createElement('div');options.className='field-options';const requiredLabel=document.createElement('label');requiredLabel.className='check-label';const required=document.createElement('input');required.type='checkbox';required.checked=!!f.required;required.onchange=()=>{f.required=required.checked;renderDetails();scheduleSave()};requiredLabel.append(required,document.createTextNode(' Mandatory'));const remove=document.createElement('button');remove.type='button';remove.className='danger compact';remove.textContent='Delete field';remove.onclick=()=>{if(!confirm(`Delete the field "${f.label}"?`))return;detailFields.splice(i,1);renderDetails();scheduleSave()};options.append(requiredLabel,remove);card.append(top,input,options);container.append(card)});if(!detailFields.length){const empty=document.createElement('div');empty.className='empty-fields';empty.textContent='No detail fields. Add a field to begin.';container.append(empty)}}
function render(){const body=$('rows');body.replaceChildren();rows.forEach((r,i)=>{const tr=document.createElement('tr');const n=document.createElement('td');n.textContent=String(i+1).padStart(2,'0');tr.append(n);const d=document.createElement('td');d.className='desc';const ta=document.createElement('textarea');ta.value=r.text;ta.maxLength=1500;ta.placeholder='Enter the complete technical requirement';ta.setAttribute('aria-label',`Technical specification ${i+1}`);ta.oninput=()=>{r.text=ta.value;scheduleSave()};d.append(ta);tr.append(d);const c=document.createElement('td');c.className='classification';const s=document.createElement('select');s.setAttribute('aria-label',`Classification ${i+1}`);for(const v of ['Essential','Desirable'])s.add(new Option(v,v));s.value=r.classification;s.onchange=()=>{r.classification=s.value;scheduleSave()};c.append(s);tr.append(c);const mandatoryCell=document.createElement('td');const mandatoryLabel=document.createElement('label');mandatoryLabel.className='check-label table-check';const mandatory=document.createElement('input');mandatory.type='checkbox';mandatory.checked=r.required!==false;mandatory.setAttribute('aria-label',`Include requirement ${i+1} in final form`);mandatory.onchange=()=>{r.required=mandatory.checked;render();scheduleSave()};mandatoryLabel.append(mandatory,document.createTextNode(' Include'));mandatoryCell.append(mandatoryLabel);tr.append(mandatoryCell);
  const actions = document.createElement('td');
  actions.className = 'row-action';
  const deleteButton = document.createElement('button');
  deleteButton.textContent = 'Delete';
  deleteButton.className = 'danger';
  deleteButton.setAttribute('aria-label', 'Delete requirement ' + (i + 1));
  deleteButton.onclick = () => {
    rows.splice(i, 1);
    render();
    scheduleSave();
  };
  actions.append(deleteButton);
  tr.append(actions);
    body.append(tr)});if(!rows.length){const tr=document.createElement('tr'), td=document.createElement('td');td.colSpan=5;td.className='empty';td.textContent='No specifications yet. Add a technical specification to begin.';tr.append(td);body.append(tr)}const included=rows.filter(r=>r.required!==false).length;$('count').textContent=`${rows.length} requirement${rows.length===1?'':'s'} · ${included} included`}
function collect(){const details=detailFields.map(f=>({...f,value:(f.value||'').trim()}));const values=Object.fromEntries(details.map(f=>[f.id,f.value]));return {...Object.fromEntries(keys.map(k=>[k,values[k]||''])),details,rows:rows.map(r=>({...r,text:r.text.trim()}))}}
function updateRecordSummary(){if(!$('recordSummary'))return;$('recordSummary').textContent=centralFormId?`${centralFormNumber} · Version ${centralVersion} · browser recovery enabled`:SERVER_MODE?'New form · save it to create a controlled history record':'Your draft is saved automatically in this browser.'}
function setData(d, save = true) {
  centralFormId = d.formId || null;
  centralFormNumber = d.formNumber || '';
  centralVersion = Number(d.formVersion || 0);
  detailFields = Array.isArray(d.detailFields)
    ? d.detailFields.map(f => ({...f, value: f.value || '', required: !!f.required}))
    : defaultDetails().map(f => ({...f, value: d[f.id] || ''}));
  rows = (d.rows || []).map(r => ({...r, required: r.required !== false}));
  referenceAttachments = SERVER_MODE && Array.isArray(d.referenceAttachments)
    ? clone(d.referenceAttachments)
    : [];
  nextId = Math.max(d.nextId || 1, 1, ...rows.map(r => Number(r.id) + 1));
  nextFieldId = Math.max(d.nextFieldId || 1, 1, ...detailFields.map(f => {
    const m = String(f.id).match(/^custom_(\d+)$/);
    return m ? Number(m[1]) + 1 : 1;
  }));
  renderDetails();
  render();
  if (referencePanel) {
    $('referenceFile').value = '';
    $('referencePages').value = '';
    referenceStatus('');
    renderReferences();
  }
  updateRecordSummary();
  status('');
  if (save) saveNow();
}
function blank(){setData({detailFields:defaultDetails(),rows:[{id:1,text:'',classification:'Essential',required:true}],nextId:2,nextFieldId:1})}
function confirmReplace(){return !referenceAttachments.length&&!detailFields.some(f=>(f.value||'').trim())&&!rows.some(r=>r.text.trim())||confirm('Replace the current form? Your current draft is saved locally, but this action will overwrite it.')}

function referenceStatus(message, error = false) {
  const feedback = $('referenceStatus');
  feedback.textContent = message;
  feedback.classList.toggle('error', error);
}

function referencePageCount(attachments) {
  return attachments.reduce((total, reference) => total + reference.pageCount, 0);
}

function renderReferences() {
  const list = $('referenceList');
  list.replaceChildren();
  list.hidden = referenceAttachments.length === 0;
  for (const reference of referenceAttachments) {
    const item = document.createElement('div');
    item.className = 'field-card';
    const name = document.createElement('strong');
    name.textContent = reference.name;
    const controls = document.createElement('div');
    controls.className = 'field-options';
    const view = document.createElement('a');
    view.href = '/api/forms/references/' + encodeURIComponent(reference.id);
    view.target = '_blank';
    view.rel = 'noopener';
    view.textContent = 'View ' + reference.pageCount + (reference.pageCount === 1 ? ' page' : ' pages');
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'danger compact';
    remove.textContent = 'Remove';
    remove.setAttribute('aria-label', 'Remove ' + reference.name);
    remove.onclick = () => {
      const index = referenceAttachments.indexOf(reference);
      if (index < 0) return;
      referenceAttachments.splice(index, 1);
      renderReferences();
      saveNow();
      referenceStatus('Reference removed from this draft.');
    };
    controls.append(view, remove);
    item.append(name, controls);
    list.append(item);
  }
}

async function responseError(response, fallback) {
  return response.json().then(
    data => new Error(typeof data.detail === 'string' ? data.detail : data.error || fallback),
    () => new Error(fallback)
  );
}

if (referencePanel) {
  referencePanel.hidden = !SERVER_MODE;
  const fileInput = $('referenceFile');
  const pagesInput = $('referencePages');
  const addReference = $('addReference');
  addReference.onclick = async () => {
    const file = fileInput.files[0];
    if (!file) {
      referenceStatus('Choose a PDF, PNG or JPEG file.', true);
      return;
    }
    if (file.size > 50 * 1024 * 1024) {
      referenceStatus('Reference files must be 50 MB or smaller.', true);
      return;
    }
    const draftReferences = referenceAttachments;
    const body = new FormData();
    body.append('file', file);
    body.append('pages', pagesInput.value.trim());
    addReference.disabled = fileInput.disabled = pagesInput.disabled = true;
    referenceStatus('Adding reference pages…');
    try {
      const response = await fetch('/api/forms/references', {method: 'POST', body});
      if (!response.ok) throw await responseError(response, 'The reference could not be added.');
      const reference = await response.json();
      if (!referencePanel.isConnected || referenceAttachments !== draftReferences) return;
      if (referencePageCount([...draftReferences, reference]) > MAX_REFERENCE_PAGES) {
        throw new Error('Use up to ' + MAX_REFERENCE_PAGES + ' reference pages per form.');
      }
      draftReferences.push(reference);
      fileInput.value = '';
      pagesInput.value = '';
      renderReferences();
      saveNow();
      referenceStatus('Reference pages added to this draft.');
    } catch (error) {
      if (referencePanel.isConnected && referenceAttachments === draftReferences) {
        referenceStatus(error.message, true);
      }
    } finally {
      addReference.disabled = fileInput.disabled = pagesInput.disabled = false;
    }
  };
}
$('add').onclick=()=>{addRow();$('rows').lastElementChild.querySelector('textarea').focus()};
$('addField').onclick=()=>{const number=detailFields.filter(f=>String(f.id).startsWith('custom_')).length+1;detailFields.push({id:'custom_'+nextFieldId++,label:'Additional detail '+number,value:'',placeholder:'Enter additional detail',required:false,maxLength:300});renderDetails();scheduleSave();setTimeout(()=>{const inputs=$('detailFields').querySelectorAll('input:not([type=checkbox])');inputs[inputs.length-1]?.focus()},0)};
$('reset').onclick=()=>{if(confirmReplace()){blank();status('A new blank form is ready.')}};
$('example').onclick=()=>{if(!confirmReplace())return;const details=defaultDetails();for(const f of details)f.value={tender:'DEMO-001',part:'DMM-01',qty:'02 (Two)',product:'Digital Multimeter'}[f.id];setData({detailFields:details,nextId:6,rows:[{id:1,text:'Display: Digital LCD display with clear reading indication.',classification:'Essential',required:true},{id:2,text:'Measurement: AC/DC voltage, resistance and continuity measurement capability.',classification:'Essential',required:true},{id:3,text:'Accessories: Supply test leads and an operating manual with each instrument.',classification:'Essential',required:true},{id:4,text:'Warranty: Minimum 12 months from acceptance.',classification:'Essential',required:true},{id:5,text:'Protective carrying case shall be provided.',classification:'Desirable',required:true}]});status('Illustrative example loaded. It is now your editable draft.')};
if($('importPdf'))$('importPdf').onclick=async()=>{const file=$('normalPdfInput')?.files?.[0];if(!file){status('Choose a PDF to import.',true);return}if(file.size>50*1024*1024){status('The PDF exceeds the 50 MB upload limit.',true);return}if(!confirmReplace())return;const button=$('importPdf');button.disabled=true;button.textContent='Extracting...';status('Extracting text and mapping fields...');try{const body=new FormData();body.append('file',file);const response=await fetch('/api/forms/import-pdf',{method:'POST',body});const result=await response.json();if(!response.ok)throw Error(result.detail||'The PDF could not be imported.');setData({...result,formId:null,formNumber:'',formVersion:0});const warning=(result.warnings||[]).join(' ');$('importSummary').textContent=`${result.file}: ${result.pages} page${result.pages===1?'':'s'}, ${result.detailFields.length} detail fields and ${result.rows.length} requirements mapped.${warning?' '+warning:''}`;status(`PDF mapped into an editable draft. Review every field before generating.${warning?' '+warning:''}`,!!warning)}catch(error){status(error.message||'The PDF could not be imported.',true);$('importSummary').textContent=error.message||'Import failed.'}finally{button.disabled=false;button.textContent='Extract & map PDF'}};
async function getTemplates(){if(SERVER_MODE){const response=await fetch('/api/templates',{cache:'no-store'});if(!response.ok)throw Error('The template database is unavailable.');return response.json()}try{const value=JSON.parse(localStorage.getItem(TEMPLATE_KEY)||'[]');return Array.isArray(value)?value:[]}catch{return []}}
async function saveTemplateItem(item){if(SERVER_MODE){const response=await fetch('/api/templates',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(item)});const result=await response.json();if(!response.ok)throw Error(result.error||'The template could not be saved.')}else{const items=templateCache.slice(),index=items.findIndex(x=>x.id===item.id);if(index>=0)items[index]=item;else items.push(item);localStorage.setItem(TEMPLATE_KEY,JSON.stringify(items))}}
async function deleteTemplateItem(id){if(SERVER_MODE){const response=await fetch('/api/templates/'+encodeURIComponent(id),{method:'DELETE'});const result=await response.json();if(!response.ok)throw Error(result.error||'The template could not be deleted.')}else localStorage.setItem(TEMPLATE_KEY,JSON.stringify(templateCache.filter(x=>x.id!==id)))}
function updateTemplateButtons(){const enabled=!!$('templateSelect').value;$('loadTemplate').disabled=!enabled;$('deleteTemplate').disabled=!enabled}
async function renderTemplates(preferred=''){const select=$('templateSelect'),selected=preferred||select.value;try{templateCache=await getTemplates();select.replaceChildren(new Option('Select a template',''));for(const item of templateCache)select.add(new Option(item.name,item.id));if(templateCache.some(x=>x.id===selected))select.value=selected;$('templateStorage').textContent=SERVER_MODE?'Shared LAN database':'This browser only';updateTemplateButtons()}catch(error){templateCache=[];select.replaceChildren(new Option('Template database unavailable',''));$('templateStorage').textContent='Database unavailable';updateTemplateButtons();status(error.message,true)}}
$('templateSelect').onchange=updateTemplateButtons;
$('saveTemplate').onclick=async()=>{const name=prompt('Template name','Common TEC template');if(!name||!name.trim())return;const clean=name.trim().slice(0,100),existing=templateCache.find(x=>x.name.toLowerCase()===clean.toLowerCase());if(existing&&!confirm(`Replace the existing template "${existing.name}"?`))return;const item={id:existing?.id||'template_'+Date.now(),name:clean,updatedAt:new Date().toISOString(),data:snapshot()};try{await saveTemplateItem(item);await renderTemplates(item.id);status(`Template "${clean}" saved in the ${SERVER_MODE?'shared LAN database':'browser'}.`)}catch(error){status(error.message,true);alert('Cannot save template:\n\n'+error.message)}};
$('loadTemplate').onclick=()=>{const item=templateCache.find(x=>x.id===$('templateSelect').value);if(!item||!confirmReplace())return;setData(clone(item.data));status(`Template "${item.name}" loaded as a new editable form.`)};
$('deleteTemplate').onclick=async()=>{const item=templateCache.find(x=>x.id===$('templateSelect').value);if(!item||!confirm(`Delete template "${item.name}" from the shared list?`))return;try{await deleteTemplateItem(item.id);await renderTemplates();status(`Template "${item.name}" deleted.`)}catch(error){status(error.message,true);alert('Cannot delete template:\n\n'+error.message)}};
function bytesToBase64(bytes){let value='';for(let i=0;i<bytes.length;i+=32768)value+=String.fromCharCode(...bytes.subarray(i,i+32768));return btoa(value)}
async function runFormAction(action) {
  if ($('addReference')?.disabled) {
    status('Wait for the reference upload to finish.', true);
    return;
  }
  const controls = ['saveHistory', 'issueForm', 'preview', 'generate', 'importPdf', 'addReference', 'example', 'reset', 'loadTemplate']
    .map($)
    .filter(control => control && !control.disabled);
  controls.forEach(control => { control.disabled = true; });
  try {
    await action();
  } catch (error) {
    if ($('status')) pdfError(error);
  } finally {
    controls.forEach(control => { control.disabled = false; });
    if ($('templateSelect')) updateTemplateButtons();
  }
}

function saveCentralForm(targetStatus) {
  if (!SERVER_MODE) return;
  return runFormAction(async () => {
    const data = snapshot();
    const formId = centralFormId;
    const issuing = targetStatus === 'Issued';
    const note = prompt('Version note', issuing ? 'Issued fillable PDF' : 'Draft saved from form generator');
    if (note === null) return;
    status(issuing ? 'Preparing issued PDF…' : 'Saving controlled record…');
    const generated = issuing ? await make(false, data.referenceAttachments) : null;
    const payload = {formId, status: targetStatus, changeNote: note, data, actor: 'Local Administrator'};
    if (generated) payload.pdfBase64 = bytesToBase64(generated.bytes);
    const response = await fetch('/api/forms', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    });
    if (!response.ok) throw await responseError(response, 'The form could not be saved.');
    const result = await response.json();
    if (referencePanel && !referencePanel.isConnected) return;
    centralFormId = result.id;
    centralFormNumber = result.formNumber;
    centralVersion = result.version;
    saveNow();
    updateRecordSummary();
    if (generated) download(generated.bytes, filename(generated.d) + '.pdf', 'application/pdf');
    status(`${result.formNumber} version ${result.version} saved as ${result.status}.`);
  });
}
$('saveHistory').onclick=()=>saveCentralForm('Draft');
$('issueForm').onclick=()=>saveCentralForm('Issued');
function download(bytes,name,type){const url=URL.createObjectURL(new Blob([bytes],{type}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000)}
function filename(d){return (d.tender||'TEC').replace(/[^a-zA-Z0-9_-]+/g,'_').slice(0,100)+'_Technical_Specification'}
// PDF generator: native AcroForm, no third-party libraries or network requests.
const widths=[761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 761, 278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584, 761, 556, 556, 222, 556, 333, 1000, 556, 556, 333, 1000, 667, 333, 1000, 556, 611, 556, 556, 222, 222, 333, 333, 350, 556, 1000, 333, 1000, 500, 333, 944, 556, 500, 667, 278, 333, 556, 556, 556, 556, 260, 556, 333, 737, 370, 556, 584, 333, 737, 333, 400, 584, 333, 333, 333, 556, 537, 278, 333, 333, 365, 556, 834, 834, 834, 611, 667, 667, 667, 667, 667, 667, 1000, 722, 667, 667, 667, 667, 278, 278, 278, 278, 722, 722, 778, 778, 778, 778, 778, 584, 778, 722, 722, 722, 722, 667, 667, 611, 556, 556, 556, 556, 556, 556, 889, 500, 556, 556, 556, 556, 278, 278, 278, 278, 556, 556, 556, 556, 556, 556, 556, 584, 611, 556, 556, 556, 556, 500, 556, 500];
const cpSpecial={8364:128,8218:130,402:131,8222:132,8230:133,8224:134,8225:135,710:136,8240:137,352:138,8249:139,338:140,381:142,8216:145,8217:146,8220:147,8221:148,8226:149,8211:150,8212:151,732:152,8482:153,353:154,8250:155,339:156,382:158,376:159};
function normalized(s){return s.replace(/\r\n?/g,'\n').replace(/\t/g,' ').replace(/\u2212/g,'-').replace(/\u2264/g,'<=').replace(/\u2265/g,'>=').replace(/\u03bc/g,'µ');}
function cp(s){return Array.from(s,ch=>{const n=ch.codePointAt(0);if(n>=32&&n<=126||n>=160&&n<=255)return n;if(cpSpecial[n])return cpSpecial[n];throw Error(`Unsupported PDF character: ${ch}. Use English/Latin text, or replace special symbols.`)})}
function literal(s){return '('+cp(s).map(n=>n===40||n===41||n===92?'\\'+String.fromCharCode(n):n>126?'\\'+n.toString(8).padStart(3,'0'):String.fromCharCode(n)).join('')+')'}
function unicode(s){return '<FEFF'+Array.from({length:s.length},(_,i)=>s.charCodeAt(i).toString(16).padStart(4,'0')).join('').toUpperCase()+'>'}
function width(s,size){return cp(s).reduce((a,n)=>a+(widths[n]||556)*size/1000,0)}
function wrap(s,max,size){let out=[];for(const para of s.split('\n')){let line='';for(let word of para.split(/ +/)){if(!word)continue;while(width(word,size)>max){if(line){out.push(line);line=''}let i=1;while(i<word.length&&width(word.slice(0,i+1),size)<=max)i++;out.push(word.slice(0,i));word=word.slice(i)}const trial=line?line+' '+word:word;if(width(trial,size)>max){out.push(line);line=word}else line=trial}out.push(line)}return out}
function valid(){const d=collect(),missing=d.details.filter(f=>f.required&&!f.value);if(missing.length)throw Error('Complete the mandatory field'+(missing.length===1?' ':'s ')+missing.map(f=>`"${f.label}"`).join(', ')+'.');d.details=d.details.filter(f=>f.required);const includedValues=Object.fromEntries(d.details.map(f=>[f.id,f.value]));for(const k of keys)d[k]=includedValues[k]||'';if(d.rows.some(r=>r.required&&!r.text))throw Error('Complete every technical specification selected for the final form.');d.rows=d.rows.filter(r=>r.required&&r.text);if(!d.rows.length)throw Error('Select and complete at least one technical specification for the final form.');if(d.rows.length>500)throw Error('Maximum 500 requirements per form.');for(const f of d.details){f.label=normalized(f.label);f.value=normalized(f.value)}for(const k of keys)d[k]=normalized(d[k]);for(const r of d.rows)r.text=normalized(r.text);for(const v of [...d.details.flatMap(f=>[f.label,f.value]),...d.rows.map(r=>r.text)])for(const line of v.split('\n'))cp(line);return d}
function buildPDF(d,previewPages=null){const obj=[null];const reserve=()=>{obj.push(null);return obj.length-1};const put=(i,s)=>obj[i]=s;const add=s=>{const i=reserve();put(i,s);return i};const ref=i=>`${i} 0 R`;const stream=(s,extra='')=>`<< /Length ${s.length} ${extra} >>\nstream\n${s}\nendstream`;const root=reserve(), tree=reserve(), form=reserve();const helv=add('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>'), bold=add('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>');const fields=[],pages=[];const W=595.28,H=841.89,L=36,R=559.28, TW=R-L;const xs=[L,L+32,L+241,L+315,L+416,R];const navy='0.08 0.18 0.29', muted='0.29 0.37 0.45', ink='0.10 0.15 0.21', border='0.68 0.73 0.78', pale='0.93 0.96 0.99';let page, cmds, ann, y, layout;
function text(x,top,s,size=10,b=false,col=ink){if(layout)layout.push({kind:"text",x,top,s,size,b,col});cmds.push(`BT /${b?'B':'F'} ${size} Tf ${col} rg 1 0 0 1 ${x.toFixed(2)} ${(H-top-size).toFixed(2)} Tm ${literal(s)} Tj ET`)}
function rect(x,top,w,h,fill=null,stroke=border){if(layout)layout.push({kind:"rect",x,top,w,h,fill,stroke});cmds.push(`${fill?fill+' rg ':''}${stroke?stroke+' RG 0.6 w ':''}${x.toFixed(2)} ${(H-top-h).toFixed(2)} ${w.toFixed(2)} ${h.toFixed(2)} re ${fill&&stroke?'B':fill?'f':'S'}`)}
function line(x1,t1,x2,t2){if(layout)layout.push({kind:"line",x1,t1,x2,t2,stroke:border});cmds.push(`${border} RG 0.6 w ${x1.toFixed(2)} ${(H-t1).toFixed(2)} m ${x2.toFixed(2)} ${(H-t2).toFixed(2)} l S`)}
function lines(x,t,ls,size=10,leading=13,b=false){ls.forEach((s,i)=>text(x,t+i*leading,s,size,b))}
function widget(name,tooltip,x,t,w,h,type,value='',hidden=false){if(layout&&!hidden)layout.push({kind:'widget',name,tooltip,x,top:t,w,h,type});const isChoice=type==='choice', multiline=type==='remarks';const flag=hidden?1:isChoice?131072:multiline?4096:0;const box=`[${x.toFixed(2)} ${(H-t-h).toFixed(2)} ${(x+w).toFixed(2)} ${(H-t).toFixed(2)}]`;const ap=add(stream(hidden?'':`q ${pale} rg 0 0 ${w.toFixed(2)} ${h.toFixed(2)} re f 0.52 0.64 0.75 RG 0.7 w 0.35 0.35 ${(w-.7).toFixed(2)} ${(h-.7).toFixed(2)} re S Q`, `/Type /XObject /Subtype /Form /BBox [0 0 ${w.toFixed(2)} ${h.toFixed(2)}] /Resources << /Font << /Helv ${ref(helv)} >> >>`));const id=add(`<< /Type /Annot /Subtype /Widget /FT /${isChoice?'Ch':'Tx'} /T ${literal(name)} /TU ${unicode(tooltip)} /Rect ${box} /P ${ref(page)} /F ${hidden?2:4} /Ff ${flag} /V ${value?unicode(value):'()'} /DV ${value?unicode(value):'()'} /DA (/Helv 9 Tf 0 g) /Q 0 /MK << /BG [0.93 0.96 0.99] /BC [0.52 0.64 0.75] >> /BS << /W 0.7 /S /S >> /AP << /N ${ref(ap)} >> ${isChoice?'/Opt [() (Complied) (Not Complied)] /I [0]':hidden?'':multiline?'/MaxLen 300':'/MaxLen 100'} >>`);fields.push(id);ann.push(id)}
function hidden(name,value){widget(name,name,L,20,1,1,'text',value,true)}
function headerTable(){rect(L,y,TW,29,'0.89 0.93 0.96');for(const x of xs.slice(1,-1))line(x,y,x,y+29);const labels=[['Sl.','No.'],['Technical specification'],['Essential /','Desirable'],['Vendor','compliance'],['Vendor remarks /','deviations']];labels.forEach((ls,i)=>lines(xs[i]+5,y+4,ls,9,11,true));y+=29}
function start(first){page=reserve();pages.push(page);cmds=[];ann=[];layout=previewPages?[]:null;if(layout)previewPages.push(layout);text(L,27,'HINDUSTAN AERONAUTICS LIMITED',11,true,navy);text(L,44,'TECHNICAL SPECIFICATION & VENDOR COMPLIANCE',14,true,navy);line(L,68,R,68);y=79;if(first){for(const f of d.details){const ls=wrap(f.value||'NIL',TW-151,10),h=Math.max(24,ls.length*12+10);if(y+h>645)throw Error('The tender detail fields use too much PDF space. Shorten long values or remove unused fields.');rect(L,y,TW,h);line(L+145,y,L+145,y+h);lines(L+6,y+5,wrap(f.label+(f.required?' *':''),133,9),9,11,true);lines(L+151,y+5,ls,10,12);y+=h;hidden(f.id,f.value)}y+=12;text(L,y,'Vendor / company name:',10,true);widget('vendor_name','Vendor company name',L+128,y-3,TW-128,25,'text');y+=34;rect(L,y,TW,39,pale);text(L+8,y+5,'INSTRUCTIONS',9,true,navy);text(L+8,y+20,'Select Complied or Not Complied for each requirement. Enter deviations in Remarks. Save the fillable PDF.',9);y+=47}else{const refLines=wrap('Tender: '+(d.tender||'NIL')+'  |  Part: '+(d.part||'NIL'),TW,9);lines(L,y,refLines,9,12);y+=refLines.length*12+10}headerTable()}
function finish(){line(L,799,R,799);text(L,806,'TEC | Technical specification and vendor compliance',8,false,muted);text(R-56,806,`Page ${pages.length}`,8,false,muted);const content=add(stream(cmds.join('\n')));put(page,`<< /Type /Page /Parent ${ref(tree)} /MediaBox [0 0 ${W} ${H}] /Resources << /Font << /F ${ref(helv)} /B ${ref(bold)} >> >> /Contents ${ref(content)} /Annots [${ann.map(ref).join(' ')}] /Tabs /R >>`)}
start(true);for(const [index,r] of d.rows.entries()){const ls=wrap(r.text,xs[2]-xs[1]-12,9.5);const h=Math.max(72,ls.length*12+14);if(y+h>787){finish();start(false)}if(y+h>787)throw Error(`Requirement ${index+1} is too long for one PDF page. Split it into smaller requirements.`);rect(L,y,TW,h,null);for(const x of xs.slice(1,-1))line(x,y,x,y+h);text(xs[0]+6,y+6,String(index+1),10,true);lines(xs[1]+6,y+6,ls,9.5,12);text(xs[2]+5,y+6,r.classification,9);const id='req_'+String(r.id).padStart(4,'0');widget(id+'_compliance',`Requirement ${index+1}: compliance`,xs[3]+5,y+7,xs[4]-xs[3]-10,24,'choice');widget(id+'_remarks',`Requirement ${index+1}: remarks`,xs[4]+5,y+5,xs[5]-xs[4]-10,h-10,'remarks');hidden(id+'_description',r.text);hidden(id+'_classification',r.classification);hidden(id+'_serial',String(index+1));y+=h}finish();put(tree,`<< /Type /Pages /Kids [${pages.map(ref).join(' ')}] /Count ${pages.length} >>`);put(form,`<< /Fields [${fields.map(ref).join(' ')}] /DR << /Font << /Helv ${ref(helv)} >> >> /DA (/Helv 9 Tf 0 g) /NeedAppearances false >>`);put(root,`<< /Type /Catalog /Pages ${ref(tree)} /AcroForm ${ref(form)} >>`);let out='%PDF-1.7\n', offsets=[0];for(let i=1;i<obj.length;i++){offsets.push(out.length);out+=`${i} 0 obj\n${obj[i]}\nendobj\n`}const xref=out.length;out+=`xref\n0 ${obj.length}\n0000000000 65535 f \n`+offsets.slice(1).map(n=>String(n).padStart(10,'0')+' 00000 n \n').join('')+`trailer\n<< /Size ${obj.length} /Root ${ref(root)} >>\nstartxref\n${xref}\n%%EOF\n`;return new TextEncoder().encode(out)}
async function make(withPreview = false, attachments = referenceAttachments) {
  const d = valid();
  const pages = withPreview ? [] : null;
  let bytes = buildPDF(d, pages);
  const referencePages = referencePageCount(attachments);
  if (attachments.length) {
    const body = new FormData();
    body.append('file', new Blob([bytes], {type: 'application/pdf'}), 'specification.pdf');
    for (const reference of attachments) body.append('referenceIds', reference.id);
    const response = await fetch('/api/forms/with-references', {method: 'POST', body});
    if (!response.ok) throw await responseError(response, 'The reference pages could not be added to the PDF.');
    bytes = new Uint8Array(await response.arrayBuffer());
  }
  return {d, pages, bytes, referencePages};
}

$('generate').onclick = () => runFormAction(async () => {
  status('Preparing PDF…');
  const {d, bytes} = await make();
  if (referencePanel && !referencePanel.isConnected) return;
  download(bytes, filename(d) + '.pdf', 'application/pdf');
  status('PDF downloaded. Open it in a PDF reader to fill and save vendor responses.');
});
// Render the same page layout as the PDF without relying on the browser PDF plug-in.
const SVG='http://www.w3.org/2000/svg';
function svg(tag,attrs={}){const el=document.createElementNS(SVG,tag);for(const [key,value] of Object.entries(attrs))el.setAttribute(key,String(value));return el}
function color(value){return value?'rgb('+value.split(' ').map(x=>Math.round(Number(x)*255)).join(',')+')':'none'}
function renderPreview(pages){const container=$('previewPages');container.replaceChildren();const fragment=document.createDocumentFragment();
 for(const [i,items] of pages.entries()){
  const sheet=document.createElement('section');sheet.className='preview-sheet';sheet.setAttribute('aria-label',`PDF page ${i+1}`);
  const canvas=svg('svg',{viewBox:'0 0 595.28 841.89',width:'595.28',height:'841.89',role:'group','aria-label':`Technical specification page ${i+1}`});
  for(const a of items){let el;
   if(a.kind==='text'){el=svg('text',{x:a.x,y:a.top+a.size,fill:color(a.col),'font-family':'Arial, Helvetica, sans-serif','font-size':a.size,'font-weight':a.b?'bold':'normal'});el.textContent=a.s;}
   else if(a.kind==='rect'){el=svg('rect',{x:a.x,y:a.top,width:a.w,height:a.h,fill:color(a.fill),stroke:color(a.stroke),'stroke-width':.6});}
   else if(a.kind==='line'){el=svg('line',{x1:a.x1,y1:a.t1,x2:a.x2,y2:a.t2,stroke:color(a.stroke),'stroke-width':.6});}
   else if(a.kind==='widget'){
    el=svg('foreignObject',{x:a.x,y:a.top,width:a.w,height:a.h});
    const field=document.createElement(a.type==='choice'?'select':a.type==='remarks'?'textarea':'input');field.className='preview-field';field.setAttribute('aria-label',a.tooltip);field.dataset.fieldName=a.name;
    if(a.type==='choice'){for(const v of ['', 'Complied','Not Complied'])field.add(new Option(v||'Select',v));}
    else {field.maxLength=a.type==='remarks'?300:100; if(a.type==='remarks')field.placeholder='Remarks';}
    el.append(field);
   }
   if(el)canvas.append(el);
  }
  sheet.append(canvas);fragment.append(sheet);
 }
 container.append(fragment);$('pageCount').textContent=`${pages.length} page${pages.length===1?'':'s'}`;container.scrollTop=0;container.scrollLeft=0;
}
$('preview').onclick = () => runFormAction(async () => {
  status('Preparing preview…');
  const generated = await make(true);
  if (referencePanel && !referencePanel.isConnected) return;
  previewData = generated;
  if (previewURL) URL.revokeObjectURL(previewURL);
  previewURL = URL.createObjectURL(new Blob([generated.bytes], {type: 'application/pdf'}));
  $('openActualPDF').href = previewURL;
  renderPreview(generated.pages);
  if (generated.referencePages) {
    const link = document.createElement('a');
    link.className = 'button-link';
    link.href = previewURL + '#page=' + (generated.pages.length + 1);
    link.target = '_blank';
    link.rel = 'noopener';
    link.textContent = 'Open reference pages in the PDF';
    $('previewPages').append(link);
    $('pageCount').textContent += ' + ' + generated.referencePages + ' reference ' +
      (generated.referencePages === 1 ? 'page' : 'pages');
  }
  $('dialog').showModal();
  status('');
});
$('previewDownload').onclick=()=>{if(previewData)download(previewData.bytes,filename(previewData.d)+'.pdf','application/pdf')};
$('close').onclick=()=>$('dialog').close();
$('dialog').addEventListener('close',()=>{$('previewPages').replaceChildren();$('openActualPDF').removeAttribute('href');if(previewURL)URL.revokeObjectURL(previewURL);previewURL=null;previewData=null});
window.addEventListener('pagehide',saveNow);
async function initialise(){if(SERVER_MODE){if($('dashboardLink'))$('dashboardLink').hidden=false;$('saveHistory').hidden=false;$('issueForm').hidden=false}await renderTemplates();try{const saved=JSON.parse(localStorage.getItem(DRAFT_KEY)||'null');if(saved&&Array.isArray(saved.detailFields)){setData(saved,false);status('Your saved draft was restored.')}else blank()}catch{blank();status('The saved draft could not be read, so a blank form was opened.',true)}const requested=SERVER_MODE?new URLSearchParams(location.search).get('form'):null;if(requested){try{const result=await fetch('/api/forms/'+encodeURIComponent(requested)).then(async response=>{const value=await response.json();if(!response.ok)throw Error(value.error||'Form not found');return value});setData({...result.data,formId:result.form.id,formNumber:result.form.form_number,formVersion:result.form.latest_version},false);saveNow();status(`${result.form.form_number} version ${result.form.latest_version} loaded from history.`)}catch(error){status(error.message,true)}}}
initialise();
};
