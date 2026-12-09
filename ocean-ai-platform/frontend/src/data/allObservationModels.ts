import {nativeLiteral,sha256,validLabMarkers,validNative} from './predictionLab';

export const observationModelFamilies=['Persistence','SeasonalNaive','MovingAverage','Harmonic','Ridge','RandomForest','HistGradientBoosting','XGBoost','LightGBM','LSTM','GRU','TCN','PatchTST','CNNLSTM','ARIMA','SARIMAX','TFT','iTransformer'];
export const campaignId=(v:unknown):v is string=>typeof v==='string'&&/^abench-[0-9a-f]{24}$/.test(v);
export const observationJobId=(v:unknown):v is string=>typeof v==='string'&&/^channel-[0-9a-f]{20}$/.test(v);
export function observationItemLabel(item:string,label?:string){const known:Record<string,string>={WATER_TEMP:'수온',WATER_TEMP2:'수온 2',SALINITY:'염분',SALINITY2:'염분 2',CURRENT_SPEED:'유속',CURRENT_SPEED2:'유속 2',CURRENT_DIRECT:'유향',CURRENT_DIRECT2:'유향 2',WIND_SPEED:'풍속',WIND_DIRECT:'풍향',AIR_TEMP:'기온',AIR_PRES:'기압',AIR_PRESSURE:'기압',WAVE_HEIGHT:'파고',WAVE_PERIOD:'파주기',ELECT_CONDUCT:'전기전도도'};return known[item]||(/^TIDE_LEVEL_/.test(item)?'조위 · '+item.slice(11):label&&!label.includes('\ufffd')?label:item);}
export function defaultObservationModelIds(models:any[]){return observationModelFamilies.map(family=>models.find(m=>m.family===family&&(family!=='Ridge'||m.parameters?.alpha===1))||models.find(m=>m.family===family)).filter(Boolean).map(m=>m.model_id);}
export function observationModelLabel(model:any){return model?.family==='Ridge'&&typeof model.parameters?.alpha==='number'?'Ridge · α='+model.parameters.alpha:model?.family||model?.model_id||'—';}
const object=(v:any)=>v!==null&&typeof v==='object'&&!Array.isArray(v);
const integer=(v:any)=>Number.isInteger(v)&&v>=0;
export const stable=(v:any):string=>JSON.stringify(v&&typeof v==='object'?Array.isArray(v)?v.map(x=>JSON.parse(stable(x))):Object.fromEntries(Object.keys(v).sort().map(k=>[k,JSON.parse(stable(v[k]))])):v??null);
export const modelSearchStatus=(v:string)=>({QUEUED:'실행 대기',RUNNING:'학습·평가 중',SUCCEEDED:'평가 완료',PARTIAL:'일부 완료',BLOCKED:'입력·평가 보완 필요',FAILED:'실패',AVAILABLE:'실행 가능',UNAVAILABLE:'환경 미준비',SCALAR:'수치 시계열',CIRCULAR:'방향',PROFILE:'수층 자료',VECTOR:'벡터',SPATIAL:'공간장'}[v]||v||'—');

export function readObservationInventory(v:any){
 if(!object(v)||v.schema_version!=='all-observation-model-context-1'||!validLabMarkers(v.markers)||!sha256(v.inventory_sha256)||!Array.isArray(v.items)||v.items.length>5000||!Array.isArray(v.channels)||v.channels.length>100000||!Array.isArray(v.methods)||!Array.isArray(v.purpose_readiness))throw new Error('전체 관측 목록의 원천·검증본을 확인하지 못했습니다.');
 const ids=new Set();for(const row of v.channels){if(!object(row)||!sha256(row.choice_id)||ids.has(row.choice_id)||!['source','station','item','representation'].every(k=>typeof row[k]==='string'&&row[k])||typeof row.scalar_forecast_eligible!=='boolean')throw new Error('원천·관측소·항목·수심 식별자가 올바르지 않습니다.');ids.add(row.choice_id);}
 for(const row of v.items)if(!object(row)||typeof row.item_code!=='string'||!row.item_code||typeof row.representation!=='string'||!Array.isArray(row.reason_codes))throw new Error('항목별 자료형과 제외 근거가 없습니다.');
 return v;
}

