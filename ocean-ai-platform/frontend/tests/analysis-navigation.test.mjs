import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {compile,frontend} from './qc-sample-workspace-runtime.mjs';
const {relatedAnalysisHref}=await import(compile(resolve(frontend,'data/analysisNavigation.ts')));

test('Related QC and AI links keep exact source, period, station, item and historical cutoff',()=>{
 const input=new URLSearchParams({source:'GR_OBS_ST',from:'2026-06',to:'2026-07',station:'DT_0028',item:'WATER_TEMP',sea:'서해',network:'조위관측소',as_of_day:'2026-07-09',as_of_time:'15:41:20',candidate:'stale-candidate',queue_offset:'30'});
 for(const target of ['/qc','/ai-insights']){
  const url=new URL(relatedAnalysisHref(target,input),'http://localhost');
  assert.equal(url.pathname,target);assert.equal(url.searchParams.get('data_mode'),'LIVE');
  for(const key of ['source','from','to','station','item','sea','network','as_of_day','as_of_time'])assert.equal(url.searchParams.get(key),input.get(key),key);
  assert.equal(url.searchParams.has('candidate'),false);assert.equal(url.searchParams.has('queue_offset'),false);
 }
 assert.equal(input.get('candidate'),'stale-candidate','Navigation must not mutate the current page');
});

test('Related links normalize registered QC aliases without inventing an archive source or losing its request window',()=>{
 const input=new URLSearchParams({source:'REGISTERED',station_id:'DT_0001',variable_code:'SALINITY',date_from:'2026-12-07T00:00:00+09:00',date_to:'2026-12-07T15:41:20+09:00'});
 const url=new URL(relatedAnalysisHref('/ai-insights',input),'http://localhost');
 assert.equal(url.searchParams.has('source'),false);assert.equal(url.searchParams.get('data_mode'),'LIVE');
 assert.equal(url.searchParams.get('origin_source'),'REGISTERED');
 assert.equal(url.searchParams.get('station'),'DT_0001');assert.equal(url.searchParams.get('item'),'SALINITY');
 assert.equal(url.searchParams.get('date_from'),input.get('date_from'));assert.equal(url.searchParams.get('date_to'),input.get('date_to'));
 assert.equal(url.searchParams.has('as_of_day'),false);
 const back=new URL(relatedAnalysisHref('/qc',url.searchParams),'http://localhost');
 assert.equal(back.searchParams.get('source'),'REGISTERED');assert.equal(back.searchParams.get('preset'),'custom');
 for(const key of ['date_from','date_to'])assert.equal(back.searchParams.get(key),input.get(key),key);
 const direct=new URL(relatedAnalysisHref('/qc',input),'http://localhost');assert.equal(direct.searchParams.get('source'),'REGISTERED');
});

test('Sample links remain a separate namespace and discard dirty native period or station context',()=>{
 for(const input of [new URLSearchParams(),new URLSearchParams('source=SAMPLE&data_mode=LIVE&station=DT_0028&from=2026-07')]){
  assert.equal(relatedAnalysisHref('/qc',input),'/qc?source=SAMPLE');
  assert.equal(relatedAnalysisHref('/ai-insights',input),'/ai-insights?source=SAMPLE');
 }
});
