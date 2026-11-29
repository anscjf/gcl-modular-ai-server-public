/** Visitor-owned operating records. Shared server projects are never accessed. */
export const OPERATIONS_STORAGE_KEY='gcl-public-operations-v1';
const MAX_RECORDS=200,REPORT_LIMIT=40;
const statuses={normal:'여유 확보',watch:'주의',risk:'결로 위험',stale:'30분 경과',unknown:'표면온도 없음'};
const fields={indoor_c:[-20,60],indoor_rh:[1,100],surface_c:[-40,80],outdoor_c:[-50,60],co2_ppm:[250,10000]};
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const display=value=>value==null?'—':String(value);
const stamp=value=>new Date(value).toLocaleString('ko-KR',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});

export function normalizeOperationReading(value){
 if(!value||typeof value!=='object'||Array.isArray(value)||value.source!=='manual')throw Error('운영 입력 형식 확인 필요');
 if(typeof value.sensor_id!=='string'||!/^[A-Za-z0-9_.-]{1,80}$/.test(value.sensor_id))throw Error('측정 지점 확인 필요');
 if(typeof value.measured_at!=='string'||!/(?:Z|[+-]\d{2}:\d{2})$/.test(value.measured_at)||!Number.isFinite(Date.parse(value.measured_at)))throw Error('기록 시각 확인 필요');
 const reading={sensor_id:value.sensor_id,measured_at:new Date(value.measured_at).toISOString(),source:'manual'};
 for(const [key,[low,high]] of Object.entries(fields)){
  const number=value[key];
  if(number==null&&!['indoor_c','indoor_rh'].includes(key)){reading[key]=null;continue;}
  if(typeof number!=='number'||!Number.isFinite(number)||number<low||number>high)throw Error('운영 입력 범위 확인 필요');
  reading[key]=number;
 }
 return reading;
}

function checkedResult(result,requested){
 const reading=normalizeOperationReading(result?.reading);
 if(requested&&JSON.stringify(reading)!==JSON.stringify(normalizeOperationReading(requested)))throw Error('요청과 운영 분석 결과 불일치');
 const assessment=result.assessment,calculated=Date.parse(result.calculated_at),time=Date.parse(reading.measured_at);
 if(!Number.isFinite(calculated)||!assessment||!Object.hasOwn(statuses,assessment.status)||
    typeof result.input_fingerprint!=='string'||!/^[a-f0-9]{64}$/.test(result.input_fingerprint)||
    result.storage!=='stateless'||typeof result.model_version!=='string'||result.model_version.length>80)
  throw Error('운영 분석 응답 확인 필요');
 const q=Math.log(reading.indoor_rh/100)+17.62*reading.indoor_c/(243.12+reading.indoor_c),dew=243.12*q/(17.62-q);
 const margin=reading.surface_c==null?null:reading.surface_c-dew,stale=calculated-time>1800000;
 const expected=stale?'stale':margin==null?'unknown':margin<=0?'risk':margin<2?'watch':'normal';
 if(assessment.status!==expected||assessment.stale!==stale||assessment.automatic_control!==false||
    typeof assessment.dewpoint_c!=='number'||Math.abs(assessment.dewpoint_c-dew)>.011||
    (margin==null?assessment.margin_c!==null:typeof assessment.margin_c!=='number'||Math.abs(assessment.margin_c-margin)>.011)||
    !Array.isArray(assessment.advice)||assessment.advice.length>10||assessment.advice.some(v=>typeof v!=='string'||v.length>1000))
  throw Error('운영 계산값 확인 필요');
 return{reading,assessment:{status:assessment.status,dewpoint_c:assessment.dewpoint_c,margin_c:assessment.margin_c,
  advice:[...assessment.advice],stale,automatic_control:false},calculated_at:new Date(calculated).toISOString(),
  input_fingerprint:result.input_fingerprint,model_version:result.model_version,storage:'stateless'};
}

function checkContext(context){
 if(typeof context!=='string'||context.length>2000)throw Error('운영 기록 대상 확인 필요');
 let parsed;try{parsed=JSON.parse(context);}catch{throw Error('운영 기록 대상 확인 필요');}
 if(!parsed||typeof parsed!=='object'||Array.isArray(parsed)||typeof parsed.name!=='string'||parsed.name.length>100)throw Error('운영 기록 대상 확인 필요');
 return context;
}

