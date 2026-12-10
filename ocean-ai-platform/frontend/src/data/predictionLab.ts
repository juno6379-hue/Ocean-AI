import {API_BASE_URL} from '../api/client';

export type PredictionKind='TIDE'|'WATER_TEMP'|'CURRENT';
export type LabChoice={choice_id:string;kind:PredictionKind;source:string;station:string;item:string;month:string;grain:unknown;unit:string|null;clock_basis:string;available_start:string;available_end:string;paired_available?:boolean;paired_direction_item?:string;default_config?:Partial<LabDraft>;[key:string]:unknown};
export type LabMethod={id:string;label?:string;available?:boolean;status?:string;reason?:string;stage?:string;[key:string]:any};
export type LabContext={schema_version:'prediction-lab-context-1';catalog_sha256:string;choices:LabChoice[];methods:LabMethod[];limits:Record<string,number>;markers:Record<string,unknown>;[key:string]:any};
export type LabDraft={choice_id:string;start:string;end:string;train_end:string;validation_end:string;lookback_steps:number;horizon_minutes:number;alphas:string;current_encoding:'RAW_SCALAR'|'RAW_POLAR_NUMERIC_DEGREES_CONDITIONAL';model_ids:string[];device:'CPU'|'GPU';epochs:number;horizons_minutes:number[];seasonal_period_minutes:number;parameters_json:string};
export type LabApplied=Omit<LabDraft,'alphas'|'parameters_json'>&{alphas:number[];catalog_sha256:string;month:string;parameters:Record<string,Record<string,unknown>>};
export type LabSession={lab_id:string;lab_token:string;session_revision:number;markers:Record<string,unknown>};
export type LabRun={run_id:string;status:'QUEUED'|'RUNNING'|'SUCCEEDED'|'FAILED';stage:string;progress:number;error?:unknown;selection:Record<string,unknown>;dataset?:any;evaluation?:any;artifact_sha256?:string;run_sha256?:string;release?:any;markers:Record<string,unknown>;[key:string]:any};
export type LabCompare={rows:{target_time:string;origin_time:string;actual:(number|null)[];persistence:number[];prediction:number[];error:(number|null)[];[key:string]:unknown}[];metrics:any;[key:string]:any};
export const predictionKindLabels:Record<PredictionKind,string>={TIDE:'조위',CURRENT:'해수유동',WATER_TEMP:'수온'};
export const modelLabel=(method:string)=>({PERSISTENCE:'Persistence · 관측값 유지',RIDGE:'Ridge · 선형 자기회귀',HIST_GRADIENT_BOOSTING:'HistGradientBoosting · 비선형',HISTGRADIENTBOOSTING:'HistGradientBoosting · 비선형'}[method]||method);
export const extensionModelNotes:Record<string,string>={
 ARIMA:'TRAIN에서 계수를 적합하고 각 기준시각의 과거 창으로 상태를 계산합니다. 미래 실측으로 재적합하지 않습니다.',
 SARIMAX:'외생변수 없는 계절 상태공간 실험입니다. 계절 주기는 native 관측 단계이며 천문조나 기상 예보를 뜻하지 않습니다.',
 TFT:'변수 선택·게이트·LSTM·시간 Attention을 사용합니다. 알려진 미래 입력은 상대시간·선택 지평이며 미래 실측은 제외합니다.',
 iTransformer:'변수를 토큰으로 Attention을 수행합니다. 단일 변수는 토큰 1개이며 다변량·공간 분석 효과를 주장하지 않습니다.'
};
export function extensionModelPreset(context:LabContext){return ['Persistence','SeasonalNaive','Ridge','ARIMA','SARIMAX','TFT','iTransformer'].filter(id=>context.methods.some(method=>method.id===id&&method.status==='AVAILABLE'));}
export const sha256=(value:unknown):value is string=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);
const object=(value:unknown):value is Record<string,any>=>Boolean(value)&&typeof value==='object'&&!Array.isArray(value);
const identifier=(value:unknown):value is string=>typeof value==='string'&&/^[A-Za-z0-9_-]{1,128}$/.test(value);
export function validLabMarkers(value:unknown){return object(value)&&value.source==='ACTUAL'&&value.is_sample===false&&value.development_only===true&&value.production_eligible===false&&['operational_writes','model_registry_writes','final_qc_writes','training_queue_writes'].every(key=>value[key]===0);}
export function nativeLiteral(value:string){const literal=value.trim().replace('T',' ');return /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(literal)?literal+':00':literal;}
const nativePattern=/^\d{4}-(0[1-9]|1[0-2])-([0-2]\d|3[01]) ([01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{1,6})?)?$/;
export function validNative(value:unknown):value is string {
 if(typeof value!=='string'||!nativePattern.test(nativeLiteral(value)))return false;
 const literal=nativeLiteral(value),date=new Date(literal.replace(' ','T')+'Z');return Number.isFinite(date.getTime())&&date.toISOString().slice(0,10)===literal.slice(0,10);
}
export function grainLabel(grain:unknown){if(grain===null||grain===undefined)return '원천 grain 미확인';return typeof grain==='string'?grain:JSON.stringify(grain);}
export function readLabContext(value:any):LabContext {
 if(!object(value)||value.schema_version!=='prediction-lab-context-1'||!sha256(value.catalog_sha256)||!Array.isArray(value.choices)||!Array.isArray(value.methods)||!value.methods.length||value.methods.some((method:any)=>!object(method)||typeof method.id!=='string'||(method.label!==undefined&&typeof method.label!=='string'))||!object(value.limits)||!validLabMarkers(value.markers))throw new Error('예측 실험실 원천 목록의 계약·검증본이 올바르지 않습니다.');
 const ids=new Set();for(const choice of value.choices){if(!object(choice)||typeof choice.choice_id!=='string'||!choice.choice_id||ids.has(choice.choice_id)||!['TIDE','WATER_TEMP','CURRENT'].includes(choice.kind)||!['source','station','item','month','clock_basis'].every(key=>typeof choice[key]==='string'&&choice[key])||!validNative(choice.available_start)||!validNative(choice.available_end)||nativeLiteral(choice.available_start)>nativeLiteral(choice.available_end)||(choice.unit!==null&&typeof choice.unit!=='string'))throw new Error('원천·관측소·항목·grain의 실제 가용 범위를 확인하지 못했습니다.');ids.add(choice.choice_id);}
 return value as LabContext;
}
export function readLabSession(value:any):LabSession {
 if(!object(value)||!identifier(value.lab_id)||typeof value.lab_token!=='string'||value.lab_token.length<16||!Number.isInteger(value.session_revision)||value.session_revision<1||!validLabMarkers(value.markers))throw new Error('개발 실험 세션을 확인하지 못했습니다.');return value as LabSession;
}
export function readLabRun(value:any,runId?:string,expected?:LabApplied):LabRun {
 if(!object(value)||!identifier(value.run_id)||(runId&&value.run_id!==runId)||!['QUEUED','RUNNING','SUCCEEDED','FAILED'].includes(value.status)||typeof value.stage!=='string'||typeof value.progress!=='number'||!Number.isFinite(value.progress)||value.progress<0||value.progress>100||!object(value.selection)||!validLabMarkers(value.markers))throw new Error('학습 작업의 식별자·진행 상태가 일치하지 않습니다.');
 if(expected){for(const key of ['choice_id','catalog_sha256','lookback_steps','device'])if(value.selection[key]!==expected[key as keyof LabApplied])throw new Error('학습 응답의 원천·조건이 요청과 다릅니다.');for(const key of ['start','end','train_end','validation_end'] as const)if(nativeLiteral(String(value.selection[key]))!==nativeLiteral(expected[key]))throw new Error('학습 응답의 고정 분할 시간창이 요청과 다릅니다.');if(JSON.stringify(value.selection.horizons_minutes)!==JSON.stringify(expected.horizons_minutes))throw new Error('학습 응답의 예측 지평이 요청과 다릅니다.');}
 if(value.status==='SUCCEEDED'){
  if(!sha256(value.artifact_sha256)||!sha256(value.run_sha256)||!object(value.dataset)||!sha256(value.dataset.snapshot_sha256)||!Array.isArray(value.dataset.components)||!value.dataset.components.length||!object(value.evaluation)||value.evaluation.selection_scope!=='VALIDATION_ONLY'||!Array.isArray(value.evaluation.candidates)||!value.evaluation.candidates.length||!value.evaluation.candidates.some((candidate:any)=>candidate.model_id===value.evaluation.selected_model_id))throw new Error('성공한 작업의 고정 데이터셋·VALIDATION 선정·모델 해시를 확인하지 못했습니다.');
  for(const candidate of value.evaluation.candidates)if(!object(candidate)||typeof candidate.model_id!=='string'||!sha256(candidate.artifact_sha256)||!['validation','test'].every(split=>object(candidate[split])&&['mae','rmse','bias'].every(key=>typeof candidate[split][key]==='number'&&Number.isFinite(candidate[split][key]))))throw new Error('후보별 실제 VALIDATION·TEST 평가를 확인하지 못했습니다.');
 }
 return value as LabRun;
}
export function readLabRelease(value:any,run:LabRun){
 if(!object(value)||!identifier(value.release_id)||!sha256(value.release_sha256)||value.run_id!==run.run_id||value.run_sha256!==run.run_sha256||value.snapshot_sha256!==run.dataset?.snapshot_sha256||value.development_only!==true||value.production_eligible!==false||!run.evaluation.candidates.some((candidate:any)=>candidate.model_id===value.selected_model_id&&candidate.artifact_sha256===value.artifact_sha256)||(value.markers!==undefined&&!validLabMarkers(value.markers)))throw new Error('시험 배포가 현재 작업·데이터셋·후보 모델과 일치하지 않습니다.');return value;
}
export function readLabComparison(value:any,run:LabRun,release:any):LabCompare {
 if(value?.run_sha256!==run.run_sha256)throw new Error('비교 결과의 학습 작업 검증본이 다릅니다.');
 if(!object(value)||value.schema_version!=='prediction-lab-comparison-1'||!validLabMarkers(value.markers)||value.run_id!==run.run_id||value.release_id!==release?.release_id||value.release_sha256!==release?.release_sha256||!sha256(value.comparison_sha256)||value.choice_id!==run.selection.choice_id||value.snapshot_sha256!==run.dataset?.snapshot_sha256||value.clock_basis!==run.dataset?.clock_basis||JSON.stringify(value.components)!==JSON.stringify(run.dataset?.components)||!Array.isArray(value.rows)||value.rows.length>2000||value.returned_rows!==value.rows.length||!Number.isInteger(value.total_rows)||value.total_rows<value.rows.length||!run.evaluation.candidates.some((candidate:any)=>candidate.model_id===value.model_id&&candidate.artifact_sha256===value.artifact_sha256))throw new Error('비교 결과의 작업·배포·원천·데이터셋이 선택 결과와 다릅니다.');
 const width=value.components.length,ids=new Set(),finiteVector=(vector:any)=>Array.isArray(vector)&&vector.length===width&&vector.every((number:any)=>typeof number==='number'&&Number.isFinite(number));
 for(const row of value.rows){if(!object(row)||typeof row.pair_id!=='string'||ids.has(row.pair_id)||!validNative(row.origin_time)||!validNative(row.target_time)||nativeLiteral(row.target_time)<=nativeLiteral(row.origin_time)||!finiteVector(row.actual)||!finiteVector(row.persistence)||!finiteVector(row.prediction)||!finiteVector(row.error)||row.error.some((error:number,index:number)=>Math.abs(error-(row.prediction[index]-row.actual[index]))>1e-7*Math.max(1,Math.abs(error),Math.abs(row.actual[index]))))throw new Error('동일 목표시각의 실측·예측·오차 쌍을 확인하지 못했습니다.');
  const elapsed=(Date.parse(nativeLiteral(row.target_time).replace(' ','T')+'Z')-Date.parse(nativeLiteral(row.origin_time).replace(' ','T')+'Z'))/60000;
  if(!Array.isArray(run.selection.horizons_minutes)||!run.selection.horizons_minutes.includes(row.horizon_minutes)||Math.abs(elapsed-Number(row.horizon_minutes))>1e-6)throw new Error('비교 쌍의 목표시각과 예측 지평이 일치하지 않습니다.');
  if(typeof run.selection.validation_end==='string'&&nativeLiteral(row.origin_time)<nativeLiteral(run.selection.validation_end))throw new Error('TEST 밖의 출발시각이 독립 비교 결과에 포함되었습니다.');
  if(typeof run.selection.validation_end==='string'&&nativeLiteral(row.target_time)<nativeLiteral(run.selection.validation_end))throw new Error('TEST 밖의 자료가 독립 비교 결과에 포함되었습니다.');
  if(typeof run.selection.end==='string'&&nativeLiteral(row.target_time)>=nativeLiteral(run.selection.end))throw new Error('실험 종료 기준시각 이후 자료가 비교 결과에 포함되었습니다.');ids.add(row.pair_id);
 }
 return value as LabCompare;
}
export function readLabPrediction(value:any,run:LabRun,release:any):LabCompare {
 if(value?.run_sha256!==run.run_sha256||value?.model_id!==release?.selected_model_id||value?.artifact_sha256!==release?.artifact_sha256||value?.metrics!==null||value?.baseline_metrics!==null)throw new Error('미래 예측의 배포 모델·검증본 또는 미산정 지표가 올바르지 않습니다.');
 if(!object(value)||value.schema_version!=='prediction-lab-prediction-1'||value.serving_mode!=='DEPLOYED_MODEL_NATIVE_CUTOFF_FORECAST'||!validLabMarkers(value.markers)||value.run_id!==run.run_id||value.release_id!==release?.release_id||value.release_sha256!==release?.release_sha256||value.choice_id!==run.selection.choice_id||value.snapshot_sha256!==run.dataset?.snapshot_sha256||value.clock_basis!==run.dataset?.clock_basis||JSON.stringify(value.components)!==JSON.stringify(run.dataset?.components)||!Array.isArray(value.rows)||value.rows.length>10||value.returned_rows!==value.rows.length||!sha256(value.prediction_sha256??value.comparison_sha256))throw new Error('미래 예측의 배포·원천·데이터셋을 확인하지 못했습니다.');
 const width=value.components.length,ids=new Set(),finiteVector=(vector:any)=>Array.isArray(vector)&&vector.length===width&&vector.every((number:any)=>typeof number==='number'&&Number.isFinite(number));
 for(const row of value.rows){if(!object(row)||typeof row.pair_id!=='string'||ids.has(row.pair_id)||!validNative(row.origin_time)||!validNative(row.target_time)||nativeLiteral(row.target_time)<=nativeLiteral(row.origin_time)||!finiteVector(row.prediction)||!finiteVector(row.persistence)||!Array.isArray(row.actual)||row.actual.length!==width||!Array.isArray(row.error)||row.error.length!==width||typeof row.actual_available!=='boolean'||nativeLiteral(row.origin_time)>=nativeLiteral(String(run.selection.end)))throw new Error('기준시각 이전 입력에 연결된 미래 예측을 확인하지 못했습니다.');
  const elapsed=(Date.parse(nativeLiteral(row.target_time).replace(' ','T')+'Z')-Date.parse(nativeLiteral(row.origin_time).replace(' ','T')+'Z'))/60000;
  if(!Array.isArray(run.selection.horizons_minutes)||!run.selection.horizons_minutes.includes(row.horizon_minutes)||Math.abs(elapsed-Number(row.horizon_minutes))>1e-6)throw new Error('미래 예측의 목표시각과 고정 지평이 일치하지 않습니다.');
  if(row.actual_available?(!finiteVector(row.actual)||!finiteVector(row.error)||row.error.some((error:number,index:number)=>Math.abs(error-(row.prediction[index]-row.actual[index]))>1e-7*Math.max(1,Math.abs(error),Math.abs(row.actual[index])))):(row.actual.some((item:any)=>item!==null)||row.error.some((item:any)=>item!==null)))throw new Error('실측이 없는 미래의 값·오차를 생성할 수 없습니다.');ids.add(row.pair_id);
 }
 return value as LabCompare;
}
export function readLabAnomaly(value:any,run:LabRun){
 if(!object(value)||value.schema_version!=='prediction-lab-anomaly-1'||value.run_id!==run.run_id||value.run_sha256!==run.run_sha256||value.snapshot_sha256!==run.dataset?.snapshot_sha256||!validLabMarkers(value.markers)||!sha256(value.report_sha256)||!Array.isArray(value.candidates)||!Array.isArray(value.blocked)||!Array.isArray(value.rows)||value.total_rows!==value.rows.length||value.ground_truth_available!==false||value.evaluation?.status!=='NOT_EVALUATED'||['precision','recall','f1'].some(key=>value.evaluation?.[key]!==null)||value.evidence_fusion?.recommendation_score!==null)throw new Error('이상탐지 결과의 실제 원천·독립 평가·Fusion 경계를 확인하지 못했습니다.');
 for(const candidate of value.candidates)if(!['IsolationForest','OneClassSVM'].includes(candidate.model_id)||!sha256(candidate.artifact_sha256)||candidate.threshold_source!=='VALIDATION_99TH_PERCENTILE'||typeof candidate.threshold!=='number'||!Number.isFinite(candidate.threshold))throw new Error('이상탐지 학습·검증 임계값의 근거가 올바르지 않습니다.');
 for(const row of value.rows)if(!validNative(row.origin_time)||!Array.isArray(row.target_times)||row.target_times.some((time:any)=>!validNative(time))||!object(row.scores)||!Array.isArray(row.residual)||row.residual.some((point:any)=>typeof point!=='number'||!Number.isFinite(point)))throw new Error('이상탐지 점수와 예측 Residual의 동일 원천 연결을 확인하지 못했습니다.');
 return value;
}
export function readLabHistory(value:any){
 if(!object(value)||value.schema_version!=='prediction-lab-history-1'||!validLabMarkers(value.markers)||!Array.isArray(value.runs)||value.runs.length>50||value.returned_rows!==value.runs.length||value.limit!==50)throw new Error('서버 보존 학습 이력의 읽기 전용 계약을 확인하지 못했습니다.');
 for(const row of value.runs)if(!object(row)||!identifier(row.run_id)||!['QUEUED','RUNNING','SUCCEEDED','FAILED','INTERRUPTED','INVALID'].includes(row.status)||row.read_only!==true||row.development_only!==true||row.production_eligible!==false||['lab_id','lab_token','token','token_hash','token_sha256'].some(key=>key in row)||!['VERIFIED','NOT_COMPLETED','INVALID'].includes(row.integrity)||(row.status==='INTERRUPTED'&&(row.integrity!=='NOT_COMPLETED'||row.invalid_reason!=='WORKER_INTERRUPTED'))||(row.status==='SUCCEEDED'&&(!sha256(row.snapshot_sha256)||row.integrity!=='VERIFIED')))throw new Error('서버 이력에 검증되지 않은 결과나 쓰기 권한 정보가 포함되었습니다.');return value;
}
export function draftForChoice(choice:LabChoice,cutoff?:string):LabDraft {
 const start=nativeLiteral(choice.available_start),availableEnd=nativeLiteral(String(choice.default_config?.end||choice.available_end));
 const end=cutoff&&validNative(cutoff)&&nativeLiteral(cutoff)<availableEnd?nativeLiteral(cutoff):availableEnd;
 // UTC is only a timezone-free calendar arithmetic frame; no source-to-UTC conversion is asserted.
 const nativeEpoch=(value:string)=>Date.parse(value.replace(' ','T')+'Z');
 const lower=nativeEpoch(start),upper=nativeEpoch(end),span=upper-lower;
 const boundary=(fraction:number)=>Number.isFinite(span)&&span>0?new Date(lower+Math.floor(span*fraction/60000)*60000).toISOString().slice(0,19).replace('T',' '):start;
 const defaults=choice.default_config||{},windowUnchanged=start===nativeLiteral(String(defaults.start||start))&&end===nativeLiteral(String(defaults.end||end));
 return {choice_id:choice.choice_id,start,end,train_end:windowUnchanged&&defaults.train_end?nativeLiteral(defaults.train_end):boundary(.6),validation_end:windowUnchanged&&defaults.validation_end?nativeLiteral(defaults.validation_end):boundary(.8),lookback_steps:defaults.lookback_steps||12,horizon_minutes:defaults.horizon_minutes||60,horizons_minutes:[defaults.horizon_minutes||60],alphas:'0.1, 1, 10',current_encoding:'RAW_SCALAR',model_ids:['Persistence','Ridge','HistGradientBoosting'],device:'CPU',epochs:5,seasonal_period_minutes:1440,parameters_json:'{}'};
}
export function applyLabDraft(draft:LabDraft,context:LabContext):LabApplied {
 const choice=context.choices.find(row=>row.choice_id===draft.choice_id);if(!choice)throw new Error('실제 원천·관측소·항목을 선택하세요.');
 const times=[draft.start,draft.train_end,draft.validation_end,draft.end].map(nativeLiteral);
 if(times.some(value=>!validNative(value))||times.some((value,index)=>index>0&&value<=times[index-1]))throw new Error('시작 < TRAIN 종료 < VALIDATION 종료 < TEST 종료 순서로 고정 시간창을 입력하세요.');
 if(times[0]<nativeLiteral(choice.available_start)||times[3]>nativeLiteral(String(choice.default_config?.end||choice.available_end)))throw new Error('선택 원천이 실제 보유한 기간 안에서 시간창을 선택하세요.');
 if(!Number.isInteger(draft.lookback_steps)||draft.lookback_steps<2||!Number.isInteger(draft.horizon_minutes)||draft.horizon_minutes<1)throw new Error('Lookback은 2 이상, 예측 지평은 양의 정수여야 합니다.');
 const maxLookback=context.limits.max_lookback_steps??512,maxHorizon=context.limits.max_horizon_minutes??10080;
 if(draft.lookback_steps>maxLookback||draft.horizon_minutes>maxHorizon)throw new Error(`Lookback ${maxLookback}단계, 예측 지평 ${maxHorizon}분 이내로 선택하세요.`);
 if(draft.current_encoding==='RAW_POLAR_NUMERIC_DEGREES_CONDITIONAL'&&(choice.kind!=='CURRENT'||!(choice.paired_available===true||choice.paired_direction_available===true)))throw new Error('같은 시각·grain에 연결된 실제 유향이 있는 원천만 조건부 벡터 실험을 할 수 있습니다.');
 const alphas=draft.alphas.split(',').map(value=>Number(value.trim()));if(!alphas.length||alphas.length>4||alphas.some(value=>!Number.isFinite(value)||value<=0||value>10000)||new Set(alphas).size!==alphas.length)throw new Error('Ridge alpha 후보는 중복 없는 양수 1~4개, 각 10000 이하로 입력하세요.');
 if(!draft.model_ids.length||draft.model_ids.some(id=>!context.methods.some(method=>method.id===id&&method.status==='AVAILABLE'&&method.task!=='ANOMALY_DETECTION')))throw new Error('실행 가능한 예측 후보 모델을 하나 이상 선택하세요.');
 const horizons=[...new Set(draft.horizons_minutes)].sort((a,b)=>a-b);if(!horizons.length||horizons.length>10||horizons.some(value=>!(context.horizons_minutes||[1,10,30,60,180,360,720,1440,2880,4320]).includes(value)))throw new Error('서버가 지원하는 예측 지평을 하나 이상 선택하세요.');
 if(context.devices&&!context.devices.some((device:any)=>device.id===draft.device&&device.status==='AVAILABLE'))throw new Error('사용 가능한 실제 실행 장치를 선택하세요.');
 if(!Number.isInteger(draft.epochs)||draft.epochs<1||draft.epochs>(context.limits.max_epochs||30))throw new Error('Epoch는 서버가 지원하는 범위의 양의 정수여야 합니다.');
 if(!Number.isInteger(draft.seasonal_period_minutes)||draft.seasonal_period_minutes<1||draft.seasonal_period_minutes>4320)throw new Error('계절 기준선 주기는 1~4320분 이내의 정수여야 합니다.');
 let parameters:any;try{parameters=JSON.parse(draft.parameters_json);}catch{throw new Error('모델 설정은 올바른 JSON 객체로 입력하세요.');}if(!object(parameters)||Object.keys(parameters).some(key=>!draft.model_ids.includes(key)||!object(parameters[key]))||draft.parameters_json.length>4096)throw new Error('모델 설정은 선택한 모델 ID별 JSON 객체이며 4096자 이내여야 합니다.');
 const {parameters_json,...config}=draft;void parameters_json;
 return {...config,parameters,horizon_minutes:Math.max(...horizons),horizons_minutes:horizons,start:times[0],train_end:times[1],validation_end:times[2],end:times[3],alphas:alphas.sort((a,b)=>a-b),catalog_sha256:context.catalog_sha256,month:context.month||choice.month};
}
export function appliedMatchesDraft(applied:LabApplied|null,draft:LabDraft|null,context:LabContext|null){if(!applied||!draft||!context)return false;try{return JSON.stringify(applied)===JSON.stringify(applyLabDraft(draft,context));}catch{return false;}}

