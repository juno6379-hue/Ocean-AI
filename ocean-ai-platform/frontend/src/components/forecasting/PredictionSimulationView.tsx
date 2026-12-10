import {Activity,BarChart3,Download,FileText,Play,ShieldCheck} from 'lucide-react';
import {Link} from 'react-router-dom';
import {OceanEmptyState,OceanPanel} from '../OceanWorkspace';
import type {ForecastingHubModel} from '../../data/useForecastingHub';
import {EvidenceHistogram,EvidenceLinePlot,EvidenceStatList} from './ForecastingEvidencePlots';
import {evidenceColors,evidenceModelLabel,evidenceNumber} from './ForecastingEvidenceValues';

export default function PredictionSimulationView({hub}:{hub:ForecastingHubModel}){
 const {selection:s,selectedDataset:d,packet,rows}=hub;
 const completed=hub.models.filter((m:any)=>m.status==='SUCCEEDED'),selected=completed.filter((m:any)=>s.modelIds.includes(m.model_id));
 const current=selected[0],metric=hub.metrics.find(m=>m.modelId===current?.model_id),residuals=rows.map((r:any)=>current?r.display_errors[current.model_id]:null);
 const series=[{key:'actual',label:'실측값',color:evidenceColors[0],value:(r:any)=>r.display_actual},...selected.map((m:any,i:number)=>({key:m.model_id,label:evidenceModelLabel(m),color:evidenceColors[(i+1)%evidenceColors.length],dashed:true,value:(r:any)=>r.display_predictions[m.model_id]}))];
 const testReady=hub.campaign?.selection_frozen===true&&hub.campaign?.test_evaluated===true,canCompare=!!hub.campaign&&selected.length>0&&selected.length<=30&&!hub.comparison.loading&&(s.split!=='TEST'||testReady);
 const toggle=(id:string)=>hub.actions.select({modelIds:s.modelIds.includes(id)?s.modelIds.filter(v=>v!==id):[...s.modelIds,id].slice(0,30)});
 return <div className="fh-simulation-view">
  <div className="fh-simulation-toolbar"><div><strong>실제 저장 모델·예측 재현</strong><p>선택한 평가 구간을 다시 확인합니다. 새 미래 예측과 구분됩니다.</p></div><label>표시 모델<select aria-label="시뮬레이션 표시 모델" value={current?.model_id||''} onChange={e=>hub.actions.select({modelIds:[e.target.value]})}><option value="" disabled>저장 모델 선택</option>{completed.map((m:any)=><option key={m.model_id} value={m.model_id}>{evidenceModelLabel(m)}</option>)}</select></label><button className="ocean-primary-button" disabled={!canCompare} onClick={()=>void hub.actions.compare()}><Play size={16}/>{hub.comparison.loading?'실제 저장 예측 확인 중…':'저장 예측 재현'}</button></div>
  <details className="fh-model-picker"><summary>비교 모델 추가 · {selected.length}개 선택</summary><div className="fh-model-choices" aria-label="시뮬레이션 비교 모델">{completed.map((m:any)=><label key={m.model_id}><input type="checkbox" checked={s.modelIds.includes(m.model_id)} disabled={!s.modelIds.includes(m.model_id)&&s.modelIds.length>=30} onChange={()=>toggle(m.model_id)}/>{evidenceModelLabel(m)}{m.group_id===hub.selectedGroupId&&<span className="ocean-badge">Validation 선정</span>}</label>)}</div></details>
  {d?.targetType!=='SCALAR'&&d&&<div className="ocean-toolbar"><label>표시 성분<select aria-label="시뮬레이션 표시 성분" value={s.component} onChange={e=>hub.actions.select({component:e.target.value as typeof s.component})}><option value="FIRST">{d.targetType.startsWith('CIRCULAR')?'방향각':'수치 X 성분'}</option>{!d.targetType.startsWith('CIRCULAR')&&<><option value="SECOND">수치 Y 성분</option><option value="MAGNITUDE">벡터 크기</option><option value="ANGLE">조건부 수치 방향</option></>}</select></label><p>방향과 수치 벡터의 기준은 원천 계약 범위입니다. 물리 동·북 방향 승인을 뜻하지 않습니다.</p></div>}
  {hub.comparison.error&&<p role="alert">{hub.comparison.error}</p>}
  <div className="fh-simulation-grid">
   <OceanPanel title="실측 vs 예측 시계열" icon={<Activity/>} className="fh-analysis-wide"><p className="fh-context-note">{hub.targetLabel} · {d?.nodeIds[s.nodeIndex]||'관측소 선택'} · {s.horizonHours}시간 목표 · {s.split==='TEST'?'동결 TEST':'Validation'} · {hub.unitLabel}</p><EvidenceLinePlot rows={rows} series={series} label="실제 저장 모델 예측 재현 시계열" unit={hub.unitLabel}/></OceanPanel>
   <OceanPanel title="예측 성능 지표" icon={<BarChart3/>} className="fh-metrics-panel">
    <p className="fh-context-note">{current?evidenceModelLabel(current):'비교 모델 선택'} · 전체 고정 {s.split==='TEST'?'TEST':'Validation'} 모집단</p>
    <dl className="fh-summary-list">{[['RMSE',metric?.rmse],['MAE',metric?.mae],['Bias',metric?.bias],['R²',metric?.r2],['Skill vs 유지 기준선',metric?.skill]].map(([label,value])=><div key={String(label)}><dt>{label}</dt><dd>{evidenceNumber(value)}</dd></div>)}<div><dt>동일 평가 표본</dt><dd>{metric?.samples?.toLocaleString()??'—'}개</dd></div></dl>
   </OceanPanel>
   <OceanPanel title="운영 활용 검토" icon={<ShieldCheck/>} className="fh-status-card">
    <strong className="ocean-badge amber">개발 검증 · 운영 승인 전</strong><ul className="fh-interpretation"><li>{testReady?'선정 동결 후 TEST 평가 완료':'TEST 평가 대기'}</li><li>저장 결과 재현과 실제 운영 적용을 구분합니다.</li><li>업무 수용 기준의 공식 검토가 필요합니다.</li></ul>
   </OceanPanel>
  </div>
  <div className="fh-three-panels">
   <OceanPanel title="예측 잔차 분석 · 예측 − 실측" icon={<BarChart3/>}><EvidenceHistogram values={residuals} label="실제 예측 잔차 빈도" color="#54aaff"/><EvidenceStatList values={residuals} label="표시 잔차 통계"/></OceanPanel>
   <OceanPanel title="동일 목표시각의 실측·예측 근거" icon={<Activity/>}>
    {packet?<div className="ocean-table-scroll"><table className="ocean-table"><thead><tr><th>예측 기준 / 목표시각</th><th>실측</th><th>예측</th><th>잔차</th></tr></thead><tbody>{rows.slice(0,6).map((r:any)=><tr key={r.pair_id}><td>{r.origin_time}<small>→ {r.target_time}</small></td><td>{evidenceNumber(r.display_actual)}</td><td>{evidenceNumber(current?r.display_predictions[current.model_id]:null)}</td><td>{evidenceNumber(current?r.display_errors[current.model_id]:null)}</td></tr>)}</tbody></table></div>:<OceanEmptyState>저장 예측을 조회하면 같은 정답 시각의 근거를 표시합니다.</OceanEmptyState>}
   </OceanPanel>
   <OceanPanel title="예측 결과 해석" icon={<FileText/>}>
    <ul className="fh-interpretation"><li>{current?evidenceModelLabel(current):'실제 모델을 선택해 주세요.'}</li><li>{typeof metric?.skill==='number'?`관측값 유지 기준선 대비 오차 ${evidenceNumber(Math.abs(metric.skill)*100,2)}% ${metric.skill>0?'감소':metric.skill<0?'증가':'동일'}`:'실제 비교 지표 조회 전입니다.'}</li><li>선정은 관측소·예측시간별 검증 구간의 결과를 따릅니다.</li></ul>
   </OceanPanel>
  </div>
  <OceanPanel title="현재 재현 조회 기록" icon={<FileText/>}>
   {packet?<><table className="ocean-table"><thead><tr><th>구간</th><th>관측항목 · 원천 코드</th><th>예측시간</th><th>모델</th><th>표시 / 전체 표본</th><th>결과 범위</th></tr></thead><tbody><tr><td>{s.split==='TEST'?'동결 TEST':'Validation'}</td><td>{hub.targetLabel} · {d?.nodeIds[s.nodeIndex]}</td><td>{s.horizonHours}시간</td><td>{selected.length}개 실제 저장 모델</td><td>{rows.length} / {packet.total_rows}</td><td>저장 평가 재현 · 운영 배포 없음</td></tr></tbody></table><div className="ocean-toolbar"><button disabled={hub.comparison.offset===0||hub.comparison.loading} onClick={()=>void hub.actions.compare({offset:Math.max(0,hub.comparison.offset-hub.comparison.limit)})}>이전 표본</button><button disabled={!hub.comparison.hasMore||hub.comparison.loading} onClick={()=>void hub.actions.compare({offset:hub.comparison.offset+rows.length})}>다음 표본</button><button onClick={()=>hub.actions.exportComparison('csv')}><Download size={14}/>결과 CSV 저장</button><button onClick={()=>hub.actions.exportComparison('json')}><FileText size={14}/>근거 JSON 저장</button></div></>:<OceanEmptyState>완료된 실제 조회 기록이 없습니다. 저장 예측 재현을 실행해 주세요.</OceanEmptyState>}
   <p className="fh-context-note">브라우저에서 생성한 가상의 실행 이력을 보관하지 않습니다. 현재 선택된 검증 응답만 내려받습니다. <Link to="/forecasting?workspace=lab">별도 개발 학습·미래 예측 실험실 →</Link></p>
  </OceanPanel>
  <details className="fh-evidence-details"><summary>분석 범위·계산 근거</summary><p>성능 지표는 표시 페이지의 부분 통계가 아닌 선택 모델·관측소·지평의 전체 평가 수치입니다. 방향의 R²와 벡터의 단일 Bias는 정의되지 않으면 —로 표시합니다. 순환 잔차는 ±180°의 최단 각도 차이며 공백을 미래 이웃값으로 채우지 않습니다. 방향 곡선은 359°→1°를 359°→361°로 연속 표시할 수 있으며 원문 성분은 다운로드에 보존합니다.</p><p>실제 95% 예측구간이 저장되지 않아 음영을 생성하지 않습니다. 블록 bootstrap의 성능 신뢰구간은 개별 관측값 예측구간이 아닙니다. 고·저조/급변의 검증된 사건 정답이 없어 임의 사건을 만들지 않습니다. 새로운 미래 추론·재학습·배포는 이 화면에서 실행하지 않습니다.</p></details>
 </div>;
}