export function createOperationsStore(storage){
 function all(){
  let raw;try{raw=storage.getItem(OPERATIONS_STORAGE_KEY);}catch{throw Error('브라우저 기록 저장소 접근 불가');}
  if(raw==null)return[];
  let records;try{if(raw.length>2000000)throw Error();records=JSON.parse(raw);if(!Array.isArray(records)||records.length>MAX_RECORDS)throw Error();}
  catch{throw Error('운영 기록 파일 확인 필요');}
  return records.map(row=>({...checkedResult(row),context:checkContext(row.context)}));
 }
 function list(context){checkContext(context);return all().filter(row=>row.context===context).sort((a,b)=>Date.parse(b.reading.measured_at)-Date.parse(a.reading.measured_at)).slice(0,REPORT_LIMIT);}
 function add(context,result){
  checkContext(context);const row={...checkedResult(result),context},records=all();
  const next=[row,...records.filter(old=>!(old.context===context&&old.input_fingerprint===row.input_fingerprint))].slice(0,MAX_RECORDS);
  try{storage.setItem(OPERATIONS_STORAGE_KEY,JSON.stringify(next));}catch{throw Error('운영 기록 저장 실패 · 브라우저 저장 공간 확인');}
  return row;
 }
 return{list,add};
}

export function operationChart(records){
 const rows=[...records].sort((a,b)=>Date.parse(a.reading.measured_at)-Date.parse(b.reading.measured_at));
 const valid=rows.filter(row=>row.assessment.margin_c!==null);
 if(!valid.length)return'<div class="empty-state">표면온도 기록 없음</div>';
 const width=720,left=44,right=706,top=22,bottom=156,values=valid.map(row=>row.assessment.margin_c);
 const low=Math.min(-1,...values.map(v=>v-1)),high=Math.max(3,...values.map(v=>v+1));
 const times=rows.map(row=>Date.parse(row.reading.measured_at)),start=Math.min(...times),end=Math.max(...times);
 const x=i=>start===end?(left+right)/2:left+(times[i]-start)/(end-start)*(right-left),y=v=>bottom-(v-low)/(high-low)*(bottom-top);
 let content=[low,0,2,high].map(v=>`<line x1="${left}" x2="${right}" y1="${y(v)}" y2="${y(v)}" stroke="#dce2e9"/><text x="${left-9}" y="${y(v)+4}" text-anchor="end" fill="#627080" font-size="12">${v.toFixed(1)}</text>`).join('');
 let previous=null;
 rows.forEach((row,i)=>{const v=row.assessment.margin_c;if(v===null){previous=null;return;}const point=[x(i),y(v)];
  if(previous)content+=`<line x1="${previous[0]}" y1="${previous[1]}" x2="${point[0]}" y2="${point[1]}" stroke="#315ee8" stroke-width="2"/>`;
  content+=`<circle cx="${point[0]}" cy="${point[1]}" r="3.5" fill="#315ee8"><title>${esc(stamp(row.reading.measured_at))} · ${v} °C</title></circle>`;previous=point;
 });
 return`<svg viewBox="0 0 ${width} 200" width="100%" role="img" aria-label="기록 시각별 결로 여유 추이"><title>결로 여유 추이</title>${content}<text x="8" y="14" fill="#627080" font-size="12">°C</text><text x="${left}" y="184" fill="#627080" font-size="12">${esc(stamp(rows[0].reading.measured_at))}</text>${start===end?'':`<text x="${right}" y="184" text-anchor="end" fill="#627080" font-size="12">${esc(stamp(rows.at(-1).reading.measured_at))}</text>`}</svg>`;
}

function browserDownload(blob,name){
 const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=name;
 document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
}

