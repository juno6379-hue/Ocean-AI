/** User-facing projections only. Existing validators remain the source of trust. */
import {observationItemLabel,stable} from './allObservationModels';
import {readExpansionContext} from './fusionExpansion';
import {nativeLiteral,sha256,validNative} from './predictionLab';
import {fusionId,readFusionList,readFusionCampaign,readFusionComparison,projection,wrappedAngle} from './fusionModels';

export type HubSplit='VALIDATION'|'TEST';
export type HubComponent='FIRST'|'SECOND'|'MAGNITUDE'|'ANGLE';
export type HubOriginMode='EXPANSION'|'COMPLETED_FUSION';
export type HubSelection={originMode:HubOriginMode;item:string;station:string;source:string;grainKey:string;expansionId:string;caseId:string;campaignId:string;stage:'CLASSICAL'|'DEEP';nodeIndex:number;horizonHours:number;split:HubSplit;modelIds:string[];component:HubComponent};
export type HubOption={value:string;label:string;count?:number};
export type HubDataset={originMode:HubOriginMode;caseId:string;campaignId?:string;label:string;targetItem:string;targetLabel:string;targetType:string;source:string;grain:any;nodes:any[];nodeIds:string[];window:any;splitCounts:Record<string,number>;coverage:any;status:string;protocolId:string;layout:string;datasetId:string|null;manifestSha256:string|null;featureIds:string[];raw:any};
export type HubMetricRow={modelId:string;family:string;groupId:string;scope:string;featureSet:string;seed:number|null;status:string;mae:number|null;rmse:number|null;bias:number|null;r2:number|null;skill:number|null;samples:number|null;componentBias:number[]|null;raw:any};
export type SourceReadiness={state:'READY'|'PREPARING'|'WAITING'|'BLOCKED'|'NOT_APPLICABLE';label:string;reason:string;caseId:string|null};
export const HUB_VIEWS=['overview','characteristics','comparison','training-period','selection','simulation'] as const;
const finite=(v:unknown):v is number=>typeof v==='number'&&Number.isFinite(v);
const number=(v:unknown)=>finite(v)?v:null;
const text=(v:unknown)=>typeof v==='string'&&!v.includes('\ufffd')&&!/^(none|null|undefined)$/i.test(v.trim())?v.trim():'';
export const sourceLabel=(v:string)=>({GR_OBS_ST:'조위관측소 원천',GD_OBS_BU:'해양관측부이 원천',GD_OBS_VBU:'수층 관측부이 원천',GD_OBS_ST_MONTHLY:'월별 정형 관측 원천',HISTORICAL_RECONCILED:'과거 정산 원천'}[v]||v);
export const targetTypeLabel=(v:string)=>({SCALAR:'수치 관측값',CIRCULAR:'방향 관측값',CIRCULAR_DEGREES:'방향 관측값',VECTOR:'조건부 수치 벡터',VECTOR_UV:'조건부 수치 벡터',AUXILIARY:'장비·위치 보조정보',UNKNOWN:'의미 확인 필요'}[v]||'자료형 확인 필요');
export const itemLabel=(code:string,label?:string)=>observationItemLabel(code,text(label)||undefined);
export const modelFamilyLabel=(v:string)=>({Persistence:'관측값 유지 기준선',SeasonalNaive:'계절 반복 기준선',HistGradientBoosting:'히스토그램 부스팅',TemporalCNN_NoGraph:'시계열 CNN · 공간 연결 제외',TemporalGRU:'시계열 GRU · 공간 연결 제외'}[v]||v);
export const unitLabel=(kind:string)=>kind==='CIRCULAR'?'도 · 원문 각도 조건':kind==='VECTOR'?'원천 유속 단위의 수치 성분':'원천 수치 · 단위 미승인';
export function grainLabel(v:any){const parts=Object.entries(v||{}).filter(([,x])=>x!==null&&x!==undefined&&x!=='');return parts.length?parts.map(([k,x])=>`${({depth_step:'수층 코드',depth_from:'시작 수심 코드',depth_to:'끝 수심 코드'} as Record<string,string>)[k]||k} ${String(x)}`).join(' · '):'보고된 수심·센서 구분 없음';}

