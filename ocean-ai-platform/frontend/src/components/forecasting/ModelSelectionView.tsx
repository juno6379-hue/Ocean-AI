import {useState} from 'react';
import {Link,useSearchParams} from 'react-router-dom';
import {ArrowRight,Award,ChartColumn,GitCompareArrows,Layers3,LockKeyhole,MapPin,ShieldCheck,Trophy} from 'lucide-react';
import type {ForecastingHubModel} from '../../data/useForecastingHub';
import {modelMetricAt,permittedTest} from '../../data/forecastingHub';
import {forecastHubHref} from '../../data/forecastingNavigation';
import {OceanEmptyState,OceanPanel} from '../OceanWorkspace';
import {metricNumber} from './ForecastingModelValues';

const horizonLabel=(minutes:number)=>minutes>=1440?`${minutes/1440}일`:`${minutes/60}시간`;
const scopeLabel=(scope:string)=>scope==='LOCAL'?'관측소별 독립':'다중 관측소 통합';
const featureLabel=(features:string)=>features==='UNIVARIATE'?'단변량':'다변량';
function groupEvidence(group:any,node:string,minutes:number){
  const row=group?.validation?.per_node_horizon?.find((value:any)=>value.node_id===node&&value.horizon_minutes===minutes);
  return typeof row?.selection_loss_mean==='number'&&Number.isFinite(row.selection_loss_mean)?row:null;
}
function testSummary(campaign:any,group:any,nodeIndex:number,minutes:number){
  if(!permittedTest(campaign)||!group)return null;
  const models=campaign.models.filter((model:any)=>model.group_id===group.group_id);
  if(!models.length||models.some((model:any)=>model.status!=='SUCCEEDED'))return null;
  if(Array.isArray(group.model_ids)&&group.model_ids.length!==models.length)return null;
  const rows=models.map((model:any)=>modelMetricAt(model,campaign,nodeIndex,minutes/60,'TEST'));
  const mean=(key:string)=>rows.every((row:any)=>typeof row?.[key]==='number'&&Number.isFinite(row[key]))?rows.reduce((sum:number,row:any)=>sum+row[key],0)/rows.length:null;
  return {mae:mean('mae'),rmse:mean('rmse'),skill:mean('skill_vs_persistence'),seeds:models.length};
}

