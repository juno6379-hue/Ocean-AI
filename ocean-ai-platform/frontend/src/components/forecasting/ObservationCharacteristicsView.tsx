import {Activity,BarChart3,CalendarDays,FlaskConical,MapPin,Thermometer,Waves} from 'lucide-react';
import {OceanEmptyState,OceanPanel} from '../OceanWorkspace';
import type {ForecastingHubModel} from '../../data/useForecastingHub';
import {projection} from '../../data/fusionModels';
import {EvidenceHistogram,EvidenceLinePlot,EvidenceStatList} from './ForecastingEvidencePlots';
import {evidenceColors,evidenceModelLabel,evidenceNumber,exactLagCorrelation} from './ForecastingEvidenceValues';

export default function ObservationCharacteristicsView({hub}:{hub:ForecastingHubModel}){
 const {selectedDataset:d,selection:s,packet,rows}=hub,kind=d?.targetType||'SCALAR',angular=kind.startsWith('CIRCULAR')||s.component==='ANGLE';
 const actuals=packet?.rows.map((r:any)=>projection(r.actual,kind,s.component))||[];
 const selected=hub.models.filter((m:any)=>s.modelIds.includes(m.model_id));
 const series=[{key:'actual',label:'실측값',color:evidenceColors[0],value:(r:any)=>r.display_actual},...selected.map((m:any,i:number)=>({key:m.model_id,label:evidenceModelLabel(m),color:evidenceColors[(i+1)%evidenceColors.length],dashed:true,value:(r:any)=>r.display_predictions[m.model_id]}))];
 const marine=[{label:'조위',codes:['TIDE_LEVEL_OTT','TIDE_LEVEL_VEGA','TIDE_LEVEL_LASER','TIDE_LEVEL_MIROS','TIDE_LEVEL_VEGA_2','TIDE_LEVEL_LASER_1','TIDE_LEVEL_WLS','IOSLM.TD','GOWHM_Hlat1','SOWHM_Hlat1','TIDE','OTT','dt_tide1'],icon:Waves,text:'바다 높이의 시간 변동'},{label:'수온',codes:['WATER_TEMP','WTP'],icon:Thermometer,text:'해수 온도의 변화'},{label:'염분',codes:['SALINITY','SAL'],icon:FlaskConical,text:'해수 염분의 변화'},{label:'해수유동',codes:['CURRENT_SPEED','CURRENT_DIRECT'],icon:Activity,text:'실제 유속·방향 원천'}];
 return <div className="fh-characteristics-view">
  <div className="fh-item-cards">{marine.map(({label,codes,icon:Icon,text})=>{const option=hub.items.find((i:any)=>i.value===s.item&&codes.includes(i.value))||codes.map(code=>hub.items.find((i:any)=>i.value===code)).find(Boolean);return <button key={label} className={option&&s.item===option.value?'active':''} disabled={!option} onClick={()=>option&&hub.actions.select({item:option.value})}><Icon size={25}/><span><strong>{label}</strong><small>{option?option.label:text+' · 보유 항목 없음'}</small></span>{option&&<span aria-hidden="true">✓</span>}</button>;})}</div>
  <div className="fh-characteristics-grid">
   <OceanPanel title="시계열 패턴" icon={<Activity/>} className="fh-analysis-wide" action={<button disabled={!hub.campaign||!s.modelIds.length||hub.comparison.loading} onClick={()=>void hub.actions.compare()}>{hub.comparison.loading?'실제 자료 조회 중…':'저장 실측·예측 조회'}</button>}>
    <p className="fh-context-note">{hub.targetLabel} · {hub.stations.find(n=>n.value===d?.nodeIds[s.nodeIndex])?.label||d?.nodeIds[s.nodeIndex]||'관측소 선택'} · {s.horizonHours}시간 목표 · {s.split==='TEST'?'동결 TEST':'Validation'} · {hub.unitLabel}</p>
    {hub.comparison.error&&<p role="alert">{hub.comparison.error}</p>}
    <EvidenceLinePlot rows={rows} series={series} label="관측 특성 실제 시계열" unit={hub.unitLabel}/>
    {packet&&<p className="fh-context-note">전체 비교 표본 {packet.total_rows.toLocaleString()}개 중 현재 {rows.length.toLocaleString()}개 표시</p>}
   </OceanPanel>
   <OceanPanel title="주기성·계절성 확인 근거" icon={<CalendarDays/>} className="fh-analysis-aside">
    <div className="ocean-table-scroll"><table className="ocean-table"><thead><tr><th>검토 항목</th><th>현재 확인 가능한 범위</th></tr></thead><tbody><tr><td>실제 보유 범위</td><td>{hub.coverage.start||'—'} ~ {hub.coverage.end||'—'}</td></tr><tr><td>표시 구간</td><td>{packet?`${rows[0]?.target_time||'—'} ~ ${rows.at(-1)?.target_time||'—'}`:'실제 비교 자료 조회 전'}</td></tr><tr><td>계절성</td><td>선택 페이지로 장기 계절성을 확정할 수 없습니다.</td></tr><tr><td>모델 연결</td><td>실제 검증 구간의 성능으로 후보를 비교합니다.</td></tr></tbody></table></div>
   </OceanPanel>
  </div>
  <div className="fh-three-panels">
   <OceanPanel title="정확한 시각의 자기상관" icon={<Activity/>}>
    {angular?<OceanEmptyState>방향각을 일반 선형 상관으로 계산하지 않습니다. 순환 상관 계약을 별도로 검토해야 합니다.</OceanEmptyState>:rows.length?<table className="ocean-table"><thead><tr><th>시간 간격</th><th>일치 표본 쌍</th><th>상관계수</th></tr></thead><tbody>{[1,6,24].map(h=>{const r=exactLagCorrelation(rows,h);return <tr key={h}><td>{h}시간</td><td>{r.pairs}쌍</td><td>{evidenceNumber(r.value)}</td></tr>;})}</tbody></table>:<OceanEmptyState>실제 시각이 일치하는 표시 표본을 조회한 뒤 계산합니다.</OceanEmptyState>}
   </OceanPanel>
   <OceanPanel title="실측값 분포 특성" icon={<BarChart3/>}><EvidenceHistogram values={actuals} label="실측값 분포" angular={angular}/><EvidenceStatList values={actuals} angular={angular}/></OceanPanel>
   <OceanPanel title="공간·입력 특성" icon={<MapPin/>}>
    {d?<dl className="fh-summary-list"><div><dt>포함 원천 코드</dt><dd>{d.nodeIds.length}개</dd></div><div><dt>선택 원천 코드</dt><dd>{d.nodeIds[s.nodeIndex]||'—'}</dd></div><div><dt>결합 입력</dt><dd>{d.featureIds.length}개</dd></div><div><dt>공간 보간 지도</dt><dd>계산 결과 없음</dd></div></dl>:<OceanEmptyState>관측항목과 실제 비교 자료를 선택해 주세요.</OceanEmptyState>}
   </OceanPanel>
  </div>
  <OceanPanel title="관측 특성 해석 요약" icon={<FlaskConical/>}>
   <table className="ocean-table"><thead><tr><th>대상</th><th>현재 근거</th><th>분석 시 유의점</th></tr></thead><tbody><tr><td>{hub.targetLabel}</td><td>{packet?`실제 저장 관측 ${packet.total_rows.toLocaleString()}개와 선택 모델의 동일 정답 모집단`:'선택한 원천의 입력·저장 모델 확인 전'}</td><td>{angular?'방향은 순환각으로 비교하며 359°와 1°의 차이는 2°입니다.':'선택된 평가 모집단의 실제 수치 분포입니다. 승인되지 않은 물리 단위 변환을 하지 않습니다.'}</td></tr><tr><td>계절·장기·공간</td><td>충분한 자료 범위와 별도 검증 필요</td><td>단일 페이지의 변화만으로 원인·주기·최적 모델을 확정하지 않습니다.</td></tr></tbody></table>
  </OceanPanel>
  <details className="fh-evidence-details"><summary>분석 범위·계산 근거</summary><p>분포와 자기상관은 현재 표시 표본에서 계산합니다. 자기상관은 정확한 목표시각의 쌍만 사용하며 공백을 압축·보간하지 않습니다. 다변량 원문이 없는 비교 응답으로 변수간 상관을 만들지 않습니다. 방향 곡선은 359°→1°를 연속해서 읽도록 359°→361°로 표시할 수 있으며 원문 성분은 다운로드에 보존합니다.</p><p>{hub.coverage.spanLabel}. 장기 주기·계절성 판정, 상관 실측 다변량, 공간 보간은 별도 입력과 검증이 필요합니다. 승인되지 않은 원천 단위·시간대·센서 연속성을 추정하지 않습니다.</p></details>
 </div>;
}