export function readHubSelection(params:URLSearchParams):HubSelection{
 const integer=(key:string,fallback:number)=>{const n=Number(params.get(key));return params.has(key)&&Number.isInteger(n)&&n>=0?n:fallback;};
 const hours=Number(params.get('horizon'));
 return {originMode:params.get('origin_mode')==='COMPLETED_FUSION'?'COMPLETED_FUSION':'EXPANSION',item:params.get('item')||'',station:params.get('station')||'',source:params.get('source')||'',grainKey:params.get('grain')||'',expansionId:params.get('expansion')||'',caseId:params.get('case')||'',campaignId:params.get('campaign')||'',stage:params.get('stage')==='DEEP'?'DEEP':'CLASSICAL',nodeIndex:integer('node',0),horizonHours:finite(hours)&&hours>0?hours:1,split:params.get('split')==='TEST'?'TEST':'VALIDATION',modelIds:(params.get('models')||'').split(',').filter(Boolean).slice(0,30),component:(['FIRST','SECOND','MAGNITUDE','ANGLE'].includes(params.get('component')||'')?params.get('component'):'FIRST') as HubComponent};
}

export function writeHubSelection(params:URLSearchParams,patch:Partial<HubSelection>){
 const next=new URLSearchParams(params);const names:Record<string,string>={originMode:'origin_mode',item:'item',station:'station',source:'source',grainKey:'grain',expansionId:'expansion',caseId:'case',campaignId:'campaign',stage:'stage',nodeIndex:'node',horizonHours:'horizon',split:'split',modelIds:'models',component:'component'};
 for(const [key,value]of Object.entries(patch)){const name=names[key];if(!name)continue;const v=Array.isArray(value)?value.join(','):String(value??'');if(v)next.set(name,v);else next.delete(name);}
 return next;
}

/** Keep exact identities and displayed facts, discard duplicate evidence payloads. */
export function hubContext(raw:any){
 const v=readExpansionContext(raw);
 const channelKeys=['choice_id','source','station','station_name','item','label','grain','held_rows','numeric_rows','first','last','representation','v2_type','eligibility_status','v2_reason_codes','reason_codes','required_action','case_ids'];
 return {...Object.fromEntries(['schema_version','catalog_version','inventory_sha256','catalog_sha256','snapshot','inventory_scope','summary','markers','registry_station_count','preparation_snapshot_at'].map(k=>[k,v[k]])),
  items:v.items.map((i:any)=>({item_code:i.item_code,label:itemLabel(i.item_code,i.label),representation:i.representation,v2_type:i.v2_type,reason_codes:i.reason_codes,required_action:i.required_action||[]})),
  channels:v.channels.map((c:any)=>Object.fromEntries(channelKeys.filter(k=>c[k]!==undefined).map(k=>[k,c[k]]))),
  cases:v.cases.map((c:any)=>({...Object.fromEntries(['case_id','spec_sha256','target_item','target_type','derived_target','native_dependencies','source','grain','nodes','node_ids','node_count','status','reason_codes','required_action','dataset_id','manifest_sha256','split_counts','window','protocol_id','layout','case_kind','feature_ids','variant_dispositions'].map(k=>[k,c[k]]))})),
  legacy_entities:v.legacy_entities||[],station_reconciliation:v.station_reconciliation||[],legacy_recovered:v.legacy_recovered||[]};
}

export function filterHubCases(context:any,selection:Pick<HubSelection,'item'|'station'|'source'|'grainKey'>){
 if(!context)return [];
 return context.cases.filter((c:any)=>(!selection.item||c.target_item===selection.item||c.derived_target===true&&c.native_dependencies?.includes(selection.item))&&(!selection.source||c.source===selection.source)&&(!selection.station||c.nodes.some((n:any)=>n.station===selection.station))&&(!selection.grainKey||stable(c.grain)===selection.grainKey));
}

