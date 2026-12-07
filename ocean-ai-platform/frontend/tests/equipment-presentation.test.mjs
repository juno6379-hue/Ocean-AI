import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {compile,frontend} from './qc-sample-workspace-runtime.mjs';
const {facilityForStationCodes}=await import(compile(resolve(frontend,'data/equipmentPresentation.ts')));
test('Equipment facility reference aliases resolve to the same canonical legend category',()=>{
 const references=[{station_id:'A',network_type:'해수유동관측소'},{station_id:'B',network_type:'HF-Radar'},{station_id:'C',network_type:'해수유동관측소 (HF-Radar)'}];
 assert.equal(facilityForStationCodes(['A'],references),'HF-Radar');
 assert.equal(facilityForStationCodes(['A','B','C'],references),'HF-Radar');
});
test('Missing, ambiguous or conflicting linked facilities cannot become a confirmed category',()=>{
 const references=[{station_id:'A',network_type:'해양관측부이'},{station_id:'B',network_type:'조위관측소'},{station_id:'DUP',network_type:'조위관측소'},{station_id:'DUP',network_type:'조위관측소'}];
 for(const codes of [[],['MISSING'],['A','MISSING'],['DUP'],['A','B']])assert.equal(facilityForStationCodes(codes,references),'__UNASSIGNED__');
});