export function mountPublicOperations({api,getContext,isPublic,storage=localStorage,request=(...args)=>window.fetch(...args),error=()=>{},download=browserDownload}){
 const store=createOperationsStore(storage),table=document.querySelector('#observation-table'),summary=document.querySelector('#observation-summary');
 let host=document.querySelector('#operation-history-place'),busy=false;
 if(!host&&table){host=document.createElement('section');host.id='operation-history-place';host.innerHTML='<div class="panel-heading"><h2>결로 여유</h2><div><button type="button" class="plain" id="operation-json">JSON 저장</button> <button type="button" class="plain" id="operation-pdf">PDF 저장</button></div></div><div id="operation-history-chart"></div><p id="operation-history-status" role="status"></p>';table.before(host);}
 const find=id=>document.querySelector(id),json=find('#operation-json'),pdf=find('#operation-pdf');
 const status=text=>{const node=find('#operation-history-status');if(node)node.textContent=text;};
 function current(){return store.list(getContext());}
 function refresh(){
  if(host)host.hidden=!isPublic();if(!isPublic())return[];
  const rows=current(),latest=rows[0];
  if(json)json.disabled=!rows.length;if(pdf)pdf.disabled=busy||!rows.length;
  if(summary)summary.innerHTML=[['최근 실내온도',latest?.reading.indoor_c,'°C'],['최근 실내습도',latest?.reading.indoor_rh,'%'],['표면온도 여유',latest?.assessment.margin_c,'°C']].map(([name,value,unit])=>`<div><span>${name}</span><strong>${esc(display(value))}<small>${unit}</small></strong></div>`).join('');
  if(table)table.innerHTML=rows.length?'<table><thead><tr><th>기록 시각</th><th>실내온도</th><th>습도</th><th>표면온도</th><th>결로 여유</th><th>상태</th></tr></thead><tbody>'+rows.map(({reading:r,assessment:a})=>`<tr><td>${esc(stamp(r.measured_at))}</td><td>${r.indoor_c} °C</td><td>${r.indoor_rh}%</td><td>${display(r.surface_c)} °C</td><td>${display(a.margin_c)} °C</td><td>${Date.now()-Date.parse(r.measured_at)>1800000?'30분 경과':statuses[a.status]}</td></tr>`).join('')+'</tbody></table>':'<div class="empty-state">아직 기록 없음</div>';
  const chart=find('#operation-history-chart');if(chart)chart.innerHTML=rows.length?operationChart(rows):'';
  return rows;
 }
 async function record(reading,context=getContext()){
  if(!isPublic())throw Error('공개 운영 기록 경로 확인 필요');
  checkContext(context);const requested=normalizeOperationReading(reading);
  const response=await api('/api/public/operations/analyse',{reading:requested});
  const result=checkedResult(response,requested);store.add(context,result);
  refresh();status('기록 저장 완료');return result;
 }
 function downloadJSON(){
  if(!isPublic())throw Error('공개 운영 기록 경로 확인 필요');const context=getContext(),rows=store.list(context);
  if(!rows.length)throw Error('저장된 운영 기록 없음');
  const data={schema:'gcl.operations.v1',context:JSON.parse(context),exported_at:new Date().toISOString(),source:'manual',records:rows.map(({context,...row})=>row)};
  download(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}),'GCL-운영기록.json');return data;
 }
 async function downloadPDF(){
  if(busy)return;if(!isPublic())throw Error('공개 운영 기록 경로 확인 필요');
  const context=getContext(),rows=store.list(context);if(!rows.length)throw Error('저장된 운영 기록 없음');
  const snapshot=JSON.stringify(rows),controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),90000);
  busy=true;refresh();status('보고서 생성 중');
  try{
   const response=await request('/api/public/operations/report',{method:'POST',headers:{'Content-Type':'application/json','X-Gyeop-Mode':'demo'},body:JSON.stringify({project_name:JSON.parse(context).name||'운영 기록',readings:rows.map(row=>row.reading)}),signal:controller.signal});
   if(!response.ok){let message;try{message=(await response.json()).detail;}catch{}throw Error(typeof message==='string'?message:'운영 보고서 생성 실패');}
   if(!response.headers.get('content-type')?.includes('application/pdf'))throw Error('운영 보고서 형식 확인 필요');
   const data=await response.arrayBuffer();if(new TextDecoder().decode(data.slice(0,5))!=='%PDF-')throw Error('운영 보고서 파일 확인 필요');
   if(!isPublic()||getContext()!==context||JSON.stringify(store.list(context))!==snapshot)throw Error('운영 기록 변경 · 보고서 다시 생성');
   download(new Blob([data],{type:'application/pdf'}),'GCL-운영보고서.pdf');status('보고서 저장 완료');
  }catch(cause){status('보고서 생성 실패');throw cause;}finally{clearTimeout(timeout);busy=false;refresh();}
 }
 const safeRefresh=()=>{try{refresh();}catch(cause){status(cause.message);if(json)json.disabled=true;if(pdf)pdf.disabled=true;error(cause);}};
 if(json)json.addEventListener('click',()=>{try{downloadJSON();}catch(cause){error(cause);}});
 if(pdf)pdf.addEventListener('click',()=>{downloadPDF().catch(error);});
 for(const event of ['observation-recorded','service-capabilities','design-values','design-invalidated'])window.addEventListener(event,safeRefresh);
 window.addEventListener('workspace-stage',event=>{if(event.detail==='operate')safeRefresh();});
 safeRefresh();
 return{record,refresh:safeRefresh,records:current,downloadJSON,downloadPDF};
}