export default function ModelSelectionView({hub}:{hub:ForecastingHubModel}){
  const [search]=useSearchParams(),[page,setPage]=useState(0);
  const c:any=hub.campaign,s=hub.selection,d=c?.dataset,node=d?.node_ids[s.nodeIndex],minutes=s.horizonHours*60;
  if(!c)return <OceanPanel title="조건별 최적 모델 선정" icon={<Award/>}><OceanEmptyState>{hub.detailLoading?'고정된 선정 기록을 조회하고 있습니다.':'비교 자료와 학습 단계를 선택하면 Validation에서 동결한 관측소·예측시간별 모델을 확인할 수 있습니다.'}</OceanEmptyState></OceanPanel>;
  const frozen=c.selection_frozen===true;
  const winner=frozen?c.groups.find((group:any)=>group.group_id===hub.selectedGroupId):null;
  const evidence=groupEvidence(winner,node,minutes);
  const candidates=c.groups.filter((group:any)=>group.status==='SUCCEEDED'&&groupEvidence(group,node,minutes)).sort((a:any,b:any)=>groupEvidence(a,node,minutes)!.selection_loss_mean-groupEvidence(b,node,minutes)!.selection_loss_mean||String(a.group_id).localeCompare(String(b.group_id)));
  const challenger=frozen?candidates.find((group:any)=>group.group_id!==winner?.group_id):null;
  const rows=d.node_ids.flatMap((code:string,index:number)=>d.horizons_minutes.map((h:number)=>{
    const gid=frozen?c.selected_by_node_horizon?.[code]?.[String(h)]:null;
    const group=c.groups.find((value:any)=>value.group_id===gid);
    return {node:code,nodeIndex:index,minutes:h,group,evidence:groupEvidence(group,code,h),test:testSummary(c,group,index,h)};
  }));
  const pageSize=30,clamped=Math.min(page,Math.max(0,Math.ceil(rows.length/pageSize)-1)),shown=rows.slice(clamped*pageSize,(clamped+1)*pageSize);
  const readyTest=permittedTest(c),scoreLabel=d.target_type==='CIRCULAR'?'원형 각도 MAE':d.target_type==='VECTOR'?'벡터 거리 MAE':'관측값 MAE';
  const cards=[{title:'현재 조건의 선정 모델',value:winner?.family||'선정 대기',note:winner?`${scopeLabel(winner.scope)} · ${featureLabel(winner.feature_set)}`:'Validation 선정 동결 후 표시',icon:Trophy},
    {title:'같은 조건의 VAL '+scoreLabel,value:evidence?metricNumber(evidence.selection_loss_mean):'—',note:hub.unitLabel,icon:ChartColumn},
    {title:'선정 대상',value:node||'관측소 선택',note:`${hub.targetLabel} · ${horizonLabel(minutes)}`,icon:MapPin},
    {title:'TEST 확인 상태',value:readyTest?'고정 선정 확인':'평가 전 잠김',note:readyTest?'TEST로 선정 모델을 바꾸지 않음':'전체 준비와 선정 완료 후 평가',icon:ShieldCheck}];
  const champion=(group:any,alternative=false)=>{const val=groupEvidence(group,node,minutes),test=testSummary(c,group,s.nodeIndex,minutes);return <article className={'fh-champion-card'+(alternative?' challenger':'')}><header>{alternative?<GitCompareArrows size={18}/>:<Trophy size={18}/>} {alternative?'VAL 차순위 비교 후보':'Validation 선정 모델'}</header><div>{group?<><h3>{group.family}</h3><p>{scopeLabel(group.scope)} · {featureLabel(group.feature_set)}{group.parameters?.alpha!==undefined?' · α='+group.parameters.alpha:''}</p><p>같은 자료·관측소·지평의 고정 seed 평균</p><div className="fh-small-metrics"><span>VAL {scoreLabel} <strong>{metricNumber(val?.selection_loss_mean)}</strong></span>{test&&<span>TEST RMSE <strong>{metricNumber(test.rmse)}</strong></span>}</div>{!readyTest&&<p><LockKeyhole size={11}/> TEST는 잠겨 있습니다.</p>}</>:<p>{alternative?'동일 조건의 차순위 VAL 점수가 보존되어 있지 않습니다.':'선정이 아직 동결되지 않았습니다.'}</p>}</div></article>;};
  return <>
    <div className="fh-item-cards">{cards.map(card=><article className="fh-item-card" key={card.title}><header><card.icon size={22}/><h3>{card.title}</h3></header><strong>{card.value}</strong><p>{card.note}</p></article>)}</div>
    <div className="fh-selection-grid"><OceanPanel title="최적 모델 선정 매트릭스 · 관측소 × 예측시간" icon={<Layers3/>} action={<div className="fh-inline-actions"><button type="button" aria-label="선정 매트릭스 이전" disabled={clamped===0} onClick={()=>setPage(clamped-1)}>이전</button><span>{clamped*pageSize+1}–{Math.min((clamped+1)*pageSize,rows.length)} / {rows.length}</span><button type="button" aria-label="선정 매트릭스 다음" disabled={(clamped+1)*pageSize>=rows.length} onClick={()=>setPage(clamped+1)}>다음</button></div>}>
      {frozen?<div className="ocean-table-scroll"><table className="ocean-table fh-selection-matrix"><thead><tr><th>관측소 코드</th><th>예측시간</th><th>VAL 선정 모델</th><th>학습·입력</th><th>VAL {scoreLabel}</th><th>TEST RMSE</th><th>확인</th></tr></thead><tbody>{shown.map((row:any)=><tr key={row.node+'|'+row.minutes} aria-selected={row.node===node&&row.minutes===minutes}><td>{hub.stations.find(option=>option.value===row.node)?.label||row.node}<small>{row.node}</small></td><td>{horizonLabel(row.minutes)}</td><td>{row.group?.family||'동결 근거 없음'}</td><td>{row.group?<>{scopeLabel(row.group.scope)}<small>{featureLabel(row.group.feature_set)}{row.group.parameters?.alpha!==undefined?' · α='+row.group.parameters.alpha:''}</small></>:'—'}</td><td>{metricNumber(row.evidence?.selection_loss_mean)}</td><td>{row.test?metricNumber(row.test.rmse):readyTest?'평가 근거 없음':'잠김'}</td><td><button type="button" aria-label={`${row.node} ${horizonLabel(row.minutes)} 선정 보기`} onClick={()=>hub.actions.select({nodeIndex:row.nodeIndex,horizonHours:row.minutes/60})}>조건 보기</button></td></tr>)}</tbody></table></div>:<OceanEmptyState>현재 단계는 학습·Validation 평가 중입니다. 동결 전의 최소 오차 후보를 최종 선정으로 표시하지 않습니다.</OceanEmptyState>}
      <p className="fh-note">{hub.targetLabel} · {hub.unitLabel}. 행마다 같은 source·수심·기간·목표시각 모집단을 유지합니다. 표의 TEST는 고정 seed의 평균 성능이며 앙상블 예측이 아닙니다.</p>
    </OceanPanel><OceanPanel title="사전 고정 선정 기준" icon={<ShieldCheck/>}><ul className="fh-rule-list"><li><DatabaseIcon/><div><strong>같은 비교 자료</strong><p>원천·관측소·수심·기간·origin/target이 같은 모델만 비교합니다.</p></div></li><li><ChartColumn size={21}/><div><strong>Validation {scoreLabel}</strong><p>고정 seed의 점수를 평균하고 관측소·지평별로 선정합니다. 해석성·안정성의 가상 가중치를 추가하지 않습니다.</p></div></li><li><LockKeyhole size={21}/><div><strong>선정 동결 후 TEST 확인</strong><p>{readyTest?'이미 동결된 모델의 TEST 결과를 확인할 수 있습니다.':'원천 준비와 해당 단계 선정 후 TEST가 열립니다.'}</p></div></li><li><ShieldCheck size={21}/><div><strong>개발용 선정</strong><p>관측소 코드의 물리적 독립성·단위·시계·운영 승인은 별도 근거를 확인합니다.</p></div></li></ul></OceanPanel></div>
    <div className="fh-champion-grid">{champion(winner)}{champion(challenger,true)}</div>
    <div className="fh-selection-bottom"><OceanPanel title="관측소별 선정 조건" icon={<MapPin/>}><div className="fh-node-grid">{d.node_ids.map((code:string,index:number)=>{const gid=frozen?c.selected_by_node_horizon?.[code]?.[String(minutes)]:null,group=c.groups.find((value:any)=>value.group_id===gid);return <button key={code} type="button" aria-pressed={index===s.nodeIndex} onClick={()=>hub.actions.select({nodeIndex:index})}><strong>{hub.stations.find(option=>option.value===code)?.label||code}</strong><small>{horizonLabel(minutes)} · {group?.family||'선정 대기'}</small></button>;})}</div><p className="fh-note">현재 비교 자료에 포함된 관측소 코드입니다. 해역 전체의 모델 선정으로 확장해서 표시하지 않습니다.</p></OceanPanel><OceanPanel title="현재 선정의 근거" icon={<Award/>}><dl className="fh-condition-summary"><dt>대상 항목</dt><dd>{hub.targetLabel}</dd><dt>원천</dt><dd>{d.nodes?.[s.nodeIndex]?.source||hub.selectedDataset?.source}</dd><dt>조건</dt><dd>{node} · {horizonLabel(minutes)} · {hub.selection.stage}</dd><dt>선정 결과</dt><dd>{winner?.family||'Validation 동결 전'}</dd><dt>VAL 점수</dt><dd>{metricNumber(evidence?.selection_loss_mean)} · {scoreLabel}</dd><dt>기준선 대조</dt><dd>Persistence·SeasonalNaive 등 실제 등록 후보 범위</dd><dt>TEST</dt><dd>{readyTest?'고정 선정 모델의 확인용 평가':'공동 원천 준비·선정 완료 전 잠김'}</dd></dl><Link className="fh-text-link" to={forecastHubHref('simulation',search)}>이 조건의 실측·예측·오차 <ArrowRight size={13}/></Link></OceanPanel></div>
    <p className="fh-evidence-note">최적은 현재 항목·자료 판본·관측소·예측시간과 사전 고정 후보 범위의 Validation 선정입니다. 운영 모델 배포·승인은 모델 관리에서 확인하세요.</p>
  </>;
}

function DatabaseIcon(){return <Layers3 size={21}/>;}
