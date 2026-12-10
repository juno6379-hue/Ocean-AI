import {Link,useSearchParams} from 'react-router-dom';
import {ArrowRight,Database,RefreshCw,ShieldCheck,Waves} from 'lucide-react';
import useForecastingHub from '../../data/useForecastingHub';
import {forecastHubHref,forecastHubViews,isForecastHubView,sourceExplorerHref} from '../../data/forecastingNavigation';
import {OceanEmptyState} from '../OceanWorkspace';
import OverviewView from './OverviewView';
import ModelComparisonView from './ModelComparisonView';
import ModelSelectionView from './ModelSelectionView';
import ObservationCharacteristicsView from './ObservationCharacteristicsView';
import TrainingPeriodView from './TrainingPeriodView';
import PredictionSimulationView from './PredictionSimulationView';
import ForecastHubConditions from './ForecastHubConditions';
import '../../styles/forecastHub.css';

export default function ForecastingHub(){
  const hub=useForecastingHub(),[search]=useSearchParams();
  const requested=search.get('view'),view=isForecastHubView(requested)?requested:'overview';
  const selected=forecastHubViews.find(row=>row.id===view)!;
  const Page={overview:OverviewView,characteristics:ObservationCharacteristicsView,comparison:ModelComparisonView,
    'training-period':TrainingPeriodView,selection:ModelSelectionView,simulation:PredictionSimulationView}[view];
  return <div className="ocean-page forecasting-hub" data-forecast-view={view}>
    <header className="fh-page-heading"><Waves className="fh-page-emblem" size={34}/><div><p className="fh-eyebrow">OCEAN FORECAST · MODEL RESEARCH <span className="fh-study-goal">20년 장기 연구 목표</span></p><h1>해양 예측 모델 <span>› {selected.label}</span></h1><p>{selected.description}</p></div><div className="fh-heading-actions"><Link to={sourceExplorerHref(search)}><Database size={14}/>원천 탐색 <ArrowRight size={13}/></Link><button type="button" onClick={()=>hub.actions.refresh()} aria-label="예측 연구 다시 조회"><RefreshCw size={14}/>다시 조회</button></div></header>
    <nav className="fh-tab-nav" aria-label="해양 예측 모델 세부 메뉴">{forecastHubViews.map((tab,index)=><Link key={tab.id} to={forecastHubHref(tab.id,search)} aria-current={view===tab.id?'page':undefined}><span>{index+1}.</span> {tab.label}</Link>)}</nav>
    {requested&&!isForecastHubView(requested)&&<p role="status" className="fh-context-note">요청한 화면을 찾지 못해 종합 현황을 표시합니다.</p>}
    {hub.loading&&<p className="fh-loading" role="status">실제 관측자료와 저장된 학습·평가 기록을 조회하고 있습니다…</p>}
    {hub.error&&<p className="fh-error" role="alert">{hub.error}</p>}
    {hub.context&&(view==='overview'?<details className="fh-overview-conditions"><summary>조회 조건 · 항목·관측소·비교 자료 선택</summary><ForecastHubConditions hub={hub}/></details>:<ForecastHubConditions hub={hub}/>)}
    {!hub.loading&&!hub.context&&!hub.error?<OceanEmptyState>연결된 관측자료 목록이 없습니다. 원천 탐색에서 보유 범위를 확인하세요.</OceanEmptyState>:<Page hub={hub}/>}
    <footer className="fh-page-footer"><ShieldCheck size={16}/><p>모델 선정은 같은 조건의 Validation으로 동결하고 TEST로 확인합니다. <strong>개발 연구 · 운영 승인 전</strong></p><Link to="/mlops">모델 관리 <ArrowRight size={12}/></Link></footer>
  </div>;
}
