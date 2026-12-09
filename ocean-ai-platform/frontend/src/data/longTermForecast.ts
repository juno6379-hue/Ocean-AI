import {sha256,validLabMarkers,validNative,nativeLiteral} from './predictionLab';

export const longTermFamilies=['Persistence','SeasonalNaive','Harmonic','Ridge','HistGradientBoosting','XGBoost','LightGBM','LSTM','GRU','TCN','PatchTST','iTransformer'];
export const longTermId=(value:unknown):value is string=>typeof value==='string'&&/^long-study-[a-f0-9]{20}$/.test(value);
const object=(v:any)=>Boolean(v)&&typeof v==='object'&&!Array.isArray(v);
const states=['REQUESTED','PREPARING_DATA','DATA_BLOCKED','READY','RUNNING','SELECTOR_FROZEN','EVALUATING','SUCCEEDED','PARTIAL','FAILED'];
export const longTermStatus=(value:string)=>({REQUESTED:'요구 범위 등록',PREPARING_DATA:'전체 원천 검증 중',DATA_BLOCKED:'학습 입력 보완 필요',READY:'입력 준비 완료',RUNNING:'실제 학습 중',SELECTOR_FROZEN:'Validation 선정 동결',EVALUATING:'고정 TEST 평가 중',SUCCEEDED:'전체 비교 완료',PARTIAL:'일부 비교 완료',FAILED:'실패',PENDING:'검사 대기',QUEUED:'검사 대기',SCANNING:'원문 검사 중',SOURCE_NOT_FOUND:'원천 미확보',INSUFFICIENT_HISTORY:'10년 입력 부족',NOT_APPLICABLE:'해당 조위 원천 없음',BLOCKED:'입력 조건 미충족',UNIVARIATE_ONLY_SEPARATE_STUDY_REQUIRED:'단변량 입력만 가능'}[value]||value);
export function readLongTermList(value:any){
 if(!object(value)||value.schema_version!=='long-term-forecast-campaign-1'||!validLabMarkers(value.markers)||!Array.isArray(value.studies)||value.studies.length>20||value.studies.some((r:any)=>!object(r)||!longTermId(r.study_id)||!states.concat('INVALID').includes(r.status)))throw new Error('장기 비교 목록의 검증본을 확인하지 못했습니다.');
 return value.studies as any[];
}
export function readLongTermStudy(value:any,id:string){
 if(!object(value)||value.schema_version!=='long-term-forecast-campaign-1'||value.study_id!==id||!longTermId(id)||!sha256(value.request_sha256)||!validLabMarkers(value.markers)||value.source!=='ACTUAL'||!states.includes(value.status)||!object(value.request)||!Array.isArray(value.stations))throw new Error('장기 비교의 ID·원천·진행 상태를 확인하지 못했습니다.');
 const r=value.request;
 if(r.minimum_training_years!==10||JSON.stringify(r.horizons_days)!=='[7,14,30]'||JSON.stringify(r.lookback_hours)!=='[6,12,24,48,72,168]'||JSON.stringify(r.families)!==JSON.stringify(longTermFamilies)||JSON.stringify(r.scopes)!=='["LOCAL","POOLED"]'||JSON.stringify(r.feature_sets)!=='["UNIVARIATE","MULTIVARIATE"]'||r.simulated_included!==false||r.production_approved!==false||r.operational_writes!==0||r.test_reselection!==false||r.selection_split!=='VALIDATION_ONLY'||!Array.isArray(r.stations)||new Set(r.stations).size!==r.stations.length)throw new Error('요청한 전체 관측소·모델·입력·지평 비교 범위와 다릅니다.');
 const seen=new Set();for(const s of value.stations){if(!object(s)||!r.stations.includes(s.station_code)||seen.has(s.station_code)||typeof s.readiness_status!=='string'||!Array.isArray(s.reason_codes))throw new Error('관측소별 데이터 준비 범위가 다릅니다.');seen.add(s.station_code);}
 if(value.data_complete===true&&seen.size!==r.stations.length)throw new Error('전체 관측소의 준비 결과가 누락되었습니다.');
 if(value.status==='SUCCEEDED'&&(!value.data_complete||!value.selection_frozen||!value.test_evaluated||!value.full_requested_scope_completed||!sha256(value.report_sha256)||!sha256(value.selector_sha256)))throw new Error('학습·선정·독립 평가 완료 근거가 없습니다.');
 return value;
}

