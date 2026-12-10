import {useState} from 'react';
import {Link,useSearchParams} from 'react-router-dom';
import {ArrowRight,ChartColumn,Download,GitCompareArrows,Layers3,LockKeyhole,ShieldCheck,Trophy} from 'lucide-react';
import type {ForecastingHubModel} from '../../data/useForecastingHub';
import type {HubMetricRow} from '../../data/forecastingHub';
import {modelFamilyLabel,modelMetricAt,permittedTest} from '../../data/forecastingHub';
import {forecastHubHref} from '../../data/forecastingNavigation';
import {downloadLab} from '../../data/predictionLab';
import {OceanEmptyState,OceanPanel} from '../OceanWorkspace';

import {metricNumber} from './ForecastingModelValues';
const colors=['#087cff','#8159df','#13af91','#f0a424','#4a9fd6','#df719f','#4a6bc4','#43b8c4'];
const scopeLabel=(value:string)=>value==='LOCAL'?'관측소별 독립':'다중 관측소 통합';
const featureLabel=(value:string)=>value==='UNIVARIATE'?'단변량':'다변량';
const invalidFamily=(value:string)=>['SCALAR','CIRCULAR','VECTOR','VECTOR_UV','CIRCULAR_DEGREES'].includes(value);
const parameterLabel=(parameters:any)=>parameters?.alpha!==undefined?'α='+String(parameters.alpha):'';
const modelShortLabel=(model:any)=>`${model.family}${parameterLabel(model.parameters)?' · '+parameterLabel(model.parameters):''}${model.seed!==undefined?' · '+model.seed:''}`;
type Metric='rmse'|'mae'|'bias'|'skill';
type BarRow={id:string;label:string;value:number|null;color:string;detail?:string};

export function MetricBarChart({rows,label,signed=false,unit}:{rows:BarRow[];label:string;signed?:boolean;unit:string}){
  const valid=rows.filter((row):row is BarRow&{value:number}=>typeof row.value==='number'&&Number.isFinite(row.value));
  if(!valid.length)return <div className="fh-chart-empty">해당 조건에 확인된 {label}가 없습니다.</div>;
  const width=660,height=Math.max(180,valid.length*33+57),left=175,right=575;
  const low=signed?Math.min(0,...valid.map(row=>row.value)):0,high=Math.max(0,...valid.map(row=>row.value));
  const span=high-low||1,x=(value:number)=>left+(value-low)/span*(right-left),zero=x(0);
  return <figure className="fh-bar-chart"><svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`${label} · ${unit}`}>
    {[0,.5,1].map(f=><g key={f}><line className="fh-chart-gridline" x1={left+(right-left)*f} x2={left+(right-left)*f} y1={24} y2={height-25}/><text x={left+(right-left)*f} y={height-9} textAnchor="middle">{metricNumber(low+span*f)}</text></g>)}
    <line className="fh-zero-line" x1={zero} x2={zero} y1="18" y2={height-24}/>
    {valid.map((row,i)=>{const y=30+i*33,end=x(row.value);return <g key={row.id}><text className="fh-chart-label" x={left-9} y={y+12} textAnchor="end">{row.label.length>26?row.label.slice(0,24)+'…':row.label}<title>{row.label}</title></text><rect x={Math.min(zero,end)} y={y} width={Math.max(1,Math.abs(end-zero))} height="18" rx="3" fill={row.color}><title>{row.label+' · '+label+' '+metricNumber(row.value)+' '+unit+(row.detail?' · '+row.detail:'')}</title></rect><text x={row.value<0?end-5:end+5} y={y+13} textAnchor={row.value<0?'end':'start'}>{metricNumber(row.value)}</text></g>;})}
  </svg><figcaption>{signed?'0을 기준으로 부호와 크기를 표시합니다.':'값이 작을수록 예측 오차가 작습니다.'}</figcaption></figure>;
}

