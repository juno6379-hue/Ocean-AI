import {nativeLiteral,sha256,validLabMarkers,validNative} from './predictionLab';

export type StudyMetric={mae:number;rmse:number;bias:number;r2:number|null;skill_vs_persistence?:number|null;skill_vs_seasonal_naive?:number|null;[key:string]:any};
export type StudyCandidate={model_id:string;family:string;parameters:any;training_summary:any;artifact_sha256:string;[key:string]:any};
export type StudyCohort={cohort_id:string;station:string;month:string;season?:string;status:string;dataset_sha256:string;split_counts:Record<string,number>;candidates?:StudyCandidate[];[key:string]:any};
export type StudyDetail={schema_version:string;study_id:string;status:string;plan_sha256:string;protocol:any;training_options:any;cohorts:StudyCohort[];model_specifications:any[];completed_cohorts:number;total_cohorts:number;report?:any;selector?:any;report_sha256?:string;[key:string]:any};
export type StudyComparison={study_id:string;report_sha256:string;cohort_id:string;horizon_minutes:number;total_rows:number;returned_rows:number;clock_basis:string;unit:null;rows:{pair_id:string;origin_time:string;target_time:string;actual:number;persistence:number;seasonal:number;predictions:Record<string,number>}[];[key:string]:any};
export const studyFamilies=['Persistence','SeasonalNaive','Ridge','LSTM','iTransformer','LOCAL_VALIDATION_POLICY'];
export const familyLabel=(family:string)=>({Persistence:'Persistence · 유지 기준선',SeasonalNaive:'SeasonalNaive · 계절 기준선',Ridge:'Ridge',LSTM:'LSTM',iTransformer:'iTransformer',LOCAL_VALIDATION_POLICY:'사전 고정 Local Validation 정책'}[family]||family);
export const studyStatusLabel=(status:string)=>({PLANNED:'계획 동결',RUNNING:'실제 학습·평가 중',SUCCEEDED:'독립 평가 완료',FAILED:'실패',INVALID:'검증 오류',PENDING:'학습 대기',TRAINED:'훈련·Validation 완료'}[status]||status);
export const seasonLabel=(season:string)=>({WINTER:'겨울',SPRING:'봄',SUMMER:'여름',AUTUMN:'가을'}[season]||season);
export const stationLabel=(station:string)=>({DT_0001:'인천',DT_0013:'울릉도',DT_0014:'통영'}[station]||station);
export const monthSeason=(month:string)=>({'01':'WINTER','04':'SPRING','07':'SUMMER','10':'AUTUMN'}[month.slice(-2)]||'');
export const studyId=(value:any)=>typeof value==='string'&&/^study-[a-f0-9]{20}$/.test(value);
const object=(value:any)=>Boolean(value)&&typeof value==='object'&&!Array.isArray(value);
const finite=(value:any)=>typeof value==='number'&&Number.isFinite(value);
const count=(value:any)=>Number.isInteger(value)&&value>=0;
const metric=(value:any)=>object(value)&&['mae','rmse','bias'].every(key=>finite(value[key]))&&(value.r2===null||finite(value.r2));
const noCapability=(value:any)=>!['lab_id','lab_token','token','token_sha256','cache_root','source_files','raw_arrays'].some(key=>key in value);

export function readStudyList(value:any){
 if(!object(value)||value.schema_version!=='seasonal-forecast-study-1'||!validLabMarkers(value.markers)||!Array.isArray(value.studies)||value.studies.length>20||!noCapability(value)||value.studies.some((row:any)=>!object(row)||!studyId(row.study_id)||!['PLANNED','RUNNING','SUCCEEDED','FAILED','INVALID'].includes(row.status)||!noCapability(row)))throw new Error('연구 목록의 읽기 전용 계약을 확인하지 못했습니다.');
 return value.studies as any[];
}

