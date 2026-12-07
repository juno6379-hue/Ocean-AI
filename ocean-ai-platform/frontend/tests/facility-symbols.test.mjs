import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {Window} from 'happy-dom';
import {compile,frontend} from './qc-sample-workspace-runtime.mjs';
const win=new Window({url:'http://localhost/'});
for(const name of ['window','document','HTMLElement','Element','Node','SVGElement'])globalThis[name]=name==='window'?win:win[name];
Object.defineProperty(globalThis,'navigator',{value:win.navigator,configurable:true});
const {FACILITY_TYPES,facilityType,facilityColor}=await import(compile(resolve(frontend,'data/facilityPresentation.ts')));
const {FacilitySymbol}=await import(compile(resolve(frontend,'components/FacilityMapSymbol.tsx')));
const {facilityMapIcon}=await import(compile(resolve(frontend,'data/leafletFacilityIcon.ts')));
const React=await import('react'),{renderToStaticMarkup}=await import('react-dom/server');

test('Every facility category uses the same shape and color in the list symbol and Leaflet marker, independently of status',()=>{
 assert.equal(new Set(FACILITY_TYPES.map(row=>row.value)).size,5);
 for(const row of FACILITY_TYPES){
  const list=renderToStaticMarkup(React.createElement(FacilitySymbol,{type:row.value}));
  const marker=facilityMapIcon(row.value,true,{name:'정확한 관측소',status:'ABNORMAL'}).options.html;
  assert.ok(list.includes('d="'+row.path+'"'));assert.ok(marker.includes('d="'+row.path+'"'));
  assert.ok(list.includes(row.color));assert.ok(marker.includes(row.color));assert.ok(marker.includes('이상'));
 }
});

test('Exact aliases retain the canonical facility icon while unclassified codes stay unknown and names cannot inject HTML',()=>{
 for(const alias of ['HF-Radar','HF-radar','해수유동관측소','해수유동관측소 (HF-radar)']){
  assert.equal(facilityType(alias).value,'HF-Radar');assert.equal(facilityColor(alias),'#ffb000');
 }
 assert.equal(facilityType('부이처럼 보이는 미승인 코드').value,'__UNASSIGNED__');
 assert.equal(facilityColor(null),'#64748b');
 const html=facilityMapIcon(null,true,{name:'<script>alert(1)</script>'}).options.html;
 assert.ok(!html.includes('<script>'));assert.ok(html.includes('&lt;script&gt;'));
});
