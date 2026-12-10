import {useEffect,useRef,useState} from 'react';
import {Link,useSearchParams} from 'react-router-dom';
import {Waves,Play,ShieldCheck,Database,Clock3,Download} from 'lucide-react';
import {API_BASE_URL,apiClient} from '../api/client';
import {OceanPageHeader,OceanPanel,OceanEmptyState,OceanStatCard} from '../components/OceanWorkspace';
import {observationContext} from '../data/observationPeriod';
import {forecastReference,type ForecastReference} from '../data/forecastReference';
import '../styles/mlopsLakeSupport.css';
import PredictionLabWorkspace from '../components/PredictionLabWorkspace';
import ForecastStudyWorkspace from '../components/ForecastStudyWorkspace';
import LongTermForecastWorkspace from '../components/LongTermForecastWorkspace';
import AllObservationModelWorkspace from '../components/AllObservationModelWorkspace';
import FusionModelWorkspace from '../components/FusionModelWorkspace';
import FusionExpansionWorkspace from '../components/FusionExpansionWorkspace';
import ForecastingHub from '../components/forecasting/ForecastingHub';

export default function Forecasting(){
 const [search]=useSearchParams();
 if(search.has('view')||!search.has('workspace')&&!['source','station','item'].some(key=>search.has(key)))return <ForecastingHub/>;
 // Preserve existing observation-scoped bookmarks and their atomic cutoff.
 const workspace=search.get('workspace')||(['source','station','item'].some(key=>search.has(key))?'lab':'fusion-expansion');
 return workspace==='fusion-expansion'?<FusionExpansionWorkspace/>:workspace==='fusion'?<FusionModelWorkspace/>:workspace==='all-observations'?<AllObservationModelWorkspace/>:workspace==='long-term'?<LongTermForecastWorkspace/>:workspace==='seasonal'?<ForecastStudyWorkspace/>:<PredictionLabWorkspace/>;
}

