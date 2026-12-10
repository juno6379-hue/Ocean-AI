import {Award,BarChart3,CalendarDays,ChartLine,FlaskConical,Info} from 'lucide-react';
import {Link} from 'react-router-dom';
import {OceanEmptyState,OceanPanel} from '../OceanWorkspace';
import type {ForecastingHubModel} from '../../data/useForecastingHub';
import {EvidenceTrainingPlot} from './ForecastingEvidencePlots';
import {evidenceModelLabel,evidenceNumber} from './ForecastingEvidenceValues';

export default function TrainingPeriodView({hub}:{hub:ForecastingHubModel}){
 const d=hub.selectedDataset,s=hub.selection,w=d?.window;
 const models=hub.models.filter((m:any)=>m.status==='SUCCEEDED'),selected=models.find((m:any)=>s.modelIds.includes(m.model_id));
 const node=d?.nodeIds[s.nodeIndex],trace=selected?.training_summary?.node_summaries?.find((v:any)=>v.node_id===node)||selected?.training_summary?.node_summaries?.[0];
 const summary=trace?.training_summary||{},history=trace?.history_preview||[],directFit=summary.actual_epochs===0;
 const total=['TRAIN','VALIDATION','TEST'].reduce((n,k)=>n+(typeof d?.splitCounts[k]==='number'?d.splitCounts[k]:0),0);
 const segments=w?[{key:'TRAIN',label:'TRAIN',start:w.start,end:w.train_end,color:'#1689ff'},{key:'VALIDATION',label:'Validation',start:w.train_end,end:w.validation_end,color:'#7db7fc'},{key:'TEST',label:'TEST',start:w.validation_end,end:w.end,color:'#b099ff'}]:[];
 return <div className="fh-training-period-view">
  <div className="fh-period-grid">
   <OceanPanel title="학습 수렴" icon={<ChartLine/>} className="fh-analysis-wide" action={<select aria-label="학습기간 모델" value={selected?.model_id||''} onChange={e=>hub.actions.select({modelIds:[e.target.value]})}><option value="" disabled>저장 모델 선택</option>{models.map((m:any)=><option key={m.model_id} value={m.model_id}>{evidenceModelLabel(m)}</option>)}</select>}>
    {selected&&directFit?<div className="fh-fit-summary"><strong>{evidenceModelLabel(selected)}</strong><dl className="fh-summary-list"><div><dt>적합 방식</dt><dd>TRAIN 자료로 직접 적합</dd></div><div><dt>실제 적합 시간</dt><dd>{evidenceNumber(selected.elapsed_seconds,2)}초</dd></div><div><dt>학습 표본</dt><dd>{evidenceNumber(selected.train_rows,0)}개</dd></div><div><dt>반복 학습</dt><dd>학습 반복 없음</dd></div></dl></div>:<EvidenceTrainingPlot history={history}/>}
    {trace&&!directFit&&<p className="fh-context-note">실제 반복 {evidenceNumber(summary.actual_epochs,0)}회 · 최적 저장 시점 {evidenceNumber(summary.best_epoch,0)}회 · {summary.stop_reason==='VALIDATION_PATIENCE'?'검증 개선 대기로 종료':summary.stop_reason||'종료 사유 확인'}</p>}
   </OceanPanel>
   <OceanPanel title="학습기간 검토 근거" icon={<Award/>} className="fh-analysis-aside">
    <table className="ocean-table"><thead><tr><th>구분</th><th>선택 원천의 실제 근거</th></tr></thead><tbody><tr><td>보유시각 범위</td><td>{hub.coverage.start||'—'} ~ {hub.coverage.end||'—'}<small>{hub.coverage.spanLabel}</small></td></tr><tr><td>요청 TRAIN 창</td><td>{w?`${w.start} ~ ${w.train_end}`:'비교 사례 선택 전'}<small>끝 경계 미포함. 실제 유효 학습일과 동일하지 않습니다.</small></td></tr><tr><td>실제 TRAIN 원점</td><td>{typeof d?.splitCounts.TRAIN==='number'?`${d.splitCounts.TRAIN.toLocaleString()}개`:'숫자 입력 준비 전'}</td></tr><tr><td>권장 학습기간</td><td>동일 모집단의 기간 sweep 미실행 · 아직 산출할 수 없습니다.</td></tr></tbody></table>
   </OceanPanel>
  </div>
  <div className="fh-three-panels">
   <OceanPanel title="모델별 실제 적합 기록" icon={<BarChart3/>}>
    {models.length?<div className="ocean-table-scroll"><table className="ocean-table"><thead><tr><th>모델</th><th>실제 TRAIN 원점</th><th>적합 시간</th></tr></thead><tbody>{models.filter((m:any)=>s.modelIds.includes(m.model_id)).slice(0,30).map((m:any)=><tr key={m.model_id}><td>{evidenceModelLabel(m)}</td><td>{evidenceNumber(m.train_rows,0)}</td><td>{evidenceNumber(m.elapsed_seconds,2)}초{m.reference_stage&&<small>이전 단계 저장 참조 · 재학습 아님</small>}</td></tr>)}</tbody></table></div>:<OceanEmptyState>실제 저장 모델의 적합 기록을 준비 중입니다.</OceanEmptyState>}
    <p className="fh-context-note">모델 학습시간은 데이터 기간 확장에 따른 성능 향상률이 아닙니다.</p>
   </OceanPanel>
   <OceanPanel title="표준화·선정·종료 기준" icon={<FlaskConical/>}>
    <dl className="fh-summary-list"><div><dt>표준화</dt><dd>{summary.preprocessing_fit==='TRAIN_ONLY'?'학습 자료만 사용':selected?'저장 설정 확인':'모델 선택 전'}</dd></div><div><dt>저장 모델 선택</dt><dd>{summary.checkpoint_selection==='VALIDATION_ONLY'||summary.checkpoint_monitor==='VALIDATION_ONLY'?'검증 손실 기준':directFit?'직접 적합 · 반복 없음':'저장 설정 확인'}</dd></div><div><dt>최대 반복</dt><dd>{directFit?'해당 없음':evidenceNumber(hub.campaign?.protocol?.max_epochs,0)+'회'}</dd></div></dl>
   </OceanPanel>
   <OceanPanel title="구간별 실제 학습·평가 표본" icon={<CalendarDays/>}>
    {d?<div className="fh-origin-bars">{segments.map(seg=>{const count=d.splitCounts[seg.key],closed=seg.key==='TEST'&&!hub.campaign?.test_evaluated;return <div key={seg.key}><span>{seg.label}</span><span className="fh-origin-track"><i style={{background:seg.color,width:!closed&&total>0&&typeof count==='number'?`${count/total*100}%`:'0%'}}/></span><strong>{closed?'평가 대기':typeof count==='number'?count.toLocaleString():'—'}</strong></div>;})}</div>:<OceanEmptyState>실제 입력 분할이 준비된 사례를 선택해 주세요.</OceanEmptyState>}
   </OceanPanel>
  </div>
  <div className="fh-period-grid">
   <OceanPanel title="학습기간별 해석" icon={<Info/>}>
    <ul className="fh-interpretation"><li>현재 관측자료의 보유 범위와 실제 입력 통과 표본, 요청 학습창을 각각 확인합니다.</li><li>짧은 개발 프로토콜은 10년 이상 학습 또는 계절 전체 검증으로 승격하지 않습니다.</li><li>기간 효과 비교는 같은 TEST·항목·원천·관측소·지평을 고정한 별도 실험이 필요합니다.</li></ul><Link to="/forecasting?workspace=long-term">10년 이상 조위 장기 계획·실행 근거 보기 →</Link>
   </OceanPanel>
   <OceanPanel title="현재 실험의 시간순 분할" icon={<CalendarDays/>}>
    {segments.length?<div className="fh-split-timeline">{segments.map(seg=><div key={seg.key} style={{borderColor:seg.color}}><strong style={{color:seg.color}}>{seg.label}</strong><span>{seg.start?.replace('T',' ')} ~</span><span>{seg.end?.replace('T',' ')} 미포함</span><small>{typeof d?.splitCounts[seg.key]==='number'?`${d.splitCounts[seg.key].toLocaleString()}개 고정 origin`:'실제 표본 준비 전'}</small></div>)}</div>:<OceanEmptyState>선택한 실제 비교 사례의 시간 분할을 확인한 뒤 표시합니다.</OceanEmptyState>}
   </OceanPanel>
  </div>
  <details className="fh-evidence-details"><summary>분석 범위·계산 근거</summary><p>학습 수렴은 실제 epoch별 저장 손실이며 학습기간 길이별 재학습 sweep이 아닙니다. 동일 모집단에서 학습기간만 바꾼 실험이 없어 1·5·10·20년 성능선과 최적 학습기간은 미산정입니다. 저장 손실 이력은 {history.length} / {evidenceNumber(trace?.history_rows,0)}개, 실제 seed는 {hub.campaign?.protocol?.seeds?.join(' · ')||'미선택'}입니다.</p><p>표본 수는 고정 예측 원점 수이며 원문 행 수나 독립 센서 수가 아닙니다. 최대 반복 도달은 충분한 수렴을 보장하지 않습니다. 원천 시계를 그대로 표시하며 시간대·센서 유효기간을 승인한 것은 아닙니다.</p></details>
 </div>;
}
