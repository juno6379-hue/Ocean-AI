import {nativeLiteral,sha256,validLabMarkers,validNative} from './predictionLab';
import {stable} from './allObservationModels';

export const fusionId=(v:unknown):v is string=>typeof v==='string'&&/^fusion-[0-9a-f]{24}$/.test(v);
const object=(v:any)=>v!==null&&typeof v==='object'&&!Array.isArray(v);
const finite=(v:any)=>typeof v==='number'&&Number.isFinite(v);
const integer=(v:any)=>Number.isInteger(v)&&v>=0;
const kinds=['SCALAR','CIRCULAR','VECTOR'];
export const fusionKindLabel=(v:string)=>({SCALAR:'수치 관측값',CIRCULAR:'방향 · 순환각',VECTOR:'유속·유향 조건부 벡터'}[v]||v);
export const fusionScopeLabel=(v:string)=>v==='LOCAL'?'관측소별 독립':'다중 관측소 통합';
export const fusionFeatureLabel=(v:string)=>v==='UNIVARIATE'?'관측항목 단독':'기상·해양 공변량 결합';
export function defaultFusionGroups(groups:any[],chosen?:string){
 const important=groups.filter(m=>m.group_id===chosen||m.family==='Persistence'&&m.scope==='LOCAL'&&m.feature_set==='UNIVARIATE'||m.family==='Ridge'&&m.parameters?.alpha===1||['TemporalGNN','STGCN','TemporalGRU','TemporalCNN_NoGraph'].includes(m.family)&&m.feature_set==='MULTIVARIATE');
 const selected=groups.find(m=>m.group_id===chosen);
 return [...new Set([...(selected?[selected]:[]),...important].map(m=>m.group_id))].slice(0,10);
}
export const fusionModelLabel=(m:any)=>`${m.family} · ${fusionScopeLabel(m.scope)} · ${fusionFeatureLabel(m.feature_set)}${m.seed!==undefined?' · seed '+m.seed:''}`;
export const wrappedAngle=(v:number)=>(v+180)%360<0?((v+180)%360)+180:((v+180)%360)-180;

export function readFusionList(v:any){
 if(!object(v)||v.schema_version!=='fusion-benchmark-1'||!validLabMarkers(v.markers)||!Array.isArray(v.campaigns)||v.campaigns.length>100||v.campaigns.some((r:any)=>!object(r)||!fusionId(r.campaign_id)||typeof r.status!=='string'))throw new Error('다변량·방향·공간 비교 목록의 검증본을 확인하지 못했습니다.');
 return [...v.campaigns].sort((a:any,b:any)=>String(b.created_at||'').localeCompare(String(a.created_at||'')));
}

export function readFusionCampaign(v:any,id:string){
 if(!object(v)||v.schema_version!=='fusion-benchmark-1'||v.campaign_id!==id||!fusionId(id)||!validLabMarkers(v.markers)||!sha256(v.plan_sha256)||!object(v.dataset)||!fusionId(v.dataset.dataset_id)||!sha256(v.dataset.manifest_sha256)||!kinds.includes(v.dataset.target_type)||!Array.isArray(v.models)||!Array.isArray(v.groups)||!object(v.protocol)||!Array.isArray(v.protocol.seeds))throw new Error('실제 결합 데이터셋·모델·시간 분할의 근거를 확인하지 못했습니다.');
 const d=v.dataset;
 if(!Array.isArray(d.node_ids)||!d.node_ids.length||new Set(d.node_ids).size!==d.node_ids.length||d.node_ids.some((x:any)=>typeof x!=='string'||!x)||!Array.isArray(d.target_components)||d.target_components.length!==(d.target_type==='SCALAR'?1:2)||!Array.isArray(d.horizons_minutes)||d.horizons_minutes.some((n:any)=>!Number.isInteger(n)||n<=0)||!Array.isArray(d.features)||!object(d.window)||!['start','train_end','validation_end','end'].every(k=>validNative(d.window[k])))throw new Error('관측소·순환각·벡터 성분·지평의 대응이 다릅니다.');
 const ids=new Set();for(const m of v.models){if(!object(m)||typeof m.model_id!=='string'||ids.has(m.model_id)||typeof m.group_id!=='string'||typeof m.family!=='string'||!['LOCAL','POOLED'].includes(m.scope)||!['UNIVARIATE','MULTIVARIATE'].includes(m.feature_set)||!v.protocol.seeds.includes(m.seed)||typeof m.status!=='string')throw new Error('모델별 학습 seed·입력·통합 방식이 다릅니다.');ids.add(m.model_id);}
 if(v.test_evaluated&&(!v.selection_frozen||!sha256(v.report_sha256)))throw new Error('선정 동결·독립 TEST 평가 근거가 없습니다.');
 return v;
}