export function datasetProjection(c:any,context:any,campaign?:any):HubDataset{
 const dataset=campaign?.case_id===c.case_id?campaign.dataset:null;const target=context?.items.find((i:any)=>i.item_code===c.target_item);const label=c.derived_target?c.target_type==='VECTOR'?'유속·유향 조건부 벡터':c.target_item:itemLabel(c.target_item,target?.label);
 return {originMode:'EXPANSION',caseId:c.case_id,label:`${label} · ${c.node_ids.length===1?c.node_ids[0]:c.node_ids.length+'개 코드 통합'} · ${c.window?.start?.slice(0,7)||'기간 확인'}~${c.window?.end?.slice(0,7)||'기간 확인'}`,targetItem:c.target_item,targetLabel:label,targetType:c.target_type,source:c.source,grain:c.grain,nodes:dataset?.nodes||c.nodes,nodeIds:dataset?.node_ids||c.node_ids,window:dataset?.window||c.window,splitCounts:dataset?.split_counts||c.split_counts||{},coverage:dataset?.split_coverage||{},status:c.status,protocolId:c.protocol_id,layout:dataset?.layout||c.layout,datasetId:dataset?.dataset_id||c.dataset_id||null,manifestSha256:dataset?.manifest_sha256||c.manifest_sha256||null,featureIds:dataset?.features?.map((f:any)=>f.key)||c.feature_ids||[],raw:c};
}

export function referenceDataset(row:any):HubDataset{
 const d=row.dataset;
 if(!fusionId(row.campaign_id)||!fusionId(d?.dataset_id)||!sha256(d?.manifest_sha256)||!Array.isArray(d?.nodes)||!d.nodes.length||!Array.isArray(d.node_ids)||d.nodes.length!==d.node_ids.length||new Set(d.node_ids).size!==d.node_ids.length||d.nodes.some((n:any,i:number)=>n.station!==d.node_ids[i]||typeof n.source!=='string'||!n.grain)||!Array.isArray(d.features)||d.features.some((f:any)=>typeof f.key!=='string')||!Array.isArray(d.target_components)||!['SCALAR','CIRCULAR','VECTOR'].includes(d.target_type)||d.target_components.length!==(d.target_type==='SCALAR'?1:2)||!['start','train_end','validation_end','end'].every(k=>validNative(d.window?.[k])))throw new Error('완료된 기준실험의 관측소·원천·자료형·기간 근거가 다릅니다.');
 const component=String(d.target_components[0]||'');
 if(d.target_type==='VECTOR'&&stable(d.target_components)!=='["CURRENT_NUMERIC_X","CURRENT_NUMERIC_Y"]')throw new Error('벡터 성분의 원래 관측항목 연결을 확인하지 못했습니다.');
 if(d.target_type==='CIRCULAR'&&(!component.endsWith('_sin')||d.target_components[1]!==component.replace(/_sin$/,'_cos')))throw new Error('방향 성분과 원래 관측항목 연결이 다릅니다.');
 const target=d.target_type==='VECTOR'?'CURRENT_SPEED':component.replace(/_(sin|cos)$/,'');const targetLabel=d.target_type==='VECTOR'?'유속·유향 조건부 벡터':itemLabel(target);
 return {originMode:'COMPLETED_FUSION',caseId:'reference:'+row.campaign_id,campaignId:row.campaign_id,label:`완료된 기준실험 · ${targetLabel} · ${d.node_ids.length}개 코드 · ${d.window.start.slice(0,7)}~${d.window.end.slice(0,7)}`,targetItem:target,targetLabel,targetType:d.target_type,source:d.nodes[0].source,grain:d.nodes[0].grain,nodes:d.nodes,nodeIds:d.node_ids,window:d.window,splitCounts:d.split_counts||{},coverage:d.split_coverage||{},status:row.status,protocolId:'FROZEN_COMPLETED_REFERENCE',layout:'SYNCHRONOUS_NODE_CUBE',datasetId:d.dataset_id,manifestSha256:d.manifest_sha256,featureIds:d.features.map((f:any)=>f.key),raw:row};
}
export function readHubReferences(value:any){return readFusionList(value).filter((r:any)=>r.test_evaluated===true&&r.selection_frozen===true&&sha256(r.report_sha256)).map(referenceDataset);}
export function readHubReferenceCampaign(value:any,id:string,expected:HubDataset){
 const result=readFusionCampaign(value,id),d=result.dataset;
 if(expected.campaignId!==id||d.dataset_id!==expected.datasetId||d.manifest_sha256!==expected.manifestSha256||stable(d.nodes)!==stable(expected.nodes)||stable(d.window)!==stable(expected.window)||d.target_type!==expected.targetType||['target_components','node_ids','features','horizons_minutes','split_counts'].some(k=>stable(d[k])!==stable(expected.raw.dataset[k])))throw new Error('완료된 기준실험의 원천·모집단 판본이 목록과 다릅니다.');
 return guardHubModelFamilies(result);
}
export function guardHubModelFamilies(campaign:any){
 const dataTypes=new Set(['SCALAR','CIRCULAR','VECTOR','CIRCULAR_DEGREES','VECTOR_UV','AUXILIARY','UNKNOWN']);
 if([...campaign.models,...campaign.groups].some(m=>typeof m.family!=='string'||!m.family.trim()||dataTypes.has(m.family.trim().toUpperCase())))throw new Error('관측 자료형을 모델 계열로 표시할 수 없습니다.');
 return campaign;
}
export function readHubReferenceComparison(value:any,campaign:any,split:HubSplit,node:number,hours:number,keys:string[]){
 const result=readFusionComparison(value,campaign,split,node,hours,keys);
 if(split==='TEST'&&result.comparison_sha256!==campaign.comparison_sha256)throw new Error('완료된 기준실험의 고정 TEST 비교 판본이 다릅니다.');
 if(!Number.isInteger(result.offset)||result.offset<0||result.offset+result.returned_rows>result.total_rows)throw new Error('표시 페이지와 전체 평가 모집단 범위가 다릅니다.');
 return result;
}

