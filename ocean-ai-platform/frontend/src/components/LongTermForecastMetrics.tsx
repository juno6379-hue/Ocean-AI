import {useEffect,useRef,useState} from 'react';
import {ChartColumn,Download,ShieldCheck} from 'lucide-react';
import {OceanEmptyState,OceanPanel} from './OceanWorkspace';
import {downloadLab,predictionLabRequest,sha256} from '../data/predictionLab';
import {longTermMetricsCSV,readLongTermMetrics} from '../data/longTermForecast';

const n=(value:any)=>typeof value==='number'&&Number.isFinite(value)?value.toLocaleString('ko-KR',{maximumSignificantDigits:6}):'—';
export default function LongTermForecastMetrics({study,context}:{study:any;context:any}){
 const [aggregation,setAggregation]=useState('STATION'),[period,setPeriod]=useState(''),[packet,setPacket]=useState<any>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const querySnapshot=useRef<any>(null);querySnapshot.current={study,context,aggregation,period};
 const key=JSON.stringify({id:study.study_id,report:study.report_sha256,ready:study.test_evaluated,context,aggregation,period});
 useEffect(()=>{
  const {study,context,aggregation,period}=querySnapshot.current;
  const controller=new AbortController();setPacket(null);setError('');setBusy(false);
  if(!study.test_evaluated||!context||context.split!=='TEST')return;
  if(!sha256(study.report_sha256)){setError('독립 평가 보고서의 검증본이 없습니다.');return;}
  const query={scope:context.scope,features:context.features,lookback_hours:context.lookback_hours,target_mode:context.target_mode,horizon_days:context.horizon_days,aggregation,station_code:aggregation==='STATION'?context.station_code:null,period:period||null};
  const search=new URLSearchParams({expected_report_sha256:study.report_sha256,limit:'200',offset:'0'});
  Object.entries(query).forEach(([k,v])=>{if(v!==null)search.set(k,String(v));});setBusy(true);
  predictionLabRequest('/long-term-studies/'+study.study_id+'/metrics?'+search,{signal:controller.signal}).then(value=>{if(!controller.signal.aborted)setPacket(readLongTermMetrics(value,study,query));}).catch(reason=>{if(!controller.signal.aborted)setError(reason instanceof Error?reason.message:'독립 TEST 지표를 조회하지 못했습니다.');}).finally(()=>{if(!controller.signal.aborted)setBusy(false);});
  return()=>controller.abort();
 },[key]);
 const visibleRows=packet?.rows.filter((row:any)=>!Array.isArray(context?.experiment_keys)||context.experiment_keys.includes(row.experiment_key));
 const shown=packet?{...packet,rows:visibleRows,source_returned_rows:packet.returned_rows,returned_rows:visibleRows.length,displayed_model_filter:context?.experiment_keys??null}:null;
 return <OceanPanel title="독립 TEST · 전체 Macro와 관측소·월별 성능" icon={<ChartColumn/>} action={packet&&<div className="fst-inline"><button onClick={()=>downloadLab(`long-term-test-metrics-${study.study_id}.csv`,'\ufeff'+longTermMetricsCSV(shown),'text/csv;charset=utf-8')}><Download size={12}/>지표 CSV</button><button onClick={()=>downloadLab(`long-term-test-metrics-${study.study_id}.json`,JSON.stringify(shown,null,2),'application/json')}>JSON</button></div>}>
 {!study.test_evaluated?<OceanEmptyState><ShieldCheck size={18}/> 전체 학습·Validation 선정 후 독립 TEST를 평가하면 전체 Macro와 관측소·월·예측시간별 지표를 제공합니다. 현재는 TEST 점수·순위를 표시하지 않습니다.</OceanEmptyState>:!context||context.split!=='TEST'?<OceanEmptyState>위 그래프의 평가 구간을 TEST로 선택하면 같은 관측소·입력·Lookback·예측시간의 독립 평가 표를 확인할 수 있습니다.</OceanEmptyState>:<>
 <div className="fst-inline"><label>집계<select aria-label="장기 TEST 집계" value={aggregation} onChange={e=>setAggregation(e.target.value)}><option value="STATION">선택 관측소 코드</option><option value="MACRO">전체 Macro · 코드 동등 가중</option><option value="MICRO">전체 Micro · 표본 풀링</option></select></label><label>목표시각 기준 월<select aria-label="장기 TEST 월" value={period} onChange={e=>setPeriod(e.target.value)}><option value="">전체 기간</option>{(packet?.available_months||[]).map((m:string)=><option key={m}>{m}</option>)}{period&&!packet?.available_months?.includes(period)&&<option value={period}>{period}</option>}</select></label></div>
 <p className="fst-note">그래프에서 선택한 독립/통합·Feature·Lookback·7/14/30일 조건을 공유합니다. 아래 표는 선택한 월의 상세 지표입니다. Macro는 원천 코드 동등 가중이며 물리적으로 독립된 관측소 수를 뜻하지 않습니다.</p>
 {busy&&<p role="status" className="fst-loading">동결된 TEST 보고서의 지표를 조회하고 있습니다…</p>}{error&&<p role="alert" className="fst-error">{error}</p>}
 {shown&&shown.rows.length>0&&<div className="ocean-table-scroll"><table className="ocean-table"><thead><tr><th>모델 · 설정</th><th>MAE</th><th>RMSE</th><th>Bias</th><th>R²</th><th>Skill / Persistence</th><th>표본 / 원천 코드</th><th>Validation 선정</th></tr></thead><tbody>{shown.rows.map((r:any)=><tr key={r.experiment_key+'|'+(r.seed??'')+'|'+(r.period??'')}><td>{r.family}<small>{r.config_id}</small>{r.is_reference&&<small>공통 기준선 · 재학습 중복 없음</small>}</td><td>{n(r.mae)}</td><td>{n(r.rmse)}</td><td>{n(r.bias)}</td><td title={r.r2_reason||''}>{n(r.r2)}</td><td>{n(r.skill_vs_persistence)}</td><td>{n(r.samples)} / {n(r.station_count)}</td><td>{r.validation_selected_policy?'정책 선정':r.validation_selected_configuration?'계열 설정 선정':'고정 비교 후보'}</td></tr>)}</tbody></table></div>}
 {shown&&!shown.rows.length&&<OceanEmptyState>선택한 월·조건·모델의 공통 TEST 지표가 없습니다. 점수를 0으로 대체하지 않습니다.</OceanEmptyState>}
 </>}
 </OceanPanel>;
}