export function readLongTermComparison(value:any,study:any,view:any,keys:string[]){
 if(!object(value)||value.schema_version!=='long-term-forecast-comparison-1'||!validLabMarkers(value.markers)||value.study_id!==study.study_id||value.view_id!==view.view_id||value.index_sha256!==study.comparison_index_sha256||value.file_sha256!==view.file_sha256||value.unit!==null||value.clock_basis!=='NATIVE_HOUR_AGGREGATION_END_LABEL'||!Array.isArray(value.rows)||value.returned_rows!==value.rows.length||value.rows.length>2000||value.total_rows!==view.rows||!Array.isArray(value.models)||JSON.stringify(value.models.map((m:any)=>m.experiment_key).sort())!==JSON.stringify([...keys].sort()))throw new Error('모델 비교의 관측소·모집단·검증본이 선택 조건과 다릅니다.');
 for(const k of ['split','station_code','scope','features','lookback_hours','target_mode','horizon_days'])if(value[k]!==view[k])throw new Error('모델 비교 범위가 현재 조회 조건과 다릅니다.');
 if(value.split==='TEST'&&study.selection_frozen!==true)throw new Error('선정 동결 전 TEST 비교는 제공하지 않습니다.');
 const seen=new Set();let previous='';
 for(const row of value.rows){if(!object(row)||typeof row.pair_id!=='string'||seen.has(row.pair_id)||!validNative(row.origin_time)||!validNative(row.target_time)||typeof row.actual!=='number'||!Number.isFinite(row.actual)||!object(row.predictions)||JSON.stringify(Object.keys(row.predictions).sort())!==JSON.stringify([...keys].sort())||Object.values(row.predictions).some(v=>typeof v!=='number'||!Number.isFinite(v)))throw new Error('실측·예측의 같은 시각·유효값 연결을 확인하지 못했습니다.');
  const t=nativeLiteral(row.target_time),o=nativeLiteral(row.origin_time);if((Date.parse(t.replace(' ','T')+'Z')-Date.parse(o.replace(' ','T')+'Z'))!==view.horizon_days*86400000||previous&&o<=previous)throw new Error('예측시간이나 원문 시각 순서가 다릅니다.');previous=o;seen.add(row.pair_id);
 }
 for(const model of value.models)if(!object(model.metrics)||model.metrics.rows!==value.total_rows||model.metrics.basis!=='FULL_VIEW_COMMON_POPULATION'||['mae','rmse','bias'].some(k=>typeof model.metrics[k]!=='number'||!Number.isFinite(model.metrics[k])))throw new Error('전체 공통 모집단의 성능 근거가 없습니다.');
 return value;
}

export function longTermComparisonCSV(value:any){const keys=value.models.map((m:any)=>m.experiment_key),quote=(v:any)=>'"'+String(v??'').replaceAll('"','""')+'"';return [['split','station','origin_time_native','target_time_native','horizon_days','actual_hour_mean_raw',...keys.flatMap((key:string)=>[key+'_prediction',key+'_error'])],...value.rows.map((r:any)=>[value.split,value.station_code,r.origin_time,r.target_time,value.horizon_days,r.actual,...keys.flatMap((key:string)=>[r.predictions[key],r.predictions[key]-r.actual])])].map(row=>row.map(quote).join(',')).join('\r\n');}

