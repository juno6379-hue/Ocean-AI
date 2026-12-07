export type ForecastRequest={station_id:string;horizon_hours:number;as_of_utc?:string};
export type ForecastPoint={timestamp_utc:string;predicted_at_utc?:string|null;predicted_value:number;horizon_hour:number};
export type ForecastReference={station_id:string;model_version:string;method:'PERSISTENCE_BASELINE';trained_model:false;status:'BASELINE';approval_required:true;predictions:ForecastPoint[];as_of_utc?:string|null;source_observation?:{observation_id?:string;value_standard:number;standard_unit:string|null;observed_at_utc:string|null;stored_standard_timestamp?:string;clock_basis:string;source_item_code?:string|null;source_system?:string|null;final_qc_approved:false}};
const explicit=(value:unknown)=>typeof value==='string'&&/(Z|[+-]\d\d:\d\d)$/.test(value)&&Number.isFinite(Date.parse(value));
export function forecastReference(value:any,request:ForecastRequest):ForecastReference {
 if(!value||value.station_id!==request.station_id||value.method!=='PERSISTENCE_BASELINE'||value.trained_model!==false||value.status!=='BASELINE'||value.approval_required!==true||value.data_mode!=='ACTUAL'||value.simulated_included!==false||!Array.isArray(value.predictions)||value.predictions.length!==request.horizon_hours)throw new Error('기준선 응답의 실제 원천·관측소·방식·예측 범위가 요청과 다릅니다.');
 if(!value.predictions.every((point:any,index:number)=>point&&point.horizon_hour===index+1&&typeof point.predicted_value==='number'&&Number.isFinite(point.predicted_value)&&typeof point.timestamp_utc==='string'&&point.timestamp_utc))throw new Error('유효하지 않은 예측 행이 있습니다.');
 const source=value.source_observation;
 if(!source||source.clock_basis!=='MATCHED_RAW_UTC'||typeof source.source_system!=='string'||!source.source_system.trim()||/SIMULATED|DEMO|SAMPLE/i.test(source.source_system))throw new Error('기준선의 실제 원문 UTC 연결을 확인할 수 없습니다.');
 if(source&&(typeof source.value_standard!=='number'||!Number.isFinite(source.value_standard)||source.final_qc_approved!==false||value.predictions.some((point:any)=>point.predicted_value!==source.value_standard)))throw new Error('기준 관측과 유지 예측값의 연결이 일치하지 않습니다.');
 if(source?.clock_basis==='MATCHED_RAW_UTC'){
  if(!explicit(source.observed_at_utc)||value.predictions.some((point:any)=>!explicit(point.predicted_at_utc)||Date.parse(point.predicted_at_utc)!==Date.parse(source.observed_at_utc)+point.horizon_hour*3600000))throw new Error('기준 관측과 시간별 예측의 UTC 연결이 일치하지 않습니다.');
 }
 if(request.as_of_utc){
  if(!explicit(request.as_of_utc)||!explicit(value.as_of_utc)||Date.parse(value.as_of_utc)!==Date.parse(request.as_of_utc)||source?.clock_basis!=='MATCHED_RAW_UTC'||!explicit(source.observed_at_utc)||Date.parse(source.observed_at_utc)>Date.parse(request.as_of_utc))throw new Error('UTC 기준시각과 원시 관측 시계의 연결을 확인할 수 없습니다.');
 }
 return value;
}
