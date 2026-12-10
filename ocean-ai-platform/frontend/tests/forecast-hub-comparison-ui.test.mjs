import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {Window} from 'happy-dom';
import {compile,frontend} from './qc-sample-workspace-runtime.mjs';
import {evaluatedCampaign,hubFixture} from './forecast-hub-comparison-fixtures.mjs';

const win=new Window({url:'http://localhost/forecasting?view=comparison'});
for(const key of ['window','document','HTMLElement','SVGElement','Element','Node','MouseEvent','Event','MutationObserver','FormData'])globalThis[key]=key==='window'?win:win[key];
Object.defineProperty(globalThis,'navigator',{value:win.navigator,configurable:true});globalThis.IS_REACT_ACT_ENVIRONMENT=true;
const React=await import('react'),{act}=React,{createRoot}=await import('react-dom/client'),{MemoryRouter}=await import('react-router-dom');
const Comparison=(await import(compile(resolve(frontend,'components/forecasting/ModelComparisonView.tsx')))).default;
const Selection=(await import(compile(resolve(frontend,'components/forecasting/ModelSelectionView.tsx')))).default;
const Overview=(await import(compile(resolve(frontend,'components/forecasting/OverviewView.tsx')))).default;
const Conditions=(await import(compile(resolve(frontend,'components/forecasting/ForecastHubConditions.tsx')))).default;
const data=await import(compile(resolve(frontend,'data/forecastingHub.ts')));
const nav=await import(compile(resolve(frontend,'data/forecastingNavigation.ts')));
let root,container,patches,current,downloads;
async function mount(Page,{kind='SCALAR',locked=false,split='VALIDATION',configureHub}={}){
 const c=evaluatedCampaign({kind,locked});patches=[];downloads=[];
 globalThis.fetch=()=>{throw new Error('Presentational model views must use the shared API state');};
 URL.createObjectURL=blob=>{downloads.push(blob);return 'blob:fixture';};URL.revokeObjectURL=()=>{};win.HTMLAnchorElement.prototype.click=function(){};
 function Harness(){const [selection,set]=React.useState({...hubFixture(c).selection,split});current=hubFixture(c,patch=>set(old=>({...old,...patch})),patches);current.selection=selection;configureHub?.(current);current.metrics=data.metricRows(c,selection);current.selectedGroupId=c.selection_frozen?data.selectedGroup(c,selection.nodeIndex,selection.horizonHours):null;return React.createElement(Page,{hub:current});}
 container=document.createElement('div');document.body.append(container);root=createRoot(container);
 const query=new URLSearchParams({view:'comparison',origin_mode:'EXPANSION',case:c.case_id,campaign:c.campaign_id,node:'0',horizon:'1',split,models:c.models.map(m=>m.model_id).join(',')});
 await act(async()=>root.render(React.createElement(MemoryRouter,{initialEntries:['/forecasting?'+query]},React.createElement(Harness))));
}
async function dispose(){await act(async()=>root?.unmount());root=null;container?.remove();await win.happyDOM.cancelAsync();}
async function change(label,value){const element=container.querySelector(`[aria-label="${label}"]`);assert.ok(element);await act(async()=>{Object.getOwnPropertyDescriptor(Object.getPrototypeOf(element),'value').set.call(element,value);element.dispatchEvent(new Event('change',{bubbles:true}));});}
async function click(element){assert.ok(element&&!element.disabled);await act(async()=>element.dispatchEvent(new MouseEvent('click',{bubbles:true})));}

test('comparison uses the selected node and horizon, retains negative Skill and signed Bias',async()=>{
 try{await mount(Comparison,{split:'TEST'});const table=container.querySelector('.fh-comparison-table');assert.match(table.textContent,/-5/);assert.match(table.textContent,/-0\.25/);assert.match(table.textContent,/32/);assert.match(table.textContent,/Ridge/);await change('모델 비교 차트 지표','skill');const chart=container.querySelector('svg[aria-label="Skill / Persistence · 무차원"]');assert.ok(chart);assert.match(chart.textContent,/-5/);assert.equal(container.textContent.includes('전체 관측항목 평균'),false);assert.equal(container.textContent.includes('92.6'),false);
 }finally{await dispose();}
});

test('frozen Validation winner remains Ridge even when TEST favors the baseline',async()=>{
 try{await mount(Selection,{split:'TEST'});const chosen=container.querySelector('.fh-champion-card:not(.challenger)');assert.match(chosen.textContent,/Ridge/);assert.match(chosen.textContent,/Validation 선정 모델/);const baseline=container.querySelector('.fh-champion-card.challenger');assert.match(baseline.textContent,/Persistence/);assert.equal([...container.querySelectorAll('button')].some(button=>/재선정|선정 확정|운영 승인/.test(button.textContent)),false);await click(container.querySelector('[aria-label="CODE_0080 6시간 선정 보기"]')||container.querySelector('.fh-selection-matrix tbody tr:nth-child(2) button'));assert.ok(patches.some(p=>p.horizonHours===6));assert.match(container.querySelector('.fh-champion-card:not(.challenger)').textContent,/Ridge/);
 }finally{await dispose();}
});