function pairedMetricRows(campaign:any,models:any[],node:number,hours:number,metric:Metric,phase:'VALIDATION'|'TEST'){
  return models.map((model,index)=>{const raw=modelMetricAt(model,campaign,node,hours,phase);const key=metric==='skill'?'skill_vs_persistence':metric;return {id:model.model_id,label:modelShortLabel(model),value:typeof raw?.[key]==='number'&&Number.isFinite(raw[key])?raw[key]:null,color:colors[index%colors.length]};});
}

function exportMetrics(hub:ForecastingHubModel,rows:HubMetricRow[]){
  const fields=['campaign_id','dataset_id','dataset_manifest_sha256','source','station','horizon_hours','split','model_id','model','scope','features','seed','mae','rmse','bias','r2','skill','samples'];
  const quote=(value:any)=>'"'+String(value??'').replaceAll('"','""')+'"';
  const c=hub.campaign,d=c.dataset;
  const values=rows.map(row=>[c.campaign_id,d.dataset_id,d.manifest_sha256,d.nodes?.[hub.selection.nodeIndex]?.source,d.node_ids[hub.selection.nodeIndex],hub.selection.horizonHours,hub.selection.split,row.modelId,row.family,row.scope,row.featureSet,row.seed,row.mae,row.rmse,row.bias,row.r2,row.skill,row.samples]);
  downloadLab('model-comparison-metrics.csv','\ufeff'+[fields,...values].map(row=>row.map(quote).join(',')).join('\r\n'),'text/csv;charset=utf-8');
}