export function readStudyDetail(value:any,expectedId:string):StudyDetail {
 if(!object(value)||value.schema_version!=='seasonal-forecast-study-1'||value.study_id!==expectedId||!studyId(value.study_id)||!sha256(value.plan_sha256)||!validLabMarkers(value.markers)||value.source!=='ACTUAL'||!noCapability(value)||!['PLANNED','RUNNING','SUCCEEDED','FAILED'].includes(value.status)||!object(value.protocol)||!Array.isArray(value.cohorts)||value.total_cohorts!==12||value.cohorts.length!==12||!count(value.completed_cohorts)||value.completed_cohorts>12)throw new Error('연구 ID·진행 상태·실제 원천 범위가 일치하지 않습니다.');
 const p=value.protocol,horizons=p.horizons_minutes;
 if(!Array.isArray(horizons)||!horizons.length||horizons.some((h:any,index:number)=>!Number.isInteger(h)||h<1||h>4320||(index>0&&h<=horizons[index-1]))||!Array.isArray(p.seeds)||p.seeds.length!==1||!Number.isInteger(p.seeds[0])||p.min_neural_epochs<15||p.max_neural_epochs>300||p.max_neural_epochs<p.min_neural_epochs||p.kind!=='TIDE'||p.native_cadence_seconds!==60||!Array.isArray(value.model_specifications)||value.model_specifications.length!==7)throw new Error('고정 지평·단일 seed·신경망 훈련 계획을 확인하지 못했습니다.');
 const modelMap=new Map<string,any>(value.model_specifications.map((spec:any)=>[spec.model_id,spec]));
 if(modelMap.size!==7||!['Persistence','SeasonalNaive','LSTM','iTransformer'].every(id=>modelMap.has(id))||value.model_specifications.filter((spec:any)=>spec.family==='Ridge').length!==3)throw new Error('사전 고정한 기준선·Ridge·LSTM·iTransformer 후보가 아닙니다.');
 const ids=new Set<string>();
 for(const cohort of value.cohorts){if(!object(cohort)||typeof cohort.cohort_id!=='string'||ids.has(cohort.cohort_id)||cohort.cohort_id!==cohort.station+'-'+cohort.month||!p.allowed_months?.includes(cohort.month)||!sha256(cohort.dataset_sha256)||!['PENDING','TRAINED','SUCCEEDED','FAILED'].includes(cohort.status)||!object(cohort.split_counts)||!['TRAIN','VALIDATION','TEST'].every(split=>count(cohort.split_counts[split])))throw new Error('관측소·계절·고정 데이터셋 조합을 확인하지 못했습니다.');ids.add(cohort.cohort_id);
  if(cohort.candidates){if(!Array.isArray(cohort.candidates)||cohort.candidates.some((candidate:any)=>!modelMap.has(candidate.model_id)||candidate.family!==modelMap.get(candidate.model_id).family||!sha256(candidate.artifact_sha256)||!object(candidate.training_summary)))throw new Error('cohort 학습 모델과 검증본이 다릅니다.');
   for(const candidate of cohort.candidates){const summary=candidate.training_summary;if(!Array.isArray(summary.history)||summary.history.some((point:any,index:number)=>!Number.isInteger(point.epoch)||point.epoch<1||(index>0&&point.epoch<=summary.history[index-1].epoch)||!finite(point.train_loss)||!(point.validation_loss===null||finite(point.validation_loss))))throw new Error('학습 곡선에 검증되지 않은 epoch·loss가 포함되었습니다.');
    if(['LSTM','iTransformer'].includes(candidate.family)&&(summary.test_used_for_training!==false||summary.actual_epochs!==summary.history.length||summary.actual_epochs>p.max_neural_epochs))throw new Error('신경망 훈련 근거·TEST 분리가 올바르지 않습니다.');
   }
  }
 }
 if(value.status==='SUCCEEDED'){
  const report=value.report,selector=value.selector;
  if(value.completed_cohorts!==12||!sha256(value.report_sha256)||!sha256(value.selector_sha256)||!object(report)||!object(selector)||report.schema_version!=='forecast-study-evaluation-1-report'||selector.schema_version!=='forecast-study-evaluation-1-selector'||report.test_winner_reselected!==false||report.production_approved!==false||report.operational_writes!==0||selector.test_outcomes_used!==false||selector.global_historical_deployment_champion!==null||!sha256(report.report_sha256)||!sha256(selector.selector_sha256)||report.selector_sha256!==selector.selector_sha256||report.protocol_sha256!==selector.protocol_sha256||!Array.isArray(report.macro_per_horizon)||!Array.isArray(report.cohort_metrics)||!Array.isArray(selector.selectors))throw new Error('독립 TEST 보고서와 사전 고정 Validation selector를 연결하지 못했습니다.');
  for(const row of report.macro_per_horizon)if(!horizons.includes(row.horizon_minutes)||!studyFamilies.includes(row.family)||!metric(row.macro)||!metric(row.micro)||row.cohort_count!==12)throw new Error('전체 cohort Macro·Micro 집계 범위가 다릅니다.');
  const selectors=new Map(selector.selectors.map((row:any)=>[row.cohort_id+'|'+row.horizon_minutes,row]));
  if(selectors.size!==12*horizons.length||report.cohort_metrics.length!==12*horizons.length)throw new Error('cohort·지평별 고정 평가 셀이 누락되었습니다.');
  for(const row of report.cohort_metrics){const selection:any=selectors.get(row.cohort_id+'|'+row.horizon_minutes);if(!ids.has(row.cohort_id)||!horizons.includes(row.horizon_minutes)||row.seed!==p.seeds[0]||!selection||selection.seed!==row.seed||selection.selection_scope!=='SAME_COHORT_LOCAL_VALIDATION_ONLY'||row.selected_local_policy?.model_id!==selection.selected_model_id||row.selected_local_policy?.family!==selection.selected_family||!metric(row.selected_local_policy?.metrics)||row.selected_local_policy?.selection_split!=='SAME_COHORT_VALIDATION_ONLY'||!Array.isArray(row.families)||row.families.length!==5)throw new Error('로컬 Validation 선정과 TEST 평가가 혼합되거나 누락되었습니다.');
   for(const family of row.families)if(!modelMap.has(family.chosen_model_id)||modelMap.get(family.chosen_model_id).family!==family.family||family.selection_split!=='SAME_COHORT_VALIDATION_ONLY'||!selection.family_choices?.some((choice:any)=>choice.family===family.family&&choice.chosen_model_id===family.chosen_model_id)||!metric(family.metrics))throw new Error('모델별 고정 Validation 선택 근거가 일치하지 않습니다.');
  }
 }
 return value as StudyDetail;
}