/** This isolated namespace must never inherit the operator's Authorization token. */
export async function predictionLabRequest(path:string,{token,body,signal,keepalive}:{token?:string;body?:unknown;signal?:AbortSignal;keepalive?:boolean}={}) {
 let metricsPath=false;
 if(body===undefined&&path.startsWith('/long-term-studies/')){
  const parsed=new URL(path,'http://prediction-lab.invalid');
  const allowed=new Set(['expected_report_sha256','scope','features','lookback_hours','target_mode','horizon_days','station_code','period','aggregation','limit','offset']);
  metricsPath=parsed.origin==='http://prediction-lab.invalid'&&/^\/long-term-studies\/long-study-[0-9a-f]{20}\/metrics$/.test(parsed.pathname)&&!parsed.hash&&sha256(parsed.searchParams.get('expected_report_sha256'))&&[...parsed.searchParams.keys()].every(key=>allowed.has(key)&&parsed.searchParams.getAll(key).length===1);
 }
 const allRead=body===undefined&&/^\/all-observations\/(?:context|campaigns(?:\/abench-[0-9a-f]{24})?)$/.test(path);
 const allCompare=body!==undefined&&/^\/sessions\/plab-[0-9a-f]{32}\/all-observations\/abench-[0-9a-f]{24}\/channels\/channel-[0-9a-f]{20}\/compare$/.test(path);
 const fusionRead=body===undefined&&/^\/fusion\/(?:context|recovery|reconciliation|campaigns(?:\/fusion-[0-9a-f]{24}(?:\/(?:reliability|contrasts))?)?)$/.test(path);
 const fusionCompare=body!==undefined&&/^\/sessions\/plab-[0-9a-f]{32}\/fusion\/fusion-[0-9a-f]{24}\/compare$/.test(path);
 const closeSession=body!==undefined&&/^\/sessions\/plab-[0-9a-f]{32}\/close$/.test(path);
 const expansionRead=body===undefined&&/^\/fusion-expansion\/(?:context|expansions(?:\/fexp-[0-9a-f]{24})?|campaigns\/fusion-[0-9a-f]{24}(?:\/reliability)?)$/.test(path);
 let expansionCaseRead=false;
 if(body===undefined&&path.startsWith('/fusion-expansion/expansions/')){
  const parsed=new URL(path,'http://prediction-lab.invalid'),ids=parsed.searchParams.get('case_ids');
  const selected=ids?.split(',')||[];
  expansionCaseRead=parsed.origin==='http://prediction-lab.invalid'&&/^\/fusion-expansion\/expansions\/fexp-[0-9a-f]{24}$/.test(parsed.pathname)&&!parsed.hash&&[...parsed.searchParams.keys()].length===1&&parsed.searchParams.getAll('case_ids').length===1&&selected.length>=1&&selected.length<=50&&new Set(selected).size===selected.length&&selected.every(id=>/^fcase-[0-9a-f]{24}$/.test(id));
 }
 const expansionCompare=body!==undefined&&/^\/sessions\/plab-[0-9a-f]{32}\/fusion-expansion\/fusion-[0-9a-f]{24}\/compare$/.test(path);
 if(!/^\/(history|context(?:\?month=20\d{2}-(?:0[1-9]|1[0-2]))?|studies(?:\/study-[0-9a-f]{20})?|sessions(?:\/[A-Za-z0-9_-]+(?:\/(?:runs(?:\/[A-Za-z0-9_-]+(?:\/(?:deploy|predict|compare|rollback|anomaly))?)?|studies\/study-[0-9a-f]{20}\/compare))?)?)$/.test(path)&&!/^\/(?:long-term-studies(?:\/long-study-[0-9a-f]{20})?|sessions\/[A-Za-z0-9_-]+\/long-term-studies\/long-study-[0-9a-f]{20}\/compare)$/.test(path)&&!metricsPath&&!allRead&&!allCompare&&!fusionRead&&!fusionCompare&&!closeSession&&!expansionRead&&!expansionCompare&&!expansionCaseRead)throw new Error('예측 실험실 요청 경로가 올바르지 않습니다.');
 if(closeSession&&!token)throw new Error('비교 세션 종료에는 해당 세션 인증이 필요합니다.');
 const headers=new Headers({Accept:'application/json'});if(body!==undefined)headers.set('Content-Type','application/json');if(token)headers.set('X-Prediction-Lab-Token',token);
 const response=await fetch(API_BASE_URL+'/prediction-lab'+path,{method:body===undefined?'GET':'POST',headers,body:body===undefined?undefined:JSON.stringify(body),credentials:'omit',cache:'no-store',redirect:'error',referrerPolicy:'no-referrer',signal,keepalive});
 const result=await response.json().catch(()=>null);if(!response.ok){const detail=result?.detail;throw new Error((typeof detail==='string'?detail:detail?.code||result?.error?.code||`HTTP ${response.status}`)+' · 실험실 요청 실패');}return result;
}
export function downloadLab(filename:string,body:string,type:string){const url=URL.createObjectURL(new Blob([body],{type}));const link=document.createElement('a');link.href=url;link.download=filename;link.click();URL.revokeObjectURL(url);}
export function labCSV(rows:LabCompare['rows']) {
 const width=Math.max(0,...rows.map(row=>row.actual.length));const header=['pair_id','origin_time_native','target_time_native','horizon_minutes','actual_available',...Array.from({length:width},(_,index)=>['actual_'+index,'persistence_'+index,'prediction_'+index,'error_prediction_minus_actual_'+index]).flat()];
 const escape=(value:unknown)=>'"'+String(value??'').replaceAll('"','""')+'"';
 return [header,...rows.map(row=>[row.pair_id,row.origin_time,row.target_time,row.horizon_minutes,row.actual_available??true,...Array.from({length:width},(_,index)=>[row.actual[index],row.persistence[index],row.prediction[index],typeof row.actual[index]==='number'?row.prediction[index]-Number(row.actual[index]):null]).flat()])].map(row=>row.map(escape).join(',')).join('\r\n');
}
