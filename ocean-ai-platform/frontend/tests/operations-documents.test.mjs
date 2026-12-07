import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {Window} from 'happy-dom';
import {compile,frontend} from './qc-sample-workspace-runtime.mjs';

const win=new Window({url:'http://localhost/reports'});
for(const name of ['window','document','HTMLElement','Element','Node','MouseEvent','KeyboardEvent','Event','MutationObserver','FormData'])globalThis[name]=name==='window'?win:win[name];
Object.defineProperty(globalThis,'navigator',{value:win.navigator,configurable:true});
globalThis.IS_REACT_ACT_ENVIRONMENT=true;
const React=await import('react'),{act}=React,{createRoot}=await import('react-dom/client');
const {MemoryRouter,useLocation}=await import('react-router-dom');
const Reports=(await import(compile(resolve(frontend,'pages/Reports.tsx')))).default;
const Service=(await import(compile(resolve(frontend,'components/ServiceWorkspace.tsx')))).default;
const client=await import(compile(resolve(frontend,'api/client.ts'))),originalGet=client.apiClient.get,originalPost=client.apiClient.post;
let root,container,requests,route;
const report=(id,status)=>({report_id:id,report_title:'보고서 '+id,report_type:'quality',status,summary:'실제 등록 요약 '+id,created_at:'2026-07-09T12:00:00',updated_at:'2026-07-09T12:00:00',period_start:'2026-07-08',period_end:'2026-07-09',created_by:'fixture-author',approved_by:null});
const docs=[{document_id:'D1',document_title:'수온 검토 문서',document_type:'technical'},{document_id:'D2',document_title:'염분 검토 문서',document_type:'quality'}];
function Capture(){route=useLocation();return null;}
async function flush(){await act(async()=>{await new Promise(resolve=>setTimeout(resolve,15));});}
function baseGet(url){
 if(url.endsWith('/reports'))return {reports:[report('R1','DRAFT'),report('R2','REVIEW')]};
 if(url.includes('/rag/documents'))return {documents:docs};
 if(url.endsWith('/rag/ingestion/status'))return {unique_successful_documents:2,indexed_chunks:2};
 if(url.includes('/rag/chunks/')){const id=url.includes('/D1?')?'D1':'D2';return {document_id:id,total:1,chunks:[{chunk_id:id+'-chunk',chunk_text:id+' exact stored text',page_no:1,section_name:'기록',document_title:docs.find(d=>d.document_id===id).document_title}]};}
 if(url.endsWith('/session'))throw new Error('No authenticated actor');
 throw new Error('Unexpected GET '+url);
}
async function mount(Component,entry,getHook,postHook){
 requests=[];client.apiClient.get=async(url,config={})=>{requests.push({method:'GET',url,config});return {data:getHook?await getHook(url,config):baseGet(url)};};
 client.apiClient.post=async(url,body,config={})=>{requests.push({method:'POST',url,body,config});return {data:postHook?await postHook(url,body,config):{}};};
 container=document.createElement('div');document.body.append(container);root=createRoot(container);
 await act(async()=>root.render(React.createElement(MemoryRouter,{initialEntries:[entry]},React.createElement(Capture),React.createElement(Component))));await flush();
}
async function dispose(){await act(async()=>root?.unmount());container?.remove();root=null;client.apiClient.get=originalGet;client.apiClient.post=originalPost;await win.happyDOM.cancelAsync();}
const button=text=>[...container.querySelectorAll('button')].find(b=>b.textContent===text);
async function click(node){assert.ok(node);await act(async()=>node.dispatchEvent(new MouseEvent('click',{bubbles:true})));await flush();}
async function change(node,value){await act(async()=>{Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node),'value').set.call(node,value);node.dispatchEvent(new Event('input',{bubbles:true}));node.dispatchEvent(new Event('change',{bubbles:true}));});await flush();}

test('Reports combine genuine registries; URL keyword filters both without creating a report or granting approval',async()=>{
 try{
  await mount(Reports,'/reports?q=수온');
  assert.equal(container.querySelector('[aria-label="보고서·문서 검색"]').value,'수온');
  assert.ok(button('수온 검토 문서'));assert.equal(button('염분 검토 문서'),undefined);
  assert.ok(requests.every(r=>r.method==='GET'));
  await change(container.querySelector('[aria-label="보고서·문서 검색"]'),'보고서 R2');
  assert.equal(new URLSearchParams(route.search).get('q'),'보고서 R2');
  await click(button('보고서 R2'));
  assert.equal(new URLSearchParams(route.search).get('report'),'R2');
  assert.equal(button('검토 후 승인').disabled,true);
  await click(button('검토 권한 확인'));
  assert.equal(button('검토 후 승인').disabled,true);
  assert.match(container.textContent,/담당자 연결 후 권한을 다시 확인/);
  assert.ok(requests.every(r=>r.method==='GET'));
 }finally{await dispose();}
});