export function readObservationCampaignList(v:any){
 if(!object(v)||v.schema_version!=='all-observation-benchmark-1'||!validLabMarkers(v.markers)||!Array.isArray(v.campaigns)||v.campaigns.length>100||v.campaigns.some((r:any)=>!object(r)||!campaignId(r.campaign_id)||typeof r.status!=='string'))throw new Error('전체 항목 모델 실행 목록을 확인하지 못했습니다.');return [...v.campaigns].sort((a:any,b:any)=>String(b.created_at||'').localeCompare(String(a.created_at||'')));
}

export function readObservationCampaign(v:any,id:string){
 if(!object(v)||v.schema_version!=='all-observation-benchmark-1'||v.campaign_id!==id||!campaignId(id)||!sha256(v.protocol_sha256)||!validLabMarkers(v.markers)||v.optimality_claim!==false||!Array.isArray(v.jobs)||!integer(v.total_jobs)||v.total_jobs!==v.jobs.length||!['completed_jobs','failed_jobs','blocked_jobs','total_candidates','completed_candidates'].every(k=>integer(v[k])))throw new Error('모델 탐색의 실행 범위·프로토콜·완료 근거가 다릅니다.');
 const ids=new Set();for(const j of v.jobs){if(!object(j)||!observationJobId(j.job_id)||ids.has(j.job_id)||!sha256(j.choice_id)||!['source','station','item','representation','status'].every(k=>typeof j[k]==='string'&&j[k])||!object(j.window)||!Array.isArray(j.models)||j.models.length>30||typeof j.test_evaluated!=='boolean'||typeof j.selection_frozen!=='boolean'||j.test_evaluated&&(!j.selection_frozen||!sha256(j.report_sha256)||!sha256(j.comparison_sha256)))throw new Error('항목별 데이터 범위·학습 상태·독립 평가 근거가 없습니다.');ids.add(j.job_id);const models=new Set();for(const m of j.models){if(!object(m)||typeof m.model_id!=='string'||models.has(m.model_id)||!observationModelFamilies.includes(m.family)||typeof m.status!=='string')throw new Error('모델별 실제 구현과 학습 상태가 다릅니다.');models.add(m.model_id);}}
 if(v.completed_jobs!==v.jobs.filter((j:any)=>j.test_evaluated).length)throw new Error('실제 TEST 완료와 표시 건수가 다릅니다.');return v;
}

