// Visibility controls HTTP polling only. It cannot stop a persisted server job.
import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {Window} from 'happy-dom';
import {compile,frontend} from './qc-sample-workspace-runtime.mjs';
const win=new Window({url:'http://localhost/forecasting'});
for(const key of ['window','document','HTMLElement','Element','Node','Event'])globalThis[key]=key==='window'?win:win[key];
globalThis.IS_REACT_ACT_ENVIRONMENT=true;
const React=await import('react'),{act,useEffect}=React,{createRoot}=await import('react-dom/client');
const {useDocumentVisible}=await import(compile(resolve(frontend,'data/documentVisibility.ts')));

test('A hidden tab opens no polling connection, hides abort pending reads, and each visible lifecycle owns one connection',async()=>{
 Object.defineProperty(document,'visibilityState',{value:'hidden',configurable:true});
 const owned=[];let mounted;
 function Consumer(){const visible=useDocumentVisible();useEffect(()=>{if(!visible)return;const controller=new AbortController();owned.push(controller);return()=>controller.abort();},[visible]);return React.createElement('span',null,String(visible));}
 const container=document.createElement('div');document.body.append(container);const root=createRoot(container);
 try{
  await act(async()=>root.render(React.createElement(React.StrictMode,null,React.createElement(Consumer))));
  assert.equal(owned.length,0);assert.equal(container.textContent,'false');
  const visibility=async state=>{Object.defineProperty(document,'visibilityState',{value:state,configurable:true});await act(async()=>document.dispatchEvent(new Event('visibilitychange')));};
  await visibility('visible');assert.equal(owned.length,1);assert.equal(owned[0].signal.aborted,false);
  await visibility('visible');assert.equal(owned.length,1);
  await visibility('hidden');assert.equal(owned[0].signal.aborted,true);assert.equal(container.textContent,'false');
  await visibility('visible');assert.equal(owned.length,2);assert.equal(owned[1].signal.aborted,false);
  await act(async()=>root.unmount());mounted=false;assert.equal(owned[1].signal.aborted,true);
  await visibility('visible');assert.equal(owned.length,2);
 }finally{if(mounted!==false)await act(async()=>root.unmount());container.remove();await win.happyDOM.cancelAsync();}
});
