import {Link,useSearchParams} from 'react-router-dom';
import {Activity,ArrowRight,BrainCircuit,ChartColumn,CheckCircle2,Clock3,Database,Layers3,MapPin,ShieldCheck,Trophy,Waves} from 'lucide-react';
import type {ForecastingHubModel} from '../../data/useForecastingHub';
import {permittedTest} from '../../data/forecastingHub';
import {forecastHubHref,sourceExplorerHref} from '../../data/forecastingNavigation';
import {OceanEmptyState,OceanPanel,OceanStatCard} from '../OceanWorkspace';

const count=(value:unknown)=>typeof value==='number'&&Number.isFinite(value)?value.toLocaleString('ko-KR'):'—';
const shortDate=(value:unknown)=>typeof value==='string'?value.slice(0,10):'확인 전';
const researchStatus=(value:string)=>({RUNNING:'실제 학습 중',SUCCEEDED:'평가 완료',COMPLETE:'평가 완료',WAITING_AUTHORITATIVE_PREPARATION:'원천 준비 대기',RESOURCE_WAIT:'자원 대기',PARTIAL:'부분 진행',FAILED:'실패 기록 확인'})[value]||'진행 기록 확인';

export default function OverviewView({hub}:{hub:ForecastingHubModel}){
  const [search]=useSearchParams(),context:any=hub.context,queue:any=hub.queue,campaign:any=hub.campaign;
  const items=context?.items||[],channels=context?.channels||[];
  const nodeCount=new Set(channels.map((row:any)=>row.station).filter(Boolean)).size;
  const states=queue?.stage_counts||{},total=queue?.total_cases,prepared=queue?.prepared_cases;
  const frozen=states.CLASSICAL?.validation_closed_cases,deep=states.DEEP?.validation_closed_cases;
  const families=[...new Set((campaign?.models||[]).map((model:any)=>model.family))] as string[];
  const research=hub.researchRuns.filter(row=>row.phase!=='SUPERSEDED_BEFORE_TRAINING');
  const scalar=research.find(row=>row.kind==='all-observations'),longTerm=research.find(row=>row.kind==='long-term');
  const researchRows=[{label:'전체 항목 융합 확장',status:queue?.status,completed:frozen,total,scopeLabel:'고전 모델 · VAL 선정 사례',href:'/forecasting?view=comparison&origin_mode=EXPANSION'},
    {label:scalar?.label||'원천 채널별 모델 탐색',status:scalar?.status,completed:scalar?.completed,total:scalar?.total,scopeLabel:scalar?.scopeLabel||'항목·관측소별 채널',href:scalar?.href||'/forecasting?workspace=all-observations'},
    {label:longTerm?.label||'장기 조위 비교',status:longTerm?.status,completed:longTerm?.completed,total:longTerm?.total,scopeLabel:longTerm?.scopeLabel||'장기 조위 · 모델 작업',href:longTerm?.href||'/forecasting?workspace=long-term'}];
  const rows=[{label:'자료 준비',done:prepared,total,href:sourceExplorerHref(search)},
    {label:'고전 모델 · VAL 선정',done:frozen,total,href:forecastHubHref('comparison',search)},
    {label:'심화 모델 · VAL 선정',done:deep,total,href:forecastHubHref('selection',search)},
    {label:'고전 모델 · TEST',done:states.CLASSICAL?.test_evaluated_cases??states.CLASSICAL?.completed,total,href:forecastHubHref('selection',search)},
    {label:'심화 모델 · TEST',done:states.DEEP?.test_evaluated_cases??states.DEEP?.completed,total,href:forecastHubHref('simulation',search)}];
  const workflow=[{label:'원천 자료 확인',icon:Database,description:'항목·관측소·기간',href:sourceExplorerHref(search)},
    {label:'관측 특성 분석',icon:ChartColumn,description:'실측 패턴과 분포',href:forecastHubHref('characteristics',search)},
    {label:'모델 비교',icon:BrainCircuit,description:'같은 조건의 평가',href:forecastHubHref('comparison',search)},
    {label:'학습기간 검토',icon:Clock3,description:'고정 분할과 학습 기록',href:forecastHubHref('training-period',search)},
    {label:'조건별 모델 선정',icon:Trophy,description:'Validation 동결 근거',href:forecastHubHref('selection',search)},
    {label:'예측 결과 확인',icon:Waves,description:'같은 시각 실측과 예측',href:forecastHubHref('simulation',search)}];
  const core=[['TIDE_LEVEL','조위','조석 변화와 원천 기준면을 확인합니다.'],['WATER_TEMP','수온','계절 변화와 기상·해양 공변량을 확인합니다.'],['SALINITY','염분','원천 단위와 관측층별 변화를 확인합니다.'],['CURRENT_SPEED','해수유동','유속·유향 및 수치 벡터의 근거를 확인합니다.']];
  return <>
    <div className="ocean-kpi-grid fh-overview-kpis"><OceanStatCard label="원천 보유시각 범위" value={hub.coverage?.start?shortDate(hub.coverage.start):'선택 전'} note={hub.coverage?.end?'~ '+shortDate(hub.coverage.end)+' · 연속 보유기간 아님':'실제 보유 기간 확인'} icon={<Clock3/>}/><OceanStatCard label="전체 원천 항목" value={context?count(items.length):'—'} unit="종" note="관측·보조·미지원 항목 포함" icon={<Layers3/>}/><OceanStatCard label="원천 보유 관측소 코드" value={context?count(nodeCount):'—'} unit="개" note="등록·물리 시설 수와 구분" icon={<MapPin/>}/><OceanStatCard label="선택 실험의 관측항목" value={hub.targetLabel} note={hub.selection.originMode==='COMPLETED_FUSION'?'완료 기준실험 · 고정 판본':'전수 확장 · 실제 진행 판본'} icon={<Database/>}/><OceanStatCard label="현재 실험의 모델 계열" value={campaign?count(families.length):'선택 전'} unit={campaign?'종':undefined} note="선언된 후보 · 상태별 확인" icon={<BrainCircuit/>}/><OceanStatCard label="선택 실험 상태" value={campaign?permittedTest(campaign)?'TEST 확인 완료':campaign.selection_frozen?'VAL 선정 완료':'학습·검증 중':'선택 전'} note="실제 입력 기간은 실험별 확인" icon={<Activity/>}/></div>
    <OceanPanel title="연구 수행 흐름" icon={<ChartColumn/>} className="fh-workflow-panel"><div className="fh-workflow">{workflow.map((step,index)=><Link key={step.label} to={step.href}><step.icon size={23}/><strong>{step.label}</strong><small>{step.description}</small>{index<workflow.length-1&&<ArrowRight className="fh-flow-arrow" size={18}/>}</Link>)}</div></OceanPanel>
    <div className="fh-overview-grid"><OceanPanel title="핵심 해양 관측항목" icon={<Layers3/>}><div className="fh-item-summary">{core.map(([key,label,description])=>{const matching=items.filter((row:any)=>row.item_code===key||key==='TIDE_LEVEL'&&row.item_code?.startsWith('TIDE_LEVEL'));return <button key={key} type="button" onClick={()=>{const item=matching[0]?.item_code||key;hub.actions.select({item});}}><Waves size={22}/><span><strong>{label}</strong><small>{description}</small></span><b>{matching.length?'원천 있음':'목록 확인'}</b></button>;})}</div></OceanPanel>
    <OceanPanel title="모델군 현황" icon={<BrainCircuit/>}>{campaign?<div className="fh-family-summary">{[{label:'기준선',names:['Persistence','SeasonalNaive']},{label:'고전 모델',names:['Ridge','HistGradientBoosting','LightGBM','XGBoost']},{label:'시계열 AI',names:['LSTM','GRU','iTransformer','TemporalGRU','TemporalCNN_NoGraph']},{label:'공간 AI',names:['TemporalGNN','STGCN']}].map(group=><div key={group.label}><span className="fh-kind-label">{group.label}</span><p>{group.names.filter(name=>families.includes(name)).map(name=><span className="fh-model-pill" key={name}>{name}</span>)}{!group.names.some(name=>families.includes(name))&&<small>선택 실험에 등록된 후보 없음</small>}</p></div>)}</div>:<OceanEmptyState>비교 사례를 선택하면 해당 실험에 선언된 실제 모델군을 표시합니다.</OceanEmptyState>}</OceanPanel>
    <OceanPanel title="실제 단계별 진행" icon={<ShieldCheck/>}><div className="fh-stage-progress">{rows.map(row=>{const valid=typeof row.done==='number'&&typeof row.total==='number'&&row.total>0;return <Link key={row.label} to={row.href}><span>{row.label}</span><progress aria-label={row.label+' 진행'} value={valid?row.done:0} max={valid?row.total:1}/><b>{valid?`${count(row.done)} / ${count(row.total)}`:'확인 전'}</b></Link>;})}</div><p className="fh-note">분모는 선언된 전체 사례입니다. TEST는 전체 준비와 해당 단계의 Validation 선정 후에 확인합니다.</p></OceanPanel></div>
    <OceanPanel title="진행 중 연구" icon={<Activity/>} className="fh-active-research"><div className="fh-research-run-list">{researchRows.map(row=><Link key={row.label} to={row.href}><strong>{row.label}</strong><span className="fh-status-badge">{row.status?researchStatus(row.status):'기록 조회 중'}</span><b>{typeof row.completed==='number'&&typeof row.total==='number'?`${count(row.completed)} / ${count(row.total)}`:'분모 확인 중'}</b><small>{row.scopeLabel}</small><span className="fh-research-link">진행·모델 확인 <ArrowRight size={12}/></span></Link>)}</div><p className="fh-note">각 연구의 완료 수는 해당 연구의 채널·모델 작업·선정 사례를 기준으로 합니다.</p></OceanPanel>
    <div className="fh-overview-bottom"><OceanPanel title="연구 질문에서 실행 화면으로" icon={<CheckCircle2/>}><div className="ocean-table-scroll"><table className="ocean-table"><thead><tr><th>확인할 질문</th><th>확인 화면</th></tr></thead><tbody>{[['같은 항목에서 어떤 모델의 오차가 작은가?','comparison'],['학습·검증·TEST가 어떤 기간으로 나뉘는가?','training-period'],['관측소·예측시간별 선정 근거가 무엇인가?','selection'],['선정 모델의 실제 예측과 오차는 어떤가?','simulation']].map(([question,view])=><tr key={view}><td>{question}</td><td><Link to={forecastHubHref(view as any,search)}>확인하기 <ArrowRight size={12}/></Link></td></tr>)}</tbody></table></div></OceanPanel><OceanPanel title="현재 판단 범위" icon={<ShieldCheck/>}><ul className="fh-summary-list"><li><strong>실측 원천</strong><span>항목·원천·수심·관측소 코드의 실제 보유 범위</span></li><li><strong>같은 비교 조건</strong><span>고정된 관측소·지평·목표시각 모집단의 평가</span></li><li><strong>개발 검증</strong><span>원천 단위·시계·센서와 운영 승인은 별도 확인</span></li></ul><Link className="fh-text-link" to="/forecasting?workspace=long-term">장기 조위 연구의 별도 고정 계획 <ArrowRight size={13}/></Link></OceanPanel></div>
  </>;
}