export function projection(values:number[],kind:string,component:string):number|null{
 if(kind==='SCALAR')return values[0];
 if(kind==='VECTOR'&&component==='ANGLE'&&Math.hypot(...values)<=1e-12)return null;
 if(kind==='CIRCULAR'||component==='ANGLE')return (Math.atan2(values[0],values[1])*180/Math.PI+360)%360;
 if(component==='MAGNITUDE')return Math.hypot(values[0],values[1]);
 return values[component==='SECOND'?1:0];
}

export function readFusionComparison(v:any,campaign:any,split:string,node:number,hours:number,keys:string[]){
 const d=campaign.dataset,expected=split==='TEST'?campaign.report_sha256:campaign.validation_snapshot_sha256;
 if(!object(v)||v.schema_version!=='fusion-comparison-1'||!validLabMarkers(v.markers)||v.campaign_id!==campaign.campaign_id||v.dataset_id!==d.dataset_id||v.dataset_manifest_sha256!==d.manifest_sha256||v.report_sha256!==expected||!sha256(v.comparison_sha256)||v.split!==split||v.node_index!==node||v.node_id!==d.node_ids[node]||v.horizon_hours!==hours||v.target_type!==d.target_type||stable(v.target_components)!==stable(d.target_components)||!Array.isArray(v.rows)||v.rows.length>2000||v.returned_rows!==v.rows.length||!integer(v.total_rows)||v.total_rows<v.rows.length||!Array.isArray(v.metrics)||v.metrics_scope!=='ENTIRE_FIXED_SPLIT_POPULATION_NOT_DISPLAY_PAGE')throw new Error('실측 비교의 관측소·데이터·자료형·지평·평가 검증본이 다릅니다.');
 if(split==='TEST'&&(!campaign.selection_frozen||!campaign.test_evaluated||v.selection_basis!=='VALIDATION_ONLY'))throw new Error('Validation 선정 동결 전 TEST를 표시할 수 없습니다.');
 const chosen=campaign.selected_by_node_horizon?.[d.node_ids[node]]?.[String(hours*60)]??campaign.selected_by_horizon?.[String(hours*60)]??null;
 if((v.selected_group_id??null)!==chosen)throw new Error('관측소·예측시간별 Validation 선정이 다릅니다.');
 const selected=keys.map(k=>campaign.models.find((m:any)=>m.model_id===k&&m.status==='SUCCEEDED'));
 if(selected.some(m=>!m)||stable(v.metrics.map((m:any)=>m.model_id).sort())!==stable([...keys].sort()))throw new Error('선택한 실제 학습 모델 범위가 다릅니다.');
 const ids=new Set();let previous='';
 const low=nativeLiteral(split==='TEST'?d.window.validation_end:d.window.train_end),high=nativeLiteral(split==='TEST'?d.window.end:d.window.validation_end);
 for(const row of v.rows){
  if(!object(row)||!sha256(row.pair_id)||ids.has(row.pair_id)||!validNative(row.origin_time)||!validNative(row.target_time)||!Array.isArray(row.actual)||row.actual.length!==d.target_components.length||!row.actual.every(finite)||!object(row.predictions)||stable(Object.keys(row.predictions).sort())!==stable([...keys].sort()))throw new Error('실측·예측의 공통 시각·성분 연결이 다릅니다.');
  const origin=nativeLiteral(row.origin_time),target=nativeLiteral(row.target_time);
  if(origin<low||target>=high||previous&&origin<=previous||Date.parse(target.replace(' ','T')+'Z')-Date.parse(origin.replace(' ','T')+'Z')!==hours*3600000)throw new Error('고정된 예측 기준시각·목표시각이 다릅니다.');previous=origin;ids.add(row.pair_id);
  for(const key of keys)if(!Array.isArray(row.predictions[key])||row.predictions[key].length!==d.target_components.length||!row.predictions[key].every(finite))throw new Error('모델 예측의 실제 성분이 누락되었습니다.');
  if(d.target_type==='CIRCULAR'&&[row.actual,...keys.map(k=>row.predictions[k])].some(a=>Math.hypot(...a)<=1e-12))throw new Error('방향을 결정할 수 없는 영벡터입니다.');
 }
 for(const metric of v.metrics){const count=metric.count??metric.samples;if(!finite(metric.mae)||!finite(metric.rmse)||metric.mae<0||metric.rmse<0||count!==v.total_rows)throw new Error('전체 공통 평가 모집단의 지표를 확인하지 못했습니다.');}
 return v;
}

