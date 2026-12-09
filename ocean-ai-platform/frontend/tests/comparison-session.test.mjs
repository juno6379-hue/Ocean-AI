// Resource ownership tests use synthetic capability fixtures, never model scores.
import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {compile,frontend,json} from './qc-sample-workspace-runtime.mjs';
import {markers} from './prediction-lab-fixtures.mjs';
const {comparisonSessionOwner}=await import(compile(resolve(frontend,'data/comparisonSession.ts')));
const session={lab_id:'plab-'+'a'.repeat(32),lab_token:'prediction-lab-synthetic-private-capability',session_revision:1,markers};
const tick=()=>new Promise(resolve=>setTimeout(resolve,0));

test('one capability is reused and released only with its own token and revision',async()=>{
 const requests=[];
 globalThis.fetch=async(url,init)=>{requests.push({url,init});return json(String(url).endsWith('/sessions')?session:{status:'CLOSED'});};
 const owner=comparisonSessionOwner();
 const [a,b]=await Promise.all([owner.acquire(),owner.acquire()]);assert.equal(a,b);
 assert.equal(requests.length,1);await owner.dispose();await owner.dispose();
 assert.equal(requests.length,2);const close=requests[1];
 assert.ok(close.url.endsWith('/'+session.lab_id+'/close'));
 assert.equal(close.init.method,'POST');assert.equal(close.init.credentials,'omit');
 assert.equal(close.init.keepalive,true);assert.equal(new Headers(close.init.headers).get('X-Prediction-Lab-Token'),session.lab_token);
 assert.equal(new Headers(close.init.headers).has('Authorization'),false);
 assert.deepEqual(JSON.parse(close.init.body),{expected_session_revision:1});
 await assert.rejects(owner.acquire(),{name:'AbortError'});
});

test('late creation response after unmount is authenticated and closed, not leaked',async()=>{
 let resolveCreate;const requests=[];
 globalThis.fetch=async(url,init)=>{requests.push({url,init});if(String(url).endsWith('/sessions'))return new Promise(resolve=>{resolveCreate=resolve;});return json({status:'CLOSED'});};
 const owner=comparisonSessionOwner();const creating=owner.acquire();const failure=assert.rejects(creating,{name:'AbortError'});
 await owner.dispose();resolveCreate(json(session));await failure;await tick();
 assert.equal(requests.length,2);assert.ok(requests[1].url.endsWith('/close'));
 assert.equal(requests[0].init.signal,undefined);
});

test('scope abort retains owned creation for reuse and eventual cleanup',async()=>{
 let resolveCreate;const requests=[];
 globalThis.fetch=async(url,init)=>{requests.push({url,init});if(String(url).endsWith('/sessions'))return new Promise(resolve=>{resolveCreate=resolve;});return json({status:'CLOSED'});};
 const owner=comparisonSessionOwner(),controller=new AbortController();
 const creating=owner.acquire(controller.signal),failure=assert.rejects(creating,{name:'AbortError'});
 controller.abort();resolveCreate(json(session));await failure;
 assert.equal((await owner.acquire()).lab_id,session.lab_id);assert.equal(requests.length,1);
 await owner.dispose();assert.equal(requests.length,2);
});

test('pre-aborted and disposed owners create no resources',async()=>{
 globalThis.fetch=async()=>{throw new Error('Unexpected request');};
 const owner=comparisonSessionOwner(),controller=new AbortController();controller.abort();
 await assert.rejects(owner.acquire(controller.signal),{name:'AbortError'});
 await owner.dispose();await assert.rejects(owner.acquire(),{name:'AbortError'});
});