export function modelMetricAt(model:any,campaign:any,nodeIndex:number,hours:number,split:HubSplit){
 const section=model?.[split==='TEST'?'test':'validation'];const node=campaign?.dataset?.node_ids?.[nodeIndex];
 const n=section?.per_node?.find((r:any)=>r.node_id===node);return n?.per_horizon?.find((h:any)=>h.horizon_minutes===hours*60)||null;
}

export function metricRows(campaign:any,selection:HubSelection):HubMetricRow[]{
 if(!campaign||selection.split==='TEST'&&(!campaign.test_evaluated||!campaign.selection_frozen))return [];
 return campaign.models.map((m:any)=>{const r=modelMetricAt(m,campaign,selection.nodeIndex,selection.horizonHours,selection.split);return {modelId:m.model_id,family:m.family,groupId:m.group_id,scope:m.scope,featureSet:m.feature_set,seed:finite(m.seed)?m.seed:null,status:m.status,mae:number(r?.mae),rmse:number(r?.rmse),bias:number(r?.bias),r2:number(r?.r2),skill:number(r?.skill_vs_persistence),samples:number(r?.samples??r?.count),componentBias:Array.isArray(r?.component_bias)&&r.component_bias.every(finite)?r.component_bias:null,raw:m};});
}

export function sourceReadiness(channel:any,context:any):SourceReadiness{
 const status=channel.eligibility_status||'';
 if(status==='NOT_APPLICABLE')return {state:'NOT_APPLICABLE',label:'별도 목적',reason:'장비·위치 등 별도 분석 계약이 필요한 원천입니다.',caseId:null};
 const cases=context.cases.filter((c:any)=>!c.derived_target&&c.target_item===channel.item&&c.nodes.length===1&&c.nodes[0].source===channel.source&&c.nodes[0].station===channel.station&&stable(c.nodes[0].grain)===stable(channel.grain));
 const ready=cases.find((c:any)=>c.status==='READY_TRAIN_VALIDATION'&&c.dataset_id&&sha256(c.manifest_sha256));
 if(ready)return {state:'READY',label:'입력 준비 확인',reason:'이 원천 채널의 실제 TRAIN·Validation 입력 검사가 완료됐습니다.',caseId:ready.case_id};
 if(cases.some((c:any)=>c.status==='PREPARING_ACTUAL_TRAIN_VALIDATION'))return {state:'PREPARING',label:'준비 중',reason:'원천 시각·수치·고정 분할을 확인하고 있습니다.',caseId:cases[0]?.case_id||null};
 if(status==='BLOCKED'||cases.length>0&&cases.every((c:any)=>c.status.startsWith('BLOCKED')))return {state:'BLOCKED',label:'보완 필요',reason:'자료형·의미·기간 또는 실제 입력 조건을 보완해야 합니다.',caseId:cases[0]?.case_id||null};
 return {state:'WAITING',label:'준비 대기',reason:'자료 보유·수치 후보이며 실제 입력 준비 완료와 구분합니다.',caseId:cases[0]?.case_id||null};
}

