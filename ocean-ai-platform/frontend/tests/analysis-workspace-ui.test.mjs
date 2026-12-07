import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {Window} from 'happy-dom';
import {compile,frontend,json} from './qc-sample-workspace-runtime.mjs';

const win=new Window({url:'http://localhost/ai-insights'});
for(const name of ['window','document','HTMLElement','SVGElement','Element','Node','MouseEvent','Event','MutationObserver','FormData'])globalThis[name]=name==='window'?win:win[name];
Object.defineProperty(globalThis,'navigator',{value:win.navigator,configurable:true});
globalThis.getComputedStyle=win.getComputedStyle.bind(win);globalThis.IS_REACT_ACT_ENVIRONMENT=true;
win.HTMLElement.prototype.getBoundingClientRect=()=>new win.DOMRect(0,0,450,220);
globalThis.ResizeObserver=class{constructor(callback){this.callback=callback;}observe(target){this.callback([{target,contentRect:target.getBoundingClientRect()}]);}unobserve(){}disconnect(){}};
globalThis.requestAnimationFrame=callback=>setTimeout(()=>callback(performance.now()),0);globalThis.cancelAnimationFrame=clearTimeout;
const React=await import('react'),{act}=React,{createRoot}=await import('react-dom/client');
const {MemoryRouter,useLocation}=await import('react-router-dom');
const Page=(await import(compile(resolve(frontend,'components/AnalysisWorkspace.tsx')))).default;
let root,container,route,requests;
function Capture(){route=useLocation();return null;}
async function flush(){await act(async()=>{await new Promise(resolve=>setTimeout(resolve,15));});}
async function mount(transform=(value)=>value,entry='/ai-insights?source=GD_OBS_ST_MONTHLY&from=2026-07&to=2026-07&station=DT_TEST&item=WATER_TEMP&as_of_day=2026-07-09&as_of_time=15%3A41%3A20&data_mode=LIVE'){
 requests=[];
 globalThis.fetch=async(input,init={})=>{
  assert.equal(init.method||'GET','GET');const url=new URL(String(input),'http://localhost');requests.push(url);
  const scope={snapshot:'isolated-ui',source:url.searchParams.get('source'),from_month:url.searchParams.get('from_month'),to_month:url.searchParams.get('to_month')};
  if(url.pathname==='/api/lake/monitoring'){
   const codes=url.searchParams.get('item')?[url.searchParams.get('item')]:['WATER_TEMP','SALINITY'];
   return json(transform({...scope,events:[],monthly:[{month:'2026-07',held_rows:20}],channels:codes.map(item_code=>({station_code:'DT_TEST',station_name:'격리 시험소',item_code,held_rows:20})),observations:{held_rows:20},observation_metrics_available:true,limitations:'Isolated read-only fixture'},url));
  }
  if(url.pathname==='/api/lake/summary')return json({...scope,stations:[{station_code:'DT_TEST',station_name:'격리 시험소'}]});
  if(url.pathname==='/api/stations')return json([]);
  return json({detail:'Closed fixture: no other data'},404);
 };
 container=document.createElement('div');document.body.append(container);root=createRoot(container);
 await act(async()=>root.render(React.createElement(MemoryRouter,{initialEntries:[entry]},React.createElement(Capture),React.createElement(Page,{insights:true}))));
 await flush();await flush();
}
async function dispose(){await act(async()=>root?.unmount());container?.remove();root=null;await win.happyDOM.cancelAsync();}
async function change(input,value){await act(async()=>{Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input),'value').set.call(input,value);input.dispatchEvent(new Event('input',{bubbles:true}));input.dispatchEvent(new Event('change',{bubbles:true}));});await flush();}