export function readLongTermMetrics(value:any,study:any,expected:any){
 if(!object(value)||value.schema_version!=='long-term-forecast-metrics-1'||!validLabMarkers(value.markers)||value.source!=='ACTUAL'||value.split!=='TEST'||value.weighting!=='EQUAL_SOURCE_CODE_NOT_PHYSICAL_STATION_INDEPENDENCE'||value.study_id!==study.study_id||study.test_evaluated!==true||value.report_sha256!==study.report_sha256||!sha256(value.manifest_sha256)||!object(value.query)||!Array.isArray(value.rows)||value.rows.length>200||value.returned_rows!==value.rows.length||!Number.isInteger(value.total_rows)||value.total_rows<value.rows.length||!Array.isArray(value.available_months)||value.available_months.some((m:any)=>typeof m!=='string'||!/^20[0-9]{2}-(0[1-9]|1[0-2])$/.test(m)))throw new Error('독립 TEST 지표의 보고서·모집단·검증본을 확인하지 못했습니다.');
 if(study.metrics_manifest_sha256&&value.manifest_sha256!==study.metrics_manifest_sha256)throw new Error('독립 TEST 지표의 게시 검증본이 변경되었습니다.');
 for(const key of ['scope','features','lookback_hours','target_mode','horizon_days','station_code','period','aggregation'])if((value.query[key]??null)!==(expected[key]??null))throw new Error('독립 TEST 표의 조건이 현재 그래프 조건과 다릅니다.');
 const seen=new Set();
 for(const row of value.rows){
  const key=JSON.stringify([row?.experiment_key,row?.station_code??null,row?.seed??null,row?.period??null]);
  if(!object(row)||typeof row.experiment_key!=='string'||seen.has(key)||!longTermFamilies.includes(row.family)||['mae','rmse','bias'].some(k=>typeof row[k]!=='number'||!Number.isFinite(row[k]))||row.mae<0||row.rmse<0||!(row.r2===null||typeof row.r2==='number'&&Number.isFinite(row.r2))||!(row.skill_vs_persistence===null||typeof row.skill_vs_persistence==='number'&&Number.isFinite(row.skill_vs_persistence))||!Number.isInteger(row.samples)||row.samples<=0||!Number.isInteger(row.station_count)||row.station_count<=0)throw new Error('실제 공통 TEST 모집단의 모델별 지표를 확인하지 못했습니다.');
  const reference=['Persistence','SeasonalNaive','Harmonic'].includes(row.family),station=expected.aggregation==='STATION';
  const level=expected.period?'MONTH':station?'STATION':'ALL';
  if(row.is_reference!==reference||row.role!==(reference?'REFERENCE':'CANDIDATE')||row.horizon_days!==expected.horizon_days||row.period!==(expected.period??'ALL')||row.aggregation!==expected.aggregation||row.level!==level||
    (station?(typeof row.station_code!=='string'||!row.station_code||expected.station_code!=null&&row.station_code!==expected.station_code||row.station_count!==1):row.station_code!==null)||
    ['validation_selected_configuration','validation_selected_policy'].some(k=>station?typeof row[k]!=='boolean':row[k]!==null)||
    typeof row.config_id!=='string'||!(row.config_id===row.family||row.config_id.startsWith(row.family+'-'))||row.experiment_key!==[row.scope,row.features,'L'+row.lookback_hours,row.target_mode,row.config_id].join(':')||
    ['scope','features','lookback_hours','target_mode'].some(k=>row[k]!== (reference?({scope:'LOCAL',features:'UNIVARIATE',lookback_hours:6,target_mode:'DIRECT'} as any)[k]:expected[k])))throw new Error('독립 TEST 행의 관측소·목표시각·기준선·집계 범위가 다릅니다.');
  seen.add(key);
 }
 return value;
}

export function longTermMetricsCSV(value:any){
 const identity=['study_id','source','split','report_sha256','manifest_sha256'],query=['aggregation','scope','features','lookback_hours','target_mode','horizon_days','station_code','period'];
 const columns=['experiment_key','family','config_id','aggregation','scope','features','lookback_hours','target_mode','station_code','period','level','horizon_days','mae','rmse','bias','r2','skill_vs_persistence','samples','station_count','role','is_reference','validation_selected_configuration','validation_selected_policy'];
 const quote=(v:any)=>'"'+String(v??'').replaceAll('"','""')+'"';
 return [[...identity,...query.map(k=>'requested_'+k),...columns],...value.rows.map((row:any)=>[...identity.map(k=>value[k]),...query.map(k=>value.query[k]),...columns.map(k=>row[k])])].map(row=>row.map(quote).join(',')).join('\r\n');
}