export function observationCoverage(channels:any[]){
 const first=channels.map(c=>c.first).filter(validNative).map(nativeLiteral).sort()[0]||null;const last=channels.map(c=>c.last).filter(validNative).map(nativeLiteral).sort().at(-1)||null;
 const span=first&&last?(Date.parse(last.replace(' ','T')+'Z')-Date.parse(first.replace(' ','T')+'Z'))/(365.2425*86400000):null;
 return {start:first,end:last,years:span,spanYears:span,continuityVerified:false,clockBasis:'NATIVE_SOURCE_CLOCK_UNVERIFIED',spanLabel:'최초·최종 보유시각의 범위 · 연속 보유기간 아님'};
}
export function datasetCoverage(dataset:HubDataset|null,channels:any[]){
 const items=dataset?dataset.raw?.native_dependencies?.length?dataset.raw.native_dependencies:dataset.targetType==='VECTOR'?['CURRENT_SPEED','CURRENT_DIRECT']:[dataset.targetItem]:[];
 const matched=dataset?channels.filter(c=>items.includes(c.item)&&dataset.nodes.some(n=>n.source===c.source&&n.station===c.station&&stable(n.grain)===stable(c.grain))):[];
 const allNodesMatched=Boolean(dataset)&&dataset!.nodes.every(n=>items.every((item:string)=>matched.some(c=>c.item===item&&c.source===n.source&&c.station===n.station&&stable(c.grain)===stable(n.grain))));
 return {...observationCoverage(allNodesMatched?matched:[]),matchedChannels:matched.length,allNodesMatched,scope:'EXACT_SELECTED_TARGET_SOURCE_STATION_GRAIN',spanLabel:'선택 원천의 최초·최종 보유시각 범위 · 연속성·공통 가용기간 미확정'};
}

export function stationOptions(channels:any[],names:Map<string,string>=new Map()):HubOption[]{return [...new Set<string>(channels.map(c=>c.station))].sort().map(value=>({value,label:text(names.get(value))||value,count:channels.filter(c=>c.station===value).length}));}
export function permittedTest(campaign:any){return campaign?.selection_frozen===true&&campaign?.test_evaluated===true&&sha256(campaign.report_sha256);}
export function selectedGroup(campaign:any,node:number,hours:number){return campaign?.selected_by_node_horizon?.[campaign.dataset.node_ids[node]]?.[String(hours*60)]??campaign?.selected_by_horizon?.[String(hours*60)]??null;}