export function plotRows(packet:any,component:string){
 let lastAngle:number|null=null,lastTime:number|null=null;
 return packet.rows.map((r:any)=>{
  const angular=packet.target_type==='CIRCULAR'||component==='ANGLE';
  const actual=projection(r.actual,packet.target_type,component),now=Date.parse(nativeLiteral(r.target_time).replace(' ','T')+'Z');
  const connected=lastAngle!==null&&lastTime!==null&&now-lastTime<=6*3600000;
  const displayActual=angular&&connected&&actual!==null?lastAngle!+wrappedAngle(actual-lastAngle!):actual;
  lastAngle=displayActual;lastTime=now;
  const predictions=Object.fromEntries(Object.entries(r.predictions).map(([key,value])=>{const p=projection(value as number[],packet.target_type,component);return [key,angular?p!==null&&actual!==null&&displayActual!==null?displayActual+wrappedAngle(p-actual):null:p];}));
  return {...r,display_actual:displayActual,display_predictions:predictions,display_errors:Object.fromEntries(Object.entries(predictions).map(([key,p])=>[key,p!==null&&displayActual!==null?Number(p)-displayActual:null]))};
 });
}

export function readFusionReliability(v:any,campaign:any){
 const d=campaign.dataset,a=v?.analysis;
 if(!object(v)||v.schema_version!=='fusion-reliability-view-1'||!validLabMarkers(v.markers)||v.campaign_id!==campaign.campaign_id||v.report_sha256!==campaign.report_sha256||v.dataset_id!==d.dataset_id||v.dataset_manifest_sha256!==d.manifest_sha256||!sha256(v.reliability_sha256)||!object(a)||a.test_reselection!==false||a.selection_performed!==false||a.target_kind!==d.target_type||stable(a.station_ids)!==stable(d.node_ids)||stable(a.horizons_minutes)!==stable(d.horizons_minutes)||!sha256(a.pair_population_sha256)||!sha256(a.protocol_sha256)||!Array.isArray(a.rows)||!object(a.confidence)||!object(a.confidence_by_station))throw new Error('신뢰도 보고서의 실제 데이터·관측소·지평·선정 근거가 다릅니다.');
 const groupIDs=campaign.groups.filter((g:any)=>g.status==='SUCCEEDED').map((g:any)=>g.group_id).sort();
 if(stable(Object.keys(a.confidence).sort())!==stable(groupIDs)||stable(Object.keys(a.confidence_by_station).sort())!==stable([...d.node_ids].sort())||a.protocol?.bootstrap_replicates!==2000||a.protocol?.confidence_level!==.95||a.protocol?.primary_block_days!==7||a.protocol?.familywise_error_control_claimed!==false)throw new Error('실제로 완료된 모델 그룹·신뢰구간 방법이 다릅니다.');
 const interval=(x:any)=>x===null||object(x)&&finite(x.low)&&finite(x.high)&&x.low<=x.high&&x.confidence_level===.95&&integer(x.finite_replicates)&&x.finite_replicates>=1900&&x.finite_replicates<=2000;
 const check=(map:any)=>{if(stable(Object.keys(map).sort())!==stable(groupIDs))throw new Error('관측소별 모델 그룹 범위가 다릅니다.');for(const key of groupIDs){const records=map[key];if(!Array.isArray(records)||stable(records.map((r:any)=>r.block_days).sort((x:number,y:number)=>x-y))!=='[3,7,14]')throw new Error('시간 블록 민감도 범위가 다릅니다.');for(const r of records){if(r.resamples!==2000||r.all_nodes_and_fixed_seeds_resampled_together!==true||!Array.isArray(r.horizons)||r.horizons.length!==d.horizons_minutes.length)throw new Error('짝지은 블록·seed·예측시간의 대응이 다릅니다.');for(let i=0;i<r.horizons.length;i++){const h=r.horizons[i];if(h.index!==i||!finite(h.rmse)||h.rmse<0||!finite(h.baseline_rmse)||h.baseline_rmse<0||!finite(h.rmse_improvement)||Math.abs(h.rmse_improvement-(h.baseline_rmse-h.rmse))>1e-8||!interval(h.improvement_interval)||!interval(h.skill_interval)||h.skill_vs_persistence!==null&&!finite(h.skill_vs_persistence))throw new Error('신뢰구간의 수치·순서·같은 기준선이 다릅니다.');const ci=h.improvement_interval,interpretation=ci?ci.low>0?'SUPPORTED_IMPROVEMENT_WITHIN_FIXED_TEST':ci.high<0?'SUPPORTED_WORSE_WITHIN_FIXED_TEST':'NO_CLEAR_DIFFERENCE_WITHIN_FIXED_TEST':'INSUFFICIENT_EVIDENCE';if(h.interpretation!==interpretation)throw new Error('신뢰구간과 개선 판단이 일치하지 않습니다.');}}}};
 check(a.confidence);for(const station of d.node_ids)check(a.confidence_by_station[station]);
 for(const row of a.rows){const chosen=(campaign.selected_by_node_horizon?.[row.station]??campaign.selected_by_horizon)?.[String(row.horizon_minutes)];if(row.validation_selected!==(chosen===row.model_key))throw new Error('Validation 선정 배지가 동결된 선정과 다릅니다.');if(!groupIDs.includes(row.model_key)||!d.node_ids.concat(['ALL_NODES_MICRO','ALL_NODES_MACRO']).includes(row.station)||!d.horizons_minutes.includes(row.horizon_minutes)||!integer(row.samples)||row.samples<1||!finite(row.mae)||row.mae<0||!finite(row.rmse)||row.rmse<0||row.calendar_basis!=='TARGET_NATIVE_VALID_TIME'||row.skill_vs_persistence!==null&&!finite(row.skill_vs_persistence))throw new Error('계절·월·관측소별 전체 모집단 지표가 다릅니다.');}
 return v;
}

export function fusionCSV(v:any){
 const keys=v.metrics.map((m:any)=>m.model_id),quote=(x:any)=>'"'+String(x??'').replaceAll('"','""')+'"';
 const identity=['campaign_id','dataset_id','dataset_manifest_sha256','report_sha256','comparison_sha256','split','node_id','horizon_hours','target_type'];
 const components=v.target_components;
 return [[...identity,'pair_id','origin_time_native','target_time_native',...components.map((c:string)=>'actual_'+c),...keys.flatMap((key:string)=>components.map((c:string)=>key+'_'+c))],...v.rows.map((r:any)=>[...identity.map(k=>v[k]),r.pair_id,r.origin_time,r.target_time,...r.actual,...keys.flatMap((key:string)=>r.predictions[key])])].map(row=>row.map(quote).join(',')).join('\r\n');
}