export function readObservationComparison(v:any,campaign:any,job:any,split:string,hours:number,keys:string[]){
 const expected=split==='TEST'?job.report_sha256:job.validation_snapshot_sha256;
 if(!object(v)||v.schema_version!=='all-observation-comparison-1'||!validLabMarkers(v.markers)||v.campaign_id!==campaign.campaign_id||v.job_id!==job.job_id||v.report_sha256!==expected||!sha256(v.comparison_sha256)||v.protocol_sha256!==campaign.protocol_sha256||!sha256(v.snapshot_sha256)||v.split!==split||v.horizon_hours!==hours||v.metrics_scope!=='ENTIRE_FIXED_SPLIT_POPULATION_NOT_DISPLAY_PAGE'||!Array.isArray(v.rows)||v.rows.length>2000||v.returned_rows!==v.rows.length||!integer(v.total_rows)||v.total_rows<v.rows.length||!Array.isArray(v.metrics))throw new Error('실측 비교의 데이터셋·지평·평가 검증본이 선택과 다릅니다.');
 for(const key of ['choice_id','source','station','item','grain','unit','clock_basis','representation','window'])if(stable(v[key])!==stable(job[key]))throw new Error('다른 항목·관측소·수심의 결과를 연결할 수 없습니다.');
 if(split==='TEST'&&(!job.selection_frozen||!job.test_evaluated||v.selection_basis!=='VALIDATION_ONLY'||v.comparison_sha256!==job.comparison_sha256))throw new Error('선정·독립 평가 완료 전 TEST를 표시하지 않습니다.');
 if(!job.models.some((m:any)=>m.model_id===v.baseline_model_id&&m.family==='Persistence')||stable(v.metrics.map((m:any)=>m.model_id).sort())!==stable([...keys].sort()))throw new Error('공통 기준선과 모델 비교 범위가 다릅니다.');
 const low=nativeLiteral(split==='TEST'?job.window.validation_end:job.window.train_end),high=nativeLiteral(split==='TEST'?job.window.end:job.window.validation_end);
 const ids=new Set();let previous='';for(const r of v.rows){if(!object(r)||!sha256(r.pair_id)||ids.has(r.pair_id)||!validNative(r.origin_time)||!validNative(r.target_time)||typeof r.actual!=='number'||!Number.isFinite(r.actual)||!object(r.predictions)||!object(r.errors)||stable(Object.keys(r.predictions).sort())!==stable([...keys].sort())||stable(Object.keys(r.errors).sort())!==stable([...keys].sort()))throw new Error('실측·예측·잔차의 공통 시각 연결이 다릅니다.');
  const origin=nativeLiteral(r.origin_time),target=nativeLiteral(r.target_time);if(origin<low||target>=high||previous&&origin<=previous||Date.parse(target.replace(' ','T')+'Z')-Date.parse(origin.replace(' ','T')+'Z')!==hours*3600000)throw new Error('실제 평가 기간·시간 지평·관측시각 순서가 다릅니다.');previous=origin;ids.add(r.pair_id);
  for(const k of keys)if(typeof r.predictions[k]!=='number'||!Number.isFinite(r.predictions[k])||typeof r.errors[k]!=='number'||!Number.isFinite(r.errors[k])||Math.abs(r.errors[k]-(r.predictions[k]-r.actual))>1e-9)throw new Error('실제 예측값과 잔차가 일치하지 않습니다.');
 }
 for(const m of v.metrics)if(!object(m)||m.count!==v.total_rows||m.horizon_minutes!==hours*60||['mae','rmse','bias'].some(k=>typeof m[k]!=='number'||!Number.isFinite(m[k]))||m.mae<0||m.rmse<0||['r2','skill_vs_persistence'].some(k=>m[k]!==null&&(typeof m[k]!=='number'||!Number.isFinite(m[k])))||!job.models.some((j:any)=>j.model_id===m.model_id&&j.family===m.family&&j.status==='SUCCEEDED'))throw new Error('전체 공통 평가 모집단의 모델별 지표가 없습니다.');
 if((v.selected_model_id??null)!==(job.selected_by_horizon?.[String(hours*60)]??null))throw new Error('예측시간별 Validation 선정 결과가 다릅니다.');
 return v;
}

export function observationComparisonCSV(v:any){const keys=v.metrics.map((m:any)=>m.model_id),identity=['campaign_id','job_id','source','station','item','split','horizon_hours','protocol_sha256','snapshot_sha256','report_sha256','comparison_sha256'],quote=(x:any)=>'"'+String(x??'').replaceAll('"','""')+'"';return [[...identity,'grain','origin_time_native','target_time_native','actual',...keys.flatMap((k:string)=>[k+'_prediction',k+'_error'])],...v.rows.map((r:any)=>[...identity.map(k=>v[k]),stable(v.grain),r.origin_time,r.target_time,r.actual,...keys.flatMap((k:string)=>[r.predictions[k],r.errors[k]])])].map(row=>row.map(quote).join(',')).join('\r\n');}
