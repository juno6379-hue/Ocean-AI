import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {Window} from 'happy-dom';
import {compile,frontend,json} from './qc-sample-workspace-runtime.mjs';

const win=new Window({url:'http://localhost/'});
for(const name of ['window','document','HTMLElement','Element','Node','MouseEvent','KeyboardEvent','Event','MutationObserver','FormData'])globalThis[name]=name==='window'?win:win[name];
Object.defineProperty(globalThis,'navigator',{value:win.navigator,configurable:true});
globalThis.IS_REACT_ACT_ENVIRONMENT=true;
const React=await import('react'),{act}=React,{createRoot}=await import('react-dom/client');
const {MemoryRouter,Routes,Route,useLocation}=await import('react-router-dom');
const Layout=(await import(compile(resolve(frontend,'components/Layout.tsx')))).default;
let root,container,route;
function Capture(){route=useLocation();return null;}
async function mount(entry){
 globalThis.fetch=async()=>json({detail:'Closed read-only UI fixture'},404);
 container=document.createElement('div');document.body.append(container);root=createRoot(container);
 await act(async()=>{
  root.render(React.createElement(MemoryRouter,{initialEntries:[entry]},React.createElement(Capture),
   React.createElement(Routes,null,React.createElement(Route,{element:React.createElement(Layout)},
    ...['/','/data-lake','/observations','/equipment','/reports','/service-monitoring','/mlops','/operations-support'].map(path=>React.createElement(Route,{key:path,path,element:React.createElement('h2',null,'Fixture '+path)}))))));
  await new Promise(resolve=>setTimeout(resolve,15));
 });
}
async function dispose(){await act(async()=>root?.unmount());container?.remove();root=null;await win.happyDOM.cancelAsync();}

test('Dashboard and Data Lake share the ocean frame and masthead; environment controls follow the page in closed details',async()=>{
 for(const path of ['/','/data-lake'])try{
  await mount(path);
  assert.ok(container.querySelector('.ocean-platform-shell.observations-shell'));
  assert.ok(container.querySelector('aside[aria-label="업무 메뉴"]'));
  assert.ok(container.querySelector('.platform-masthead input[aria-label="'+(path==='/'?'관측소 검색':'원천 코드 검색')+'"]'));
  const details=container.querySelector('#platform-access-details');
  assert.equal(details.open,false);
  assert.ok(details.querySelector('[aria-label="담당자 접근 토큰"]'));
  const content=container.querySelector('.platform-content');
  assert.equal(content.firstElementChild.tagName,'H2');
  assert.ok(content.lastElementChild===details);
  assert.equal(new URL(container.querySelector('aside nav a[aria-current="page"]').getAttribute('href'),'http://localhost').pathname,path);
 }finally{await dispose();}
});

test('Header searches stay in their supported document, equipment, service, model and source menus',async()=>{
 for(const path of ['/reports','/equipment','/service-monitoring','/mlops','/data-lake','/operations-support'])try{
  await mount(path+'?source=GR_OBS_ST&from=2026-07&to=2026-07&q=old');
  const input=container.querySelector('.platform-masthead input');
  assert.equal(input.value,'old');
  await act(async()=>{Object.getOwnPropertyDescriptor(win.HTMLInputElement.prototype,'value').set.call(input,'새 검색');input.dispatchEvent(new Event('input',{bubbles:true}));input.dispatchEvent(new Event('change',{bubbles:true}));});
  await act(async()=>container.querySelector('form[role="search"]').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));
  assert.equal(route.pathname,path);
  const params=new URLSearchParams(route.search);
  assert.equal(params.get('q'),'새 검색');assert.equal(params.get('source'),'GR_OBS_ST');assert.equal(params.get('from'),'2026-07');assert.equal(params.get('to'),'2026-07');
 }finally{await dispose();}
});

test('Header search preserves source, period, coast and cutoff while replacing stale station/item selection',async()=>{
 try{
  await mount('/?source=GR_OBS_ST&from=2026-07&to=2026-07&sea=남해&as_of_day=2026-07-09&as_of_time=15%3A41%3A20&station=OLD&item=OLD');
  const input=container.querySelector('[aria-label="관측소 검색"]');
  await act(async()=>{
   Object.getOwnPropertyDescriptor(win.HTMLInputElement.prototype,'value').set.call(input,'진도');
   input.dispatchEvent(new Event('input',{bubbles:true}));input.dispatchEvent(new Event('change',{bubbles:true}));
  });
  await act(async()=>container.querySelector('form[role="search"]').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));
  assert.equal(route.pathname,'/observations');
  const params=new URLSearchParams(route.search);
  for(const [key,value] of Object.entries({source:'GR_OBS_ST',from:'2026-07',to:'2026-07',sea:'남해',as_of_day:'2026-07-09',as_of_time:'15:41:20',q:'진도'}))assert.equal(params.get(key),value,key);
  assert.equal(params.has('station'),false);assert.equal(params.has('item'),false);
  assert.ok(container.querySelector('.ocean-platform-shell'));
 }finally{await dispose();}
});