test('locked TEST cannot appear as a scored comparison or a final winner',async()=>{
 try{await mount(Comparison,{locked:true});assert.match(container.textContent,/TEST 평가 전 · 잠김/);assert.equal(container.querySelector('[aria-label^="TEST RMSE"]'),null);await dispose();await mount(Selection,{locked:true});assert.match(container.textContent,/선정 대기/);assert.equal(container.querySelector('.fh-selection-matrix'),null);assert.match(container.textContent,/학습·Validation 평가 중/);
 }finally{await dispose();}
});

test('vector Bias stays null and signed component biases are displayed explicitly',async()=>{
 try{await mount(Comparison,{kind:'VECTOR',split:'TEST'});const text=container.querySelector('.fh-comparison-table').textContent;assert.match(text,/성분 편향/);assert.match(text,/0\.25 \/ -0\.75/);await change('모델 비교 차트 지표','bias');assert.match(container.textContent,/확인된 Bias가 없습니다/);assert.equal(container.querySelector('[aria-label="Bias · 원천 수치 · 단위 미승인"]'),null);
 }finally{await dispose();}
});

test('metric download retains exact dataset, source, node, horizon and split',async()=>{
 try{await mount(Comparison);await click([...container.querySelectorAll('button')].find(button=>button.textContent.includes('지표 CSV')));assert.equal(downloads.length,1);const csv=await downloads[0].text();assert.match(csv,/dataset_manifest_sha256/);assert.match(csv,/VALIDATION/);assert.match(csv,new RegExp(current.campaign.dataset.node_ids[0]));assert.match(csv,/Ridge/);assert.equal(csv.includes('synthetic-comparison-private-capability'),false);
 }finally{await dispose();}
});

test('primary conditions expose five choices while provenance is collapsed under details',async()=>{
 try{await mount(Conditions);const primary=[...container.querySelectorAll('select')].filter(select=>!select.closest('details'));assert.equal(primary.length,5);const details=container.querySelector('.fh-advanced-conditions');assert.equal(details.open,false);assert.equal(details.querySelectorAll('select').length,4);const testOption=container.querySelector('[aria-label="예측 연구 평가 구간"] option[value="TEST"]');assert.equal(testOption.disabled,false);
 }finally{await dispose();}
});

test('all six navigation targets preserve exact scope and drop token-shaped URL fields',()=>{
 const search=new URLSearchParams({origin_mode:'COMPLETED_FUSION',case:'reference:fusion-abc',campaign:'fusion-abc',node:'2',horizon:'6',split:'VALIDATION',models:'a,b',token:'must-not-propagate',workspace:'fusion'});
 for(const view of nav.forecastHubViews){const url=new URL(nav.forecastHubHref(view.id,search),'http://localhost');for(const key of ['origin_mode','case','campaign','node','horizon','split','models'])assert.equal(url.searchParams.get(key),search.get(key));assert.equal(url.searchParams.get('view'),view.id);assert.equal(url.searchParams.has('token'),false);assert.equal(url.searchParams.has('workspace'),false);}
 const source=new URL(nav.sourceExplorerHref(search),'http://localhost');assert.equal(source.pathname,'/data-lake');assert.equal(source.searchParams.get('view'),'source-explorer');assert.equal(source.searchParams.has('campaign'),false);
});


test('overview preserves three independent research denominators below the core analysis panels',async()=>{
 try{await mount(Overview,{configureHub:hub=>{hub.queue={status:'RUNNING',total_cases:4674,prepared_cases:305,stage_counts:{CLASSICAL:{validation_closed_cases:7,test_evaluated_cases:0},DEEP:{validation_closed_cases:0,test_evaluated_cases:0}}};hub.researchRuns=[{kind:'all-observations',label:'단변량 항목 비교',status:'RUNNING',completed:170,total:2127,scopeLabel:'원천 채널',href:'/forecasting?workspace=all-observations'},{kind:'long-term',label:'장기 조위 연구',status:'RUNNING',completed:3710,total:4803,scopeLabel:'모델 작업',href:'/forecasting?workspace=long-term'}];}});const core=container.querySelector('.fh-overview-grid'),research=container.querySelector('.fh-active-research');assert.ok(core.compareDocumentPosition(research)&Node.DOCUMENT_POSITION_FOLLOWING);const rows=[...research.querySelectorAll('.fh-research-run-list>a')];assert.equal(rows.length,3);assert.match(rows[0].textContent,/7 \/ 4,674/);assert.match(rows[1].textContent,/170 \/ 2,127/);assert.match(rows[2].textContent,/3,710 \/ 4,803/);assert.match(container.querySelector('.fh-stage-progress').textContent,/305 \/ 4,674/);assert.match(container.querySelector('.fh-overview-kpis').textContent,/연속 보유기간 아님/);assert.equal(container.textContent.includes('20년 실측 보유'),false);
 }finally{await dispose();}
});