export function localStudyCell(study:StudyDetail,cohort:string,horizon:number){return study.report?.cohort_metrics?.find((row:any)=>row.cohort_id===cohort&&row.horizon_minutes===horizon&&row.seed===study.protocol.seeds[0]);}
export function selectedStudyModels(study:StudyDetail,cohort:string,horizon:number){const cell=localStudyCell(study,cohort,horizon);return ['Ridge','LSTM','iTransformer'].map(family=>({family,model_id:cell?.families.find((row:any)=>row.family===family)?.chosen_model_id||''}));}
export function trainingAssessment(summary:any){
 if(!summary||!Number.isInteger(summary.actual_epochs))return {state:'PENDING',label:'학습 대기',tone:'slate'};
 if(summary.stop_reason==='BUDGET_STOP')return {state:'BUDGET_STOP',label:'예산 중단 · 충분 학습 미확인',tone:'rose'};
 if(summary.stop_reason==='MAX_EPOCHS')return {state:'MAX_EPOCHS',label:'상한 도달 · 미수렴',tone:'amber'};
 if(summary.stop_reason==='VALIDATION_PATIENCE'&&summary.converged===true&&summary.sufficient_training===true&&summary.minimum_epochs_reached===true)return {state:'PLATEAU',label:'Validation plateau 확인',tone:'emerald'};
 return {state:'UNCONFIRMED',label:'훈련 완료 · 수렴 근거 확인 필요',tone:'amber'};
}

export function readStudyComparison(value:any,study:StudyDetail,cohort:string,horizon:number):StudyComparison {
 if(!object(value)||value.schema_version!=='seasonal-forecast-study-1'||!validLabMarkers(value.markers)||!noCapability(value)||study.status!=='SUCCEEDED'||value.study_id!==study.study_id||value.report_sha256!==study.report_sha256||value.cohort_id!==cohort||value.horizon_minutes!==horizon||!Array.isArray(value.rows)||value.rows.length>2000||value.returned_rows!==value.rows.length||!count(value.total_rows)||value.total_rows<value.rows.length||value.unit!==null||value.clock_basis!=='NATIVE_SOURCE_CLOCK_UNVERIFIED_TIMEZONE')throw new Error('실측 비교의 연구·cohort·지평·보고서가 선택 조건과 다릅니다.');
 const ids=new Set(),models=study.model_specifications.map(spec=>spec.model_id).sort();
 const context=study.selector.contexts.find((row:any)=>row.cohort_id===cohort&&row.seed===study.protocol.seeds[0]),bounds=context?.split_boundaries;
 if(!bounds)throw new Error('고정 TEST 시간창 근거가 없습니다.');
 for(const row of value.rows){if(!object(row)||typeof row.pair_id!=='string'||ids.has(row.pair_id)||!validNative(row.origin_time)||!validNative(row.target_time)||!finite(row.actual)||!finite(row.persistence)||!finite(row.seasonal)||!object(row.predictions)||JSON.stringify(Object.keys(row.predictions).sort())!==JSON.stringify(models)||Object.values(row.predictions).some(point=>!finite(point))||row.predictions.Persistence!==row.persistence||row.predictions.SeasonalNaive!==row.seasonal)throw new Error('같은 목표시각의 실제값·모델 예측·기준선을 확인하지 못했습니다.');
  const elapsed=(Date.parse(nativeLiteral(row.target_time).replace(' ','T')+'Z')-Date.parse(nativeLiteral(row.origin_time).replace(' ','T')+'Z'))/60000;
  if(Math.abs(elapsed-horizon)>1e-6||nativeLiteral(row.origin_time)<nativeLiteral(bounds.validation_end)||nativeLiteral(row.target_time)>=nativeLiteral(bounds.end))throw new Error('지평이나 독립 TEST 시간창 밖의 비교 행입니다.');ids.add(row.pair_id);
 }
 return value as StudyComparison;
}
export function studyComparisonCSV(packet:StudyComparison){const ids=Object.keys(packet.rows[0]?.predictions||{});const quote=(value:any)=>'"'+String(value??'').replaceAll('"','""')+'"';return [['origin_time_native','target_time_native','horizon_minutes','actual_raw',...ids.flatMap(id=>[id+'_prediction',id+'_prediction_minus_actual'])],...packet.rows.map(row=>[row.origin_time,row.target_time,packet.horizon_minutes,row.actual,...ids.flatMap(id=>[row.predictions[id],row.predictions[id]-row.actual])])].map(row=>row.map(quote).join(',')).join('\r\n');}