export default function ModelComparisonView({hub}:{hub:ForecastingHubModel}){
  const [search]=useSearchParams(),[metric,setMetric]=useState<Metric>('rmse'),[scope,setScope]=useState('ALL'),[features,setFeatures]=useState('ALL'),[choiceError,setChoiceError]=useState('');
  const c:any=hub.campaign,s=hub.selection,d=c?.dataset;
  if(!c)return <OceanPanel title="모델 비교·평가" icon={<GitCompareArrows/>}><OceanEmptyState>{hub.detailLoading?'선택한 비교 자료의 저장 모델을 조회하고 있습니다.':'비교 자료와 학습 단계를 선택하면 실제 저장 모델의 성능을 표시합니다. 준비·학습 중인 자료는 점수로 채우지 않습니다.'}</OceanEmptyState></OceanPanel>;
  const rawModels=hub.models.filter((model:any)=>!invalidFamily(model.family));
  const eligible=rawModels.filter((model:any)=>(scope==='ALL'||model.scope===scope)&&(features==='ALL'||model.feature_set===features));
  const selected=eligible.filter((model:any)=>s.modelIds.includes(model.model_id));
  const ids=new Set(selected.map((model:any)=>model.model_id));
  const rows=hub.metrics.filter(row=>ids.has(row.modelId));
  const families=[...new Set<string>(eligible.map((model:any)=>model.family))];
  const label=({rmse:'RMSE',mae:'MAE',bias:d.target_type==='CIRCULAR'?'원형 Bias':'Bias',skill:'Skill / Persistence'})[metric];
  const currentGroup=c.groups.find((group:any)=>group.group_id===hub.selectedGroupId);
  const node=d.node_ids[s.nodeIndex],unit=metric==='skill'?'무차원':hub.unitLabel;
  const choose=(next:string[])=>{if(next.length>30){setChoiceError('한 번에 표시할 수 있는 모델은 30개입니다. 학습 범위·입력 또는 설정별 모델 선택에서 범위를 좁히세요.');return;}setChoiceError('');hub.actions.select({modelIds:next});};
  const toggleFamily=(family:string,checked:boolean)=>{const groupIds=eligible.filter((model:any)=>model.family===family&&model.status==='SUCCEEDED').map((model:any)=>model.model_id);choose(checked?[...new Set([...s.modelIds,...groupIds])]:s.modelIds.filter(id=>!groupIds.includes(id)));};
  const rawSelected=selected.filter((model:any)=>model.status==='SUCCEEDED');
  const bar=rows.map((row,index)=>({id:row.modelId,label:modelShortLabel(row.raw),value:row[metric],color:colors[index%colors.length]}));
  return <>
    <div className="fh-model-picker"><strong><Layers3 size={18}/>비교 모델</strong>{families.map(family=>{const group=eligible.filter((model:any)=>model.family===family&&model.status==='SUCCEEDED');const checked=group.length>0&&group.every((model:any)=>s.modelIds.includes(model.model_id));return <label key={family} title={modelFamilyLabel(family)}><input type="checkbox" aria-label={family+' 비교 모델'} checked={checked} disabled={!group.length} onChange={e=>toggleFamily(family,e.target.checked)}/>{family}<small>{group.length}</small></label>;})}</div>
    {choiceError&&<p role="alert" className="fh-error">{choiceError}</p>}
    <div className="fh-condition-bar fh-local-conditions"><label>학습 범위<select aria-label="모델 비교 학습 범위" value={scope} onChange={e=>setScope(e.target.value)}><option value="ALL">독립·통합 전체</option><option value="LOCAL">관측소별 독립</option><option value="POOLED">다중 관측소 통합</option></select></label><label>입력 구성<select aria-label="모델 비교 입력 구성" value={features} onChange={e=>setFeatures(e.target.value)}><option value="ALL">단변량·다변량 전체</option><option value="UNIVARIATE">단변량</option><option value="MULTIVARIATE">다변량</option></select></label><label>차트 지표<select aria-label="모델 비교 차트 지표" value={metric} onChange={e=>setMetric(e.target.value as Metric)}><option value="rmse">RMSE ↓</option><option value="mae">MAE ↓</option><option value="bias">Bias · 부호 유지</option><option value="skill">Skill ↑ · 기준선 대비</option></select></label><span className="fh-condition-unit">{hub.targetLabel} · {node} · {s.horizonHours}시간 · {s.split}</span></div>
    <div className="fh-comparison-grid"><OceanPanel title="모델 성능 비교 · 선택 관측소와 예측시간" icon={<ChartColumn/>} action={<button type="button" disabled={!rows.length} onClick={()=>exportMetrics(hub,rows)}><Download size={12}/>지표 CSV</button>}>
      {rows.length?<div className="ocean-table-scroll fh-comparison-table"><table className="ocean-table"><thead><tr><th>실제 모델 · 설정</th><th>학습 범위 / 입력</th><th>RMSE ↓</th><th>MAE ↓</th><th>Bias</th><th>Skill ↑</th><th>표본</th><th>근거</th></tr></thead><tbody>{rows.map(row=><tr key={row.modelId} data-model-id={row.modelId} className={row.groupId===hub.selectedGroupId?'fh-chosen-row':''}><td>{row.family}<small>{parameterLabel(row.raw.parameters)}{row.seed!==null?' · seed '+row.seed:''}</small></td><td>{scopeLabel(row.scope)}<small>{featureLabel(row.featureSet)}</small></td><td>{metricNumber(row.rmse)}</td><td>{metricNumber(row.mae)}</td><td>{d.target_type==='VECTOR'&&row.bias===null?<span>성분 편향<small>{row.componentBias?.map(value=>metricNumber(value)).join(' / ')||'별도 지표 확인'}</small></span>:metricNumber(row.bias)}</td><td className={row.skill!==null&&row.skill<0?'fh-negative':''}>{metricNumber(row.skill)}</td><td>{metricNumber(row.samples)}</td><td>{row.groupId===hub.selectedGroupId?<span className="ocean-badge emerald">VAL 선정</span>:row.status==='SUCCEEDED'?<span className="fh-status-badge succeeded">저장 평가</span>:<span className="fh-status-badge">{row.status}</span>}</td></tr>)}</tbody></table></div>:<OceanEmptyState>표시할 모델을 선택하세요. 선택한 조건에 평가가 없으면 0점으로 대체하지 않습니다.</OceanEmptyState>}
      <p className="fh-note">같은 자료 판본·{node}·{s.horizonHours}시간·{s.split} 모집단입니다. {hub.unitLabel}. Skill이 음수면 Persistence보다 오차가 큽니다.</p>
      <details className="fh-model-detail"><summary>설정별 모델 선택 · {eligible.length}개 선언 후보</summary><div className="fh-model-option-list">{eligible.map((model:any)=><label key={model.model_id}><input type="checkbox" aria-label={model.model_id+' 표시'} checked={s.modelIds.includes(model.model_id)} disabled={model.status!=='SUCCEEDED'} onChange={e=>choose(e.target.checked?[...s.modelIds,model.model_id]:s.modelIds.filter(id=>id!==model.model_id))}/><span>{modelShortLabel(model)}<small>{scopeLabel(model.scope)} · {featureLabel(model.feature_set)} · {model.status}</small></span></label>)}</div></details>
    </OceanPanel><OceanPanel title="현재 조건의 선정 요약" icon={<Trophy/>}>{currentGroup&&c.selection_frozen?<><div className="fh-selected-banner"><Trophy size={24}/><span>Validation 선정 모델<strong>{currentGroup.family}</strong></span></div><dl className="fh-condition-summary"><dt>선정 범위</dt><dd>{hub.targetLabel} · {node} · {s.horizonHours}시간</dd><dt>학습 방식</dt><dd>{scopeLabel(currentGroup.scope)} · {featureLabel(currentGroup.feature_set)}</dd><dt>선정 설정</dt><dd>{parameterLabel(currentGroup.parameters)||'사전 고정 설정'}</dd><dt>선정 기준</dt><dd>같은 조건의 VAL typed MAE · 고정 seed 평균</dd><dt>TEST</dt><dd>{permittedTest(c)?'선정 모델 확인용 평가 완료':'전체 준비·선정 후 평가'}</dd></dl><Link className="fh-text-link" to={forecastHubHref('selection',search)}>조건별 선정 근거 <ArrowRight size={13}/></Link></>:<OceanEmptyState>선정이 아직 동결되지 않았습니다. 현재 VAL 점수를 최종 선정으로 표시하지 않습니다.</OceanEmptyState>}</OceanPanel></div>
    <div className="fh-chart-grid"><OceanPanel title={`${hub.targetLabel} · ${label} 비교`} icon={<ChartColumn/>}><MetricBarChart rows={bar} label={label} signed={metric==='bias'||metric==='skill'} unit={unit}/>{metric==='bias'&&d.target_type==='VECTOR'&&<p className="fh-note">수치 벡터는 성분별 편향을 표에서 확인합니다. 일반적인 부호 하나로 합치지 않습니다.</p>}</OceanPanel><OceanPanel title="Validation과 TEST · 같은 모델 설정" icon={<ShieldCheck/>}>{permittedTest(c)?<div className="fh-validation-test-bars"><h3>Validation · 선정 구간</h3><MetricBarChart rows={pairedMetricRows(c,rawSelected,s.nodeIndex,s.horizonHours,metric,'VALIDATION')} label={'VAL '+label} signed={metric==='bias'||metric==='skill'} unit={unit}/><h3>TEST · 고정 선정 확인</h3><MetricBarChart rows={pairedMetricRows(c,rawSelected,s.nodeIndex,s.horizonHours,metric,'TEST')} label={'TEST '+label} signed={metric==='bias'||metric==='skill'} unit={unit}/><p className="fh-note">시간 구간별 별도 평가 모집단입니다. TEST 수치로 선정 모델을 바꾸지 않습니다.</p></div>:<div className="fh-locked-panel"><LockKeyhole size={24}/><span><strong>TEST 평가 전 · 잠김</strong>현재는 실제 Validation 결과를 확인할 수 있습니다. 전체 원천 준비와 고정 선정이 끝나면 TEST 결과를 별도로 제공합니다.</span></div>}</OceanPanel></div>
    <p className="fh-evidence-note">정확도·안정성·해석성의 임의 정규화 점수는 생성하지 않습니다. 실제 오차 지표와 학습·평가 기록으로 판단하세요. <Link to={forecastHubHref('simulation',search)}>선택 조건의 실측·예측 비교 →</Link></p>
  </>;
}