/** Existing raw-linked tide diagnostic retained for its API regression checks. */
export function LegacyTideBaseline(){
 const [search,setSearch]=useSearchParams(),context=observationContext(search);
 const station=search.get('station')||'DT_0001';
 const [horizon,setHorizon]=useState(72),[cutoff,setCutoff]=useState(''),[allowLatest,setAllowLatest]=useState(false),[stations,setStations]=useState<any[]>([]),[stationError,setStationError]=useState('');
 const nativeContext=(search.get('as_of_day')||'')+' '+(search.get('as_of_time')||''),hasNativeContext=Boolean(nativeContext.trim());
 const [result,setResult]=useState<ForecastReference|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const request=useRef<AbortController|null>(null),requestNumber=useRef(0);
 useEffect(()=>{const controller=new AbortController();apiClient.get(`${API_BASE_URL}/stations`,{params:{limit:1000},signal:controller.signal}).then(response=>{if(!controller.signal.aborted)setStations(Array.isArray(response.data)?response.data:[]);}).catch(()=>{if(!controller.signal.aborted)setStationError('관측소 기준정보를 조회하지 못했습니다. 선택된 코드로 요청할 수 있습니다.');});return()=>controller.abort();},[]);
 useEffect(()=>{request.current?.abort();requestNumber.current++;setResult(null);setError('');setBusy(false);},[station,horizon,cutoff,allowLatest,nativeContext]);
 useEffect(()=>{setAllowLatest(false);setCutoff('');},[nativeContext]);
 useEffect(()=>()=>request.current?.abort(),[]);
 const run=async()=>{
  if(busy)return;
  if(!station||!Number.isInteger(horizon)||horizon<1||horizon>168){setError('관측소와 1~168시간 범위를 확인하세요.');return;}
  if(hasNativeContext&&!cutoff&&!allowLatest){setError('전달된 원천 기준시각이 있습니다. UTC 기준시각을 선택하거나 최신 등록 관측 사용을 명시적으로 선택하세요.');return;}
  const utc=cutoff?new Date(cutoff+'Z'):null;
  if(utc&&!Number.isFinite(utc.getTime())){setError('유효한 UTC 기준시각을 선택하세요.');return;}
  const body={station_id:station,horizon_hours:horizon,...(utc?{as_of_utc:utc.toISOString()}:{})};
  const controller=new AbortController();request.current=controller;const number=++requestNumber.current;setBusy(true);setError('');setResult(null);
  try{const response=await apiClient.post(`${API_BASE_URL}/forecasting/baseline`,body,{signal:controller.signal});if(number!==requestNumber.current||controller.signal.aborted)return;setResult(forecastReference(response.data,body));}
  catch(reason){if(number!==requestNumber.current||controller.signal.aborted)return;setError(reason instanceof Error&&reason.message.startsWith('기준')?reason.message:'기준선을 실행하지 못했습니다. 해당 관측소의 표준 조위·원시 UTC 연결과 서버 응답을 확인하세요.');}
  finally{if(number===requestNumber.current&&!controller.signal.aborted)setBusy(false);}
 };
 const source=result?.source_observation,unit=source?.standard_unit||'단위 미확인';
 const values=result?.predictions.map(point=>point.predicted_value)||[],anchor=source?.value_standard;
 const min=values.length?Math.min(...values,anchor??values[0])-1:0,max=values.length?Math.max(...values,anchor??values[0])+1:1;
 const x=(hour:number)=>50+(hour/(horizon||1))*570,y=(value:number)=>190-(value-min)/(max-min)*150;
 const line=result?.predictions.map((point,index)=>(index?'L':'M')+x(point.horizon_hour).toFixed(2)+','+y(point.predicted_value).toFixed(2)).join(' ')||'';
 const exportResult=()=>{if(!result)return;const url=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download=`tide-baseline-${station}.json`;a.click();URL.revokeObjectURL(url);};
 const changeStation=(value:string)=>setSearch(previous=>{const next=new URLSearchParams(previous);next.set('station',value);return next;});
 return <div className="ocean-page forecasting-reference-page">
  <OceanPageHeader eyebrow="TIDE FORECAST · BASELINE" title="조위 예측 · 기준선" description="마지막 등록 관측값을 유지하는 기준선과 그 입력 근거를 확인합니다." assistant={{title:'기준 관측부터 확인하세요',text:'학습된 AI 예측, 검토 승인과 기준선 결과를 구분합니다.',href:'/mlops'+(context.size?'?'+context:'')}} actions={<Link to={'/operations-support'+(context.size?'?'+context:'')}>운영 지원 센터 →</Link>}/>
  <OceanPanel title="기준선 실행 조건" icon={<Waves/>}><div className="forecast-controls"><label>관측소<select aria-label="조위 예측 관측소" value={station} onChange={event=>changeStation(event.target.value)}>{!stations.some(row=>row.station_id===station)&&<option value={station}>{station}</option>}{stations.map(row=><option key={row.station_id} value={row.station_id}>{row.station_name||row.station_id} ({row.station_id})</option>)}</select></label><label>예측 시간<input aria-label="조위 예측 시간" type="number" min="1" max="168" value={horizon} onChange={event=>setHorizon(Number(event.target.value))}/></label><label>기준시각 (UTC)<input aria-label="조위 예측 UTC 기준시각" type="datetime-local" value={cutoff} onChange={event=>{setCutoff(event.target.value);if(event.target.value)setAllowLatest(false);}}/></label><button type="button" disabled={busy||(hasNativeContext&&!cutoff&&!allowLatest)} onClick={()=>void run()}><Play size={14}/>{busy?'기준선 계산 중…':'기준선 실행'}</button></div>
   <p className="support-note">UTC 기준시각을 지정하면 원시 UTC와 연결된 관측 중 해당 시각까지의 최신값을 사용합니다. 미지정 시 최신 등록 표준 조위입니다. 다른 화면의 원천 local 시각·조회 월을 UTC cutoff로 추정하지 않습니다.</p>
   {hasNativeContext&&<><p className="support-note">전달된 관측 기준: {nativeContext} · 원천 시계. 같은 시각을 요청하려면 확인된 UTC 기준시각을 직접 선택해야 합니다. UTC 변환을 추정해 자동 대입하지 않습니다.</p><label className="forecast-latest-choice"><input aria-label="전달 시각 대신 최신 등록 표준관측 사용" type="checkbox" checked={allowLatest} onChange={event=>{setAllowLatest(event.target.checked);if(event.target.checked)setCutoff('');}}/> 전달 시각 대신 최신 등록 표준관측 사용 · 관측기간 필터 미적용</label></>}
   {stationError&&<p className="support-note">{stationError}</p>}{error&&<p role="alert" className="support-error">{error}</p>}
  </OceanPanel>
  <div className="ocean-kpi-grid forecast-kpis"><OceanStatCard label="실행 방식" value="유지 기준선" icon={<Waves/>} note="PERSISTENCE · 학습 모델 아님"/><OceanStatCard label="기준 관측값" value={typeof anchor==='number'?String(anchor):'—'} unit={source?.standard_unit||undefined} icon={<Database/>} tone="emerald" note={source?.observed_at_utc||'실행 후 입력 시각 확인'}/><OceanStatCard label="예측 행" value={result?result.predictions.length:'—'} unit="시간" icon={<Clock3/>} note="선택한 horizon의 출력"/><OceanStatCard label="승인 상태" value={result?'별도 검토':'실행 전'} icon={<ShieldCheck/>} tone="amber" note="기준선은 최종 QC·운영 승인이 아닙니다."/></div>
  <div className="forecast-reference-grid">
   <OceanPanel title="기준 관측과 유지 예측" icon={<Waves/>} action={result&&<button onClick={exportResult}><Download size={12}/> 결과 다운로드</button>}>
    {result?<><svg className="forecast-chart" viewBox="0 0 660 240" role="img" aria-label={`${station} 조위 persistence 기준선, ${horizon}시간, ${unit}`}><text x="10" y="16">표준 조위 ({unit})</text>{[0,.5,1].map(fraction=><g key={fraction}><line x1="50" x2="620" y1={40+fraction*150} y2={40+fraction*150} className="forecast-gridline"/><text x="43" y={44+fraction*150} textAnchor="end">{(max-(max-min)*fraction).toFixed(2)}</text></g>)}<path d={line} className="forecast-line"/>{typeof anchor==='number'&&<circle className="forecast-anchor" cx={x(0)} cy={y(anchor)} r="5"/>}{[0,.25,.5,.75,1].map(fraction=><text key={fraction} x={x(fraction*horizon)} y="215" textAnchor="middle">+{Math.round(fraction*horizon)}h</text>)}</svg><p className="support-note">초록점: 기준 관측 · 파란 점선: 유지 기준선. 평가 정답이나 학습 예측 성능을 표시한 그래프가 아닙니다.</p></>:<OceanEmptyState>관측소와 조건을 선택해 실행하면 실제 입력에 연결된 기준선 그래프를 표시합니다.</OceanEmptyState>}
   </OceanPanel>
   <OceanPanel title="입력·판정 근거" icon={<ShieldCheck/>}>{result?<dl className="forecast-result-meta"><dt>관측소</dt><dd>{result.station_id}</dd><dt>기준 관측 ID</dt><dd>{source?.observation_id||'응답에 없음'}</dd><dt>기준 관측시각</dt><dd>{source?.observed_at_utc||source?.stored_standard_timestamp||'미확인'}</dd><dt>시계 근거</dt><dd>{source?.clock_basis==='MATCHED_RAW_UTC'?'원시 UTC 연결 확인':'표준 저장 시계 · UTC 연결 미확인'}</dd><dt>표준 단위</dt><dd>{unit}</dd><dt>입력 원천</dt><dd>{source?.source_system||'미확인'} · {source?.source_item_code||'미확인'}</dd><dt>학습 모델</dt><dd>아님 · {result.method}</dd><dt>최종 QC 승인</dt><dd>이 결과에서 확정하지 않음</dd></dl>:<OceanEmptyState>실행 결과에 실제 시각·단위가 없으면 미확인 상태를 유지합니다.</OceanEmptyState>}</OceanPanel>
  </div>
  {result&&<OceanPanel title="시간별 기준선 결과" icon={<Clock3/>} className="forecast-result-table"><div className="ocean-table-scroll forecast-table"><table className="ocean-table"><thead><tr><th>예측 지평</th><th>{source?.clock_basis==='MATCHED_RAW_UTC'?'출력 시각 (UTC)':'출력 저장 시각 · UTC 미확인'}</th><th>유지 기준값</th><th>단위</th></tr></thead><tbody>{result.predictions.map(point=><tr key={point.horizon_hour}><td>+{point.horizon_hour}시간</td><td>{point.predicted_at_utc||point.timestamp_utc}</td><td>{String(point.predicted_value)}</td><td>{unit}</td></tr>)}</tbody></table></div></OceanPanel>}
 </div>;
}