test('Changing document aborts old chunk transport and late text never appears under the new selection',async()=>{
 let pending,signal;
 try{
  await mount(Reports,'/reports',async(url,config)=>{if(url.includes('/rag/chunks/D1?')){signal=config.signal;return new Promise(resolve=>{pending=resolve;});}return baseGet(url);});
  await click(button('수온 검토 문서'));assert.ok(pending);
  await click(button('염분 검토 문서'));assert.equal(signal.aborted,true);
  assert.match(container.textContent,/D2 exact stored text/);
  pending({document_id:'D1',total:1,chunks:[{chunk_id:'old',chunk_text:'OLD TEXT MUST NOT LEAK',page_no:1}]});await flush();
  assert.doesNotMatch(container.textContent,/OLD TEXT MUST NOT LEAK/);
  assert.match(container.textContent,/D2 exact stored text/);
 }finally{await dispose();}
});

test('RAG search posts the exact question as query, exposes stored evidence, and opens its indexed document',async()=>{
 try{
  await mount(Reports,'/reports',undefined,async(url,body)=>{assert.equal(url,'/api/rag/hybrid-search');return {query:body.query,vector_status:'UNAVAILABLE',results:[{document_id:'D1',document_name:'수온 검토 문서',chunk_id:'chunk-1',chunk:'원문 근거 보존',page:2,retrieval_method:'KEYWORD'}]};});
  await change(container.querySelector('[aria-label="RAG 문서 내용 검색"]'),'수온 기준');
  await act(async()=>container.querySelector('.ops-rag-form').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));await flush();
  const request=requests.find(r=>r.method==='POST');assert.deepEqual(request.body,{query:'수온 기준',top_k:5});
  assert.match(container.textContent,/원문 근거 보존/);assert.match(container.textContent,/Vector UNAVAILABLE/);
  await click(container.querySelector('.ops-rag-results button'));
  assert.equal(new URLSearchParams(route.search).get('document'),'D1');
  assert.match(container.textContent,/D1 exact stored text/);
 }finally{await dispose();}
});

test('Service time edits wait for apply; invalid ordering keeps the displayed query and URL search filters actual logs',async()=>{
 const servicePacket={services:[{id:'api',name:'데이터 API',state:'RESPONDING',basis:'Actual response'}],batches:[],logs:[{service_log_id:1,service_name:'API',station_name:'인천',issue_detail:'수온 원문 점검',issue_level:'INFO',check_time:'2026-07-09T12:00:00Z'},{service_log_id:2,service_name:'API',station_name:'제주',issue_detail:'염분 원문 점검',issue_level:'WARN',check_time:'2026-07-09T12:00:00Z'}],log_count:2,level_counts:{INFO:1,WARN:1},http_requests:{status:'NO_REQUESTS',request_count:0,error_count:0},checked_at:'2026-12-07T00:00:00Z'};
 const seen=[];globalThis.fetch=async(url)=>{seen.push(String(url));return new Response(JSON.stringify(servicePacket),{status:200,headers:{'Content-Type':'application/json'}});};
 try{
  await mount(Service,'/service-monitoring?q=수온');
  assert.match(container.textContent,/수온 원문 점검/);assert.doesNotMatch(container.textContent,/염분 원문 점검/);
  const before=seen.length;
  await change(container.querySelector('[aria-label="업무 기록 시작 (UTC)"]'),'2026-12-08T12:00');
  await change(container.querySelector('[aria-label="업무 기록 종료 (UTC)"]'),'2026-12-07T12:00');
  assert.equal(seen.length,before);
  await act(async()=>container.querySelector('.ops-controls').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));await flush();
  assert.equal(seen.length,before);assert.match(container.textContent,/시작·종료 시각을 순서대로/);
  await change(container.querySelector('[aria-label="업무 기록 시작 (UTC)"]'),'2026-12-07T10:00');
  await act(async()=>container.querySelector('.ops-controls').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));await flush();
  assert.equal(seen.length,before+1);assert.ok(seen.at(-1).includes('2026-12-07T10%3A00%3A00Z'));
 }finally{await dispose();}
});
