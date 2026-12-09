import {useEffect,useMemo,useRef,useState} from 'react';
import {ChartLine,Download,Waves} from 'lucide-react';
import {OceanEmptyState,OceanPanel} from './OceanWorkspace';
import {StudyLineChart} from './ForecastStudyWorkspace';
import {downloadLab,nativeLiteral,predictionLabRequest} from '../data/predictionLab';
import {comparisonSessionOwner} from '../data/comparisonSession';
import {longTermComparisonCSV,readLongTermComparison,readLongTermStudy,longTermFamilies} from '../data/longTermForecast';

const colors:Record<string,string>={Persistence:'#8497b0',SeasonalNaive:'#3a9caa',Harmonic:'#b39037',Ridge:'#0879ff',HistGradientBoosting:'#7d9a15',XGBoost:'#ce6b38',LightGBM:'#33863c',LSTM:'#f2a119',GRU:'#c358b0',TCN:'#4355ba',PatchTST:'#21a6b5',iTransformer:'#9659ed'};
const n=(v:any)=>typeof v==='number'&&Number.isFinite(v)?v.toLocaleString('ko-KR',{maximumSignificantDigits:6}):'—';
export default function LongTermForecastComparison({study,onContextChange}:{study:any;onContextChange?:(value:any)=>void}){
 const [grain,setGrain]=useState<any>(null),[keys,setKeys]=useState<string[]>([]),[packet,setPacket]=useState<any>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const session=useRef<ReturnType<typeof comparisonSessionOwner>|null>(null),pending=useRef<AbortController|null>(null),requestNo=useRef(0),selectionContext=useRef(''),manualChoice=useRef(false),selectionSnapshot=useRef<any>(null);
 useEffect(()=>{const owned=comparisonSessionOwner();session.current=owned;return()=>{pending.current?.abort();session.current=null;void owned.dispose().catch(()=>{/* Server expiry bounds cleanup when the network is unavailable. */});};},[]);
 const views=useMemo(()=>study.comparison_views||[],[study.comparison_views]),view=grain?views.find((v:any)=>['split','station_code','scope','features','lookback_hours','target_mode','horizon_days'].every(k=>v[k]===grain[k])):null;
 const comparisonContext=useMemo(()=>grain?{...Object.fromEntries(['split','station_code','scope','features','lookback_hours','target_mode','horizon_days'].map(key=>[key,grain[key]])),experiment_keys:keys}:null,[grain,keys]);
 useEffect(()=>{onContextChange?.(comparisonContext);},[comparisonContext,onContextChange]);
 const contextKey=study.study_id+'|'+(view?.view_id||JSON.stringify(grain))+'|'+(view?.file_sha256||'');
 selectionSnapshot.current={view,grain,studyId:study.study_id};
 useEffect(()=>{if(!grain&&views.length){const first=views.find((v:any)=>v.station_code==='DT_0001'&&v.scope==='LOCAL'&&v.features==='UNIVARIATE'&&v.lookback_hours===6&&v.target_mode==='DIRECT'&&v.horizon_days===7&&v.split===(study.test_evaluated?'TEST':'VALIDATION'))||views[0];setGrain({...first});}},[grain,views,study.test_evaluated]);
 useEffect(()=>{
  const {view,grain,studyId}=selectionSnapshot.current;
  pending.current?.abort();requestNo.current++;
  setPacket((previous:any)=>previous?.view_id===view?.view_id&&previous?.file_sha256===view?.file_sha256?previous:null);
  setBusy(false);setError('');
  const logical=studyId+'|'+(view?.view_id||JSON.stringify(grain));
  if(selectionContext.current!==logical){manualChoice.current=false;selectionContext.current=logical;}
  const models=view?.models||[],defaults=longTermFamilies.map(family=>models.find((m:any)=>m.family===family&&(family!=='Ridge'||m.config_id==='Ridge-a1'))||models.find((m:any)=>m.family===family)).filter(Boolean).map((m:any)=>m.experiment_key);
  setKeys(previous=>manualChoice.current?previous.filter(key=>models.some((m:any)=>m.experiment_key===key)):defaults.slice(0,12));
 },[contextKey]);
 const choose=(key:string,value:any)=>setGrain((old:any)=>({...old,[key]:value}));
 const compare=async()=>{
  if(!view||!keys.length||busy)return;
  const controller=new AbortController();pending.current=controller;const serial=++requestNo.current;
  setBusy(true);setPacket(null);setError('');let snapshot=study,selected=view;const chosen=[...keys];
  const owner=session.current;if(!owner){setBusy(false);return;}
  try{
   for(let attempt=0;attempt<3;attempt++){
    const receipt=await owner.acquire(controller.signal);
    if(controller.signal.aborted||serial!==requestNo.current)return;
    try{
     const value=await predictionLabRequest(`/sessions/${receipt.lab_id}/long-term-studies/${study.study_id}/compare`,{token:receipt.lab_token,signal:controller.signal,body:{view_id:selected.view_id,expected_index_sha256:snapshot.comparison_index_sha256,expected_file_sha256:selected.file_sha256,experiment_keys:chosen,limit:2000,offset:0}});
     if(controller.signal.aborted||serial!==requestNo.current)return;
     setPacket(readLongTermComparison(value,snapshot,selected,chosen));return;
    }catch(reason){
     const message=reason instanceof Error?reason.message:'';
     if(attempt<2&&/LONG_STUDY_COMPARISON_(INDEX|FILE)_CHANGED/.test(message)){
      snapshot=readLongTermStudy(await predictionLabRequest('/long-term-studies/'+study.study_id,{signal:controller.signal}),study.study_id);
      selected=snapshot.comparison_views?.find((v:any)=>v.view_id===view.view_id);
      if(!selected||chosen.some(key=>!selected.models.some((m:any)=>m.experiment_key===key)))throw new Error('선택 조건의 모델 결과가 갱신되었습니다. 조건을 다시 확인하세요.');
      continue;
     }
     if(attempt<2&&/LAB_SESSION_EXPIRED/.test(message)){owner.forgetExpired();continue;}
     throw reason;
    }
   }
  }catch(reason){if(!controller.signal.aborted&&serial===requestNo.current)setError(reason instanceof Error?reason.message:'실측·모델 예측을 조회하지 못했습니다.');}
  finally{if(!controller.signal.aborted&&serial===requestNo.current)setBusy(false);}
 };
 const toggle=(key:string)=>{manualChoice.current=true;if(!keys.includes(key)&&keys.length>=12){setError('한 그래프에 최대 12개 설정을 비교할 수 있습니다.');return;}pending.current?.abort();requestNo.current++;setBusy(false);setPacket(null);setKeys(old=>old.includes(key)?old.filter(v=>v!==key):[...old,key]);};
 const lines=packet?.models.map((m:any)=>({key:m.experiment_key,label:m.family+' · '+(m.config_id||''),color:colors[m.family]||'#697a94',value:(r:any)=>r.predictions[m.experiment_key]}))||[];
 const x=(r:any)=>Date.parse(nativeLiteral(r.target_time).replace(' ','T')+'Z'),tick=(r:any)=>r.target_time.slice(0,10);
 return <OceanPanel title="모델별 실측 · 예측 · 잔차 비교" icon={<ChartLine/>} action={<div className="fst-inline"><button disabled={!view||!keys.length||busy} onClick={()=>void compare()}>{busy?'같은 시각의 실측 검증 중…':'선택 모델 실측 비교'}</button>{packet&&<><button onClick={()=>downloadLab(`long-term-${packet.station_code}-${packet.horizon_days}d.csv`,'\ufeff'+longTermComparisonCSV(packet),'text/csv;charset=utf-8')}><Download size={12}/>CSV</button><button onClick={()=>downloadLab(`long-term-${packet.station_code}-${packet.horizon_days}d.json`,JSON.stringify(packet,null,2),'application/json')}>JSON</button></>}</div>}>
 {!views.length?<OceanEmptyState>첫 모델의 실제 Validation 학습 결과가 저장되면 관측소·모델별 실측과 예측 곡선을 비교할 수 있습니다. TEST는 선정 동결 후 제공됩니다.</OceanEmptyState>:<><div className="fst-filters ltf-comparison-filters"><label>관측소<select aria-label="장기 그래프 관측소" value={grain?.station_code||''} onChange={e=>choose('station_code',e.target.value)}>{[...new Set<string>(views.map((v:any)=>v.station_code))].sort().map(v=><option key={v}>{v}</option>)}</select></label><label>학습 방식<select aria-label="장기 그래프 학습 방식" value={grain?.scope||'LOCAL'} onChange={e=>choose('scope',e.target.value)}><option value="LOCAL">관측소별 독립</option><option value="POOLED">다중 관측소 통합</option></select></label><label>입력 Feature<select aria-label="장기 그래프 입력" value={grain?.features||'UNIVARIATE'} onChange={e=>choose('features',e.target.value)}><option value="UNIVARIATE">조위 단변량</option><option value="MULTIVARIATE">조위·기압·풍속·풍향</option></select></label><label>Lookback<select aria-label="장기 그래프 Lookback" value={grain?.lookback_hours||6} onChange={e=>choose('lookback_hours',Number(e.target.value))}>{[6,12,24,48,72,168].map(v=><option key={v} value={v}>{v}시간</option>)}</select></label><label>예측 방식<select aria-label="장기 그래프 예측 방식" value={grain?.target_mode||'DIRECT'} onChange={e=>choose('target_mode',e.target.value)}><option value="DIRECT">직접 예측</option><option value="HARMONIC_RESIDUAL">Harmonic + AI 잔차</option></select></label><label>예측시간<select aria-label="장기 그래프 예측시간" value={grain?.horizon_days||7} onChange={e=>choose('horizon_days',Number(e.target.value))}>{[7,14,30].map(v=><option key={v} value={v}>{v}일</option>)}</select></label><label>평가 구간<select aria-label="장기 그래프 평가 구간" value={grain?.split||'VALIDATION'} onChange={e=>choose('split',e.target.value)}><option value="VALIDATION">Validation · 학습 중 확인 가능</option><option value="TEST" disabled={!study.selection_frozen}>독립 TEST · 선정 동결 후</option></select></label></div>
 {view?<><p className="fst-note">같은 기준·목표시각의 실제 {view.rows}개 표본 · 원문 시간 평균 숫자 · {view.split==='TEST'?'선정 동결 후 TEST':'Validation 비교이며 TEST 성능이 아닙니다.'} · 미실행 모델은 곡선을 표시하지 않습니다.</p><div className="ltf-model-choices">{view.models.map((m:any)=><label key={m.experiment_key}><input aria-label={'장기 그래프 모델 '+m.experiment_key} type="checkbox" checked={keys.includes(m.experiment_key)} onChange={()=>toggle(m.experiment_key)}/><i style={{background:colors[m.family]}}/>{m.family}{m.config_id?' · '+m.config_id:''}</label>)}</div></>:<OceanEmptyState>해당 조건의 실제 학습 결과가 아직 없습니다. 완료된 조건을 선택하거나 진행 상태를 확인하세요.</OceanEmptyState>}
 </>}{error&&<p role="alert" className="fst-error">{error}</p>}
 {packet&&<><div className="ltf-charts"><StudyLineChart rows={packet.rows} series={[{key:'actual',label:'실제 관측 시간 평균',color:'#00ad87',value:r=>r.actual},...lines]} x={x} tick={tick} maxXGap={86400000} label={`${packet.station_code} · ${packet.split} · ${packet.horizon_days}일 후 실측 / 예측 · raw numeric`}/><StudyLineChart rows={packet.rows} series={[{key:'zero',label:'오차 0 기준',color:'#a5b6cb',value:()=>0},...lines.map((m:any)=>({...m,value:(r:any)=>r.predictions[m.key]-r.actual}))]} x={x} tick={tick} maxXGap={86400000} label="모델별 잔차 = 예측 − 같은 목표시각의 실측"/></div><div className="ocean-table-scroll"><table className="ocean-table"><thead><tr><th>모델 · 실제 설정</th><th>MAE</th><th>RMSE</th><th>Bias</th><th>Skill / Persistence</th><th>같은 모집단</th></tr></thead><tbody>{packet.models.map((m:any)=><tr key={m.experiment_key}><td>{m.family}<small>{m.config_id||m.experiment_key}</small></td><td>{n(m.metrics.mae)}</td><td>{n(m.metrics.rmse)}</td><td>{n(m.metrics.bias)}</td><td>{n(m.metrics.skill_vs_persistence)}</td><td>{m.metrics.rows}개</td></tr>)}</tbody></table></div><details className="fst-details"><summary>모델별 실제 학습 조건·시간·Feature</summary><div className="ocean-table-scroll"><table className="ocean-table"><thead><tr><th>모델</th><th>학습 표본 / Validation 창</th><th>학습시간(초)</th><th>Epoch / best</th><th>정지 근거</th><th>설정·실제 입력</th></tr></thead><tbody>{packet.models.map((m:any)=><tr key={m.experiment_key}><td>{m.family}</td><td>{n(m.train_rows)} / {n(m.validation_rows)}</td><td>{n(m.elapsed_seconds)}</td><td>{m.actual_epochs?n(m.actual_epochs)+' / '+n(m.best_epoch):'Epoch 미사용'}</td><td>{({VALIDATION_PATIENCE:'Validation 정체 확인',MAX_EPOCHS:'상한 도달 · 미수렴',TRAIN_FIT_NO_EPOCH_SELECTION:'TRAIN 적합'})[m.stop_reason as string]||m.stop_reason||'—'}</td><td>{m.parameters?JSON.stringify(m.parameters):'설정 영수증 참조'}{m.multivariate_covariates_used===false&&<small>채널 독립 구조 · 조위만 사용</small>}{m.effective_features&&<small>{m.effective_features.join(', ')}</small>}</td></tr>)}</tbody></table></div><p>Harmonic의 학습 표본은 TRAIN 시간평균 관측 수이고, 회귀·신경망은 Lookback 학습 창 수입니다. 각 실제 설정의 입력 수와 시간은 실행 영수증에서 가져옵니다.</p></details><p className="fst-note">지표는 전체 {packet.total_rows}개 공통 모집단에서 계산합니다. 그래프와 CSV/JSON은 응답의 {packet.returned_rows}개 표본입니다. Skill = 1 − 모델 RMSE / Persistence RMSE. 일별 표본이 빠진 구간은 선을 끊어 표시합니다.</p><details className="fst-details"><summary><Waves size={12}/>같은 기준·목표시각의 실측·예측 숫자</summary><div className="ocean-table-scroll fst-pair-table"><table className="ocean-table"><thead><tr><th>기준시각 · native</th><th>목표시각 · native</th><th>실측</th>{packet.models.map((m:any)=><th key={m.experiment_key}>{m.family} 예측 / 잔차</th>)}</tr></thead><tbody>{packet.rows.slice(0,100).map((r:any)=><tr key={r.pair_id}><td>{r.origin_time}</td><td>{r.target_time}</td><td>{n(r.actual)}</td>{packet.models.map((m:any)=><td key={m.experiment_key}>{n(r.predictions[m.experiment_key])}<small>{n(r.predictions[m.experiment_key]-r.actual)}</small></td>)}</tr>)}</tbody></table></div></details></>}
 </OceanPanel>;
}