export function hubComparisonCSV(packet:any,campaign:any,originMode:HubOriginMode){
 const n=campaign.dataset.nodes[packet.node_index],keys=packet.metrics.map((m:any)=>m.model_id),quote=(v:any)=>'"'+String(v??'').replaceAll('"','""')+'"';
 const expansion=originMode==='EXPANSION',angular=packet.target_type==='CIRCULAR',parts=packet.target_components;
 const nodePair=expansion&&sha256(packet.pair_population_sha256)?packet.pair_population_sha256:null,globalPair=expansion&&sha256(packet.global_pair_population_sha256)?packet.global_pair_population_sha256:null;
 const context={origin_namespace:originMode,scope_version:campaign.scope_version||null,expansion_id:expansion?packet.expansion_id:null,case_id:expansion?packet.case_id:null,campaign_id:packet.campaign_id,stage:expansion?packet.stage:null,dataset_id:packet.dataset_id,dataset_manifest_sha256:packet.dataset_manifest_sha256,report_sha256:packet.report_sha256,comparison_sha256:packet.comparison_sha256,pair_population_sha256:nodePair,global_pair_population_sha256:globalPair,pair_population_binding:nodePair&&globalPair?'EXACT_NODE_AND_GLOBAL_POPULATION_SHA':'PAIR_ID_REPORT_AND_COMPARISON_SHA_ONLY_NO_POPULATION_HASH',split:packet.split,node_index:packet.node_index,node_id:packet.node_id,selected_group_id:packet.selected_group_id??null,selection_basis:packet.selection_basis??null,source:n.source,station:n.station,grain_json:stable(n.grain),layout:campaign.dataset.layout||'SYNCHRONOUS_NODE_CUBE',clock_basis:campaign.dataset.clock_basis||'NATIVE_SOURCE_CLOCK_UNVERIFIED',unit_status:'UNAPPROVED_SOURCE_NUMERIC',component_error_definition:'PREDICTION_MINUS_ACTUAL_COMPONENT',component_error_units:angular?'DIMENSIONLESS_SIN_COS':'UNAPPROVED_SOURCE_NUMERIC',angle_error_definition:angular?'WRAPPED_PREDICTION_MINUS_ACTUAL_DEGREES_[-180,180)':'NOT_APPLICABLE',metrics_scope:packet.metrics_scope,horizon_hours:packet.horizon_hours,target_type:packet.target_type,target_components_json:stable(parts),page_offset:packet.offset,total_population_rows:packet.total_rows};
 const header=[...Object.keys(context),'pair_id','origin_time_native','target_time_native',...parts.map((c:string)=>'actual_'+c),...(angular?['actual_angle_degrees']:[]),...keys.flatMap((key:string)=>[...parts.flatMap((c:string)=>[key+'_prediction_'+c,key+'_error_'+c]),...(angular?[key+'_angle_degrees',key+'_wrapped_error_degrees']:[])])];
 const rows=packet.rows.map((r:any)=>{const actualAngle=angular?projection(r.actual,'CIRCULAR','FIRST'):null;return [...Object.values(context),r.pair_id,r.origin_time,r.target_time,...r.actual,...(angular?[actualAngle]:[]),...keys.flatMap((key:string)=>{const predictedAngle=angular?projection(r.predictions[key],'CIRCULAR','FIRST'):null;return [...parts.flatMap((_:string,i:number)=>[r.predictions[key][i],r.predictions[key][i]-r.actual[i]]),...(angular?[predictedAngle,predictedAngle!==null&&actualAngle!==null?wrappedAngle(predictedAngle-actualAngle):null]:[])];})];});
 return [header,...rows].map(row=>row.map(quote).join(',')).join('\r\n');
}
export function comparisonFilename(packet:any,campaign:any){
 const component=String(packet.target_components[0]||'관측값'),target=packet.target_type==='VECTOR'?'유속유향_수치벡터':itemLabel(component.replace(/_sin$/,''));
 const n=campaign.dataset.nodes[packet.node_index],safe=(v:unknown)=>String(v??'미확인').replace(/[^\p{L}\p{N}._-]+/gu,'_').slice(0,70);
 return ['관측비교',target,n.source,n.station,packet.horizon_hours+'h',packet.split,campaign.stage||'기준실험','p'+packet.offset,String(packet.campaign_id).slice(-8)].map(safe).join('-');
}
