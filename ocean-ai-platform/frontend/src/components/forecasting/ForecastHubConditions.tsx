import {Database,SlidersHorizontal} from 'lucide-react';
import type {ForecastingHubModel} from '../../data/useForecastingHub';
import type {HubDataset,HubOption} from '../../data/forecastingHub';
import {permittedTest,sourceLabel} from '../../data/forecastingHub';

export default function ForecastHubConditions({hub}:{hub:ForecastingHubModel}){
  const {selection:s,campaign:c,selectedDataset:d}=hub;
  const sources=[...new Set<string>((hub.context?.channels||[]).filter((row:any)=>!s.item||row.item===s.item).map((row:any)=>row.source))].sort();
  const datasets=hub.datasets as HubDataset[],items=hub.items as HubOption[];
  const options=datasets.some(row=>row.caseId===d?.caseId)?datasets:d?[d,...datasets]:datasets;
  const stationLabel=(code:string)=>hub.stations.find(row=>row.value===code)?.label||code;
  const datasetLabel=(row:HubDataset)=>`${row.targetLabel} · ${row.nodeIds.length===1?stationLabel(row.nodeIds[0]):row.nodeIds.length+'개 관측소'} · ${row.window?.start?.slice(0,7).replace('-','.')}–${row.window?.end?.slice(0,7).replace('-','.')} 미만`;
  return <section className="fh-filters fh-global-conditions" aria-label="모델 연구 조회 조건">
    <div className="fh-filter-title"><SlidersHorizontal size={18}/><strong>비교 조건</strong></div>
    <label>관측항목<select aria-label="예측 연구 관측항목" value={s.item} onChange={e=>hub.actions.select({item:e.target.value})}><option value="">전체 항목</option>{items.map(row=><option key={row.value} value={row.value}>{row.label}</option>)}</select></label>
    <label className="fh-dataset-field">비교 자료 · 학습기간<select aria-label="예측 연구 비교 자료" value={d?.caseId||''} onChange={e=>hub.actions.select({caseId:e.target.value})}><option value="">비교 자료 선택</option>{options.map(row=><option key={row.caseId} value={row.caseId}>{datasetLabel(row)}</option>)}</select></label>
    <label>비교 관측소<select aria-label="예측 연구 비교 관측소" value={s.nodeIndex} disabled={!c} onChange={e=>hub.actions.select({nodeIndex:Number(e.target.value)})}>{c?c.dataset.node_ids.map((code:string,index:number)=><option key={code} value={index}>{hub.stations.find(row=>row.value===code)?.label||code}</option>):<option value="0">저장 결과 선택 후</option>}</select></label>
    <label>예측시간<select aria-label="예측 연구 예측시간" value={s.horizonHours} disabled={!c} onChange={e=>hub.actions.select({horizonHours:Number(e.target.value)})}>{c?c.dataset.horizons_minutes.map((minutes:number)=><option key={minutes} value={minutes/60}>{minutes>=1440?`${minutes/1440}일`:`${minutes/60}시간`}</option>):<option value={s.horizonHours}>{s.horizonHours}시간</option>}</select></label>
    <label>평가 구간<select aria-label="예측 연구 평가 구간" value={s.split} onChange={e=>hub.actions.select({split:e.target.value as 'VALIDATION'|'TEST'})}><option value="VALIDATION">Validation · 선정 근거</option><option value="TEST" disabled={!permittedTest(c)}>TEST · {permittedTest(c)?'고정 선정 확인':'평가 전 잠김'}</option></select></label>
    <div className="fh-condition-footer"><span><Database size={12}/>{d?`${d.targetLabel} · ${c?stationLabel(c.dataset.node_ids[s.nodeIndex]):d.nodeIds.length+'개 관측소'} · ${s.horizonHours}시간 · ${s.split}`:'관측항목과 비교 자료를 선택하세요.'}</span><details className="fh-advanced-conditions"><summary>상세 조건</summary><div className="fh-advanced-grid">
      <label>결과 판본<select aria-label="예측 연구 결과 판본" value={s.originMode} onChange={e=>hub.actions.select({originMode:e.target.value as 'EXPANSION'|'COMPLETED_FUSION'})}><option value="COMPLETED_FUSION">완료 기준 실험 · {hub.referenceDatasets.length}개</option><option value="EXPANSION">전체 항목·관측소 확장 실행</option></select></label>
      <label>원천<select aria-label="예측 연구 원천" value={s.source} onChange={e=>hub.actions.select({source:e.target.value})}><option value="">전체 원천</option>{sources.map(value=><option key={value} value={value}>{sourceLabel(value)}</option>)}</select></label>
      <label>비교 자료 검색용 관측소<select aria-label="예측 연구 관측소 필터" value={s.station} onChange={e=>hub.actions.select({station:e.target.value})}><option value="">전체 관측소</option>{hub.stations.map(row=><option key={row.value} value={row.value}>{row.label} ({row.value})</option>)}</select></label>
      <label>학습 단계<select aria-label="예측 연구 학습 단계" value={s.stage} disabled={s.originMode==='COMPLETED_FUSION'} onChange={e=>hub.actions.select({stage:e.target.value as 'CLASSICAL'|'DEEP'})}>{s.originMode==='COMPLETED_FUSION'?<option value={s.stage}>기준선·고전·신경망 고정 비교</option>:<><option value="CLASSICAL">기준선·고전 모델</option><option value="DEEP">신경망 심화·기준선 참조</option></>}</select></label>
      {s.originMode==='EXPANSION'&&<div className="fh-inline-actions"><button type="button" aria-label="이전 예측 비교 자료 페이지" disabled={hub.casePage.index<=0} onClick={()=>hub.actions.setCasePage(hub.casePage.index-1)}>이전</button><span>자료 {hub.casePage.index+1} / {hub.casePage.totalPages||1} · {hub.casePage.total.toLocaleString('ko-KR')}건</span><button type="button" aria-label="다음 예측 비교 자료 페이지" disabled={hub.casePage.index+1>=hub.casePage.totalPages} onClick={()=>hub.actions.setCasePage(hub.casePage.index+1)}>다음</button></div>}
      {d&&<p className="fh-note">{d.source} · {d.protocolId} · {d.datasetId||'자료 준비 중'}<br/>{d.nodeIds.join(' · ')} · {hub.unitLabel}</p>}
    </div></details></div>
  </section>;
}