test('Live AI item choices retain alternate channels and period edits apply atomically without dropping the native cutoff',async()=>{
 try{
  await mount();assert.ok(container.querySelector('.ai-live-workspace .ai-live-primary-grid'));
  assert.deepEqual([...container.querySelector('[aria-label="항목"]').options].map(option=>option.value),['','WATER_TEMP','SALINITY']);
  assert.ok(requests.some(url=>url.pathname==='/api/lake/monitoring'&&!url.searchParams.has('item')));
  const from=container.querySelector('[aria-label="시작월"]');await change(from,'2026-06');
  assert.equal(new URLSearchParams(route.search).get('from'),'2026-07');
  assert.equal(requests.filter(url=>url.pathname==='/api/lake/monitoring').at(-1).searchParams.get('from_month'),'2026-07');
  await act(async()=>container.querySelector('form[aria-label="분석 조회 조건"]').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));await flush();
  const query=new URLSearchParams(route.search);assert.equal(query.get('from'),'2026-06');assert.equal(query.get('to'),'2026-07');assert.equal(query.get('as_of_time'),'15:41:20');
  const qc=new URL(container.querySelector('.ai-live-assistant').getAttribute('href'),'http://localhost');
  for(const key of ['source','from','to','station','item','as_of_day','as_of_time'])assert.equal(qc.searchParams.get(key),query.get(key),key);
  assert.match(container.textContent,/월 단위 집계/);
 }finally{await dispose();}
});

test('A mismatched channel catalog cannot supply options for a different source',async()=>{
 try{
  await mount((value,url)=>url.searchParams.has('item')?value:{...value,source:'FOREIGN_SOURCE'});
  assert.match(container.textContent,/전체 관측항목 목록을 불러오지 못했습니다/);
  assert.deepEqual([...container.querySelector('[aria-label="항목"]').options].map(option=>option.value),['','WATER_TEMP']);
 }finally{await dispose();}
});

test('A monitoring response with a different period is rejected before its values become dashboard data',async()=>{
 try{
  await mount(value=>({...value,from_month:'2026-01'}));
  assert.match(container.textContent,/원천·기간 또는 검증본이 조회 조건과 다릅니다/);
  assert.equal(container.querySelector('.ai-live-kpis article p').textContent,'—');
 }finally{await dispose();}
});

test('Registered QC requires an explicit file source before any lake request and keeps its exact offset window for returning',async()=>{
 const scope=new URLSearchParams({origin_source:'REGISTERED',data_mode:'LIVE',station:'DT_TEST',item:'WATER_TEMP',date_from:'2026-12-07T00:00:00+05:30',date_to:'2026-12-07T15:41:20+05:30'});
 try{
  await mount(value=>value,'/ai-insights?'+scope);
  assert.equal(requests.filter(url=>url.pathname.startsWith('/api/lake/')).length,0,'No default file source may stand in for a registered ledger');
  assert.match(container.textContent,/분석할 파일 원천을 선택하세요/);assert.match(container.textContent,/동일 자료 연결은 확인되지 않았습니다/);
  assert.equal(container.querySelector('[aria-label="시작월"]').value,'2026-12');assert.equal(container.querySelector('[aria-label="종료월"]').value,'2026-12');
  assert.equal(container.querySelector('.ai-live-kpis'),null);assert.equal(container.querySelector('button[type="submit"]').disabled,true);
  const back=new URL(container.querySelector('.ai-live-source-needed a').getAttribute('href'),'http://localhost');
  assert.equal(back.searchParams.get('source'),'REGISTERED');assert.equal(back.searchParams.get('preset'),'custom');
  for(const key of ['date_from','date_to','station','item'])assert.equal(back.searchParams.get(key),scope.get(key),key);
  await change(container.querySelector('[aria-label="등록 QC에서 전환할 파일 원천"]'),'GR_OBS_ST');
  const fileRequests=requests.filter(url=>url.pathname.startsWith('/api/lake/'));
  assert.ok(fileRequests.some(url=>url.pathname==='/api/lake/monitoring'));
  for(const url of fileRequests){assert.equal(url.searchParams.get('source'),'GR_OBS_ST');assert.equal(url.searchParams.get('from_month'),'2026-12');assert.equal(url.searchParams.get('to_month'),'2026-12');}
  assert.match(container.textContent,/등록 QC와 별도의 월별 파일 분석입니다/);assert.match(container.textContent,/월별 분석 범위: GR_OBS_ST · 2026-12 ~ 2026-12/);
  const returnAfterChoice=new URL(container.querySelector('.ai-live-source-needed a').getAttribute('href'),'http://localhost');
  assert.equal(returnAfterChoice.searchParams.get('source'),'REGISTERED');assert.equal(returnAfterChoice.searchParams.get('date_to'),scope.get('date_to'));
 }finally{await dispose();}
});
