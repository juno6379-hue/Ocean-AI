import {useEffect,useState} from 'react';
import {Link,useSearchParams} from 'react-router-dom';
import {Activity,Database,Server,Clock,Users,RefreshCw,Workflow,Layers,TriangleAlert,FileText,ArrowDown,CheckCircle2,Search} from 'lucide-react';
import {API_BASE_URL,apiFetch} from '../api/client';
import {countMetric,percentMetric,finiteMetric} from '../data/metricPresentation';
import {OceanPageHeader,OceanStatCard,OceanPanel} from './OceanWorkspace';
import '../styles/operationsDocuments.css';

const labels:Record<string,string>={RESPONDING:'현재 응답',REACHABLE:'연결 확인',AVAILABLE:'조회 가능',CHECK_FAILED:'확인 실패'};
const displayState=(state:string)=>labels[state]||state;
const timeInput=(date:Date)=>date.toISOString().slice(0,16);
const stateClass=(state:string)=>state==='CHECK_FAILED'?'ops-status ops-status-rose':'ops-status ops-status-emerald';
export default function ServiceWorkspace(){
 const [search,setSearch]=useSearchParams();
 const keyword=search.get('q')||'';
 const setKeyword=(value:string)=>setSearch(current=>{const next=new URLSearchParams(current);if(value)next.set('q',value);else next.delete('q');return next;},{replace:true});
 const [window,setWindow]=useState(()=>({from:timeInput(new Date(Date.now()-86400000)),to:timeInput(new Date())}));
 const [draft,setDraft]=useState(window),[periodError,setPeriodError]=useState('');
 const [data,setData]=useState<any>(null),[error,setError]=useState(''),[loading,setLoading]=useState(false),[revision,setRevision]=useState(0),[auto,setAuto]=useState(false);
 const [level,setLevel]=useState('전체'),[service,setService]=useState(''),[selected,setSelected]=useState('api');
 const refresh=()=>setRevision(value=>value+1);
 const preset=(hours:number)=>{const next={from:timeInput(new Date(Date.now()-hours*3600000)),to:timeInput(new Date())};setDraft(next);setWindow(next);setPeriodError('');refresh();};
 useEffect(()=>{if(!auto)return;const id=setInterval(()=>{const next={...window,to:timeInput(new Date())};setDraft(next);setWindow(next);refresh();},60000);return()=>clearInterval(id);},[auto,window]);
 useEffect(()=>{const c=new AbortController();setData(null);setError('');setLoading(true);
  const q=new URLSearchParams({from_time:window.from+':00Z',to_time:window.to+':59Z'});
  apiFetch(`${API_BASE_URL}/service-monitoring/overview?${q}`,{signal:c.signal}).then(async r=>{if(!r.ok)throw new Error(`HTTP ${r.status}`);return r.json();})
   .then(d=>{if(!c.signal.aborted)setData(d);}).catch(e=>{if(!c.signal.aborted)setError(`서비스 점검 조회 실패: ${e.message}`);}).finally(()=>{if(!c.signal.aborted)setLoading(false);});
  return()=>c.abort();
 },[window,revision]);
 const services:any[]=data?.services||[],batches:any[]=data?.batches||[];
 const logs=(data?.logs||[]).filter((l:any)=>(level==='전체'||l.issue_level===level)&&(!service||l.service_name===service)&&`${l.service_name||''} ${l.station_name||''} ${l.issue_detail||''}`.toLowerCase().includes(keyword.toLowerCase()));
 const failed=services.filter(s=>s.state==='CHECK_FAILED'),current=services.find(s=>s.id===selected)||services[0];
 const requests=data?.http_requests;
 const capturedLatency=requests?.request_count===0?'평가대상 없음':finiteMetric(requests?.average_latency_ms)?`${requests.average_latency_ms.toLocaleString('ko-KR',{maximumFractionDigits:3})}`:loading?'조회 중':error?'조회 실패':'미측정';
 const requestRate=requests?.status==='AVAILABLE'?percentMetric(requests.error_rate_percent,requests.request_count):requests?.status==='NO_REQUESTS'?'평가대상 없음':loading?'조회 중':error?'조회 실패':'기간 밖';
 const logServices=[...new Set<string>((data?.logs||[]).map((l:any)=>l.service_name).filter(Boolean))];
 return <div className="ops-page ops-service">
  <OceanPageHeader eyebrow="SERVICE MONITORING" title="서비스 모니터링" description="서비스 연결 상태와 작업 원장, 업무 점검 기록을 한곳에서 확인하세요." assistant={{title:'서비스 운영 점검',text:'현재 연결 확인과 선택 기간의 기록을 함께 살펴봅니다. AI 장애 예측과 기간 가동률은 별도 검증이 필요합니다.',href:'/alerts'}} actions={<form className="ops-controls" onSubmit={event=>{event.preventDefault();if(!draft.from||!draft.to||draft.from>draft.to){setPeriodError('유효한 시작·종료 시각을 순서대로 입력하세요.');return;}setPeriodError('');setWindow({...draft});refresh();}}>
   <label>시작 (UTC)<input aria-label="업무 기록 시작 (UTC)" type="datetime-local" value={draft.from} onChange={e=>setDraft(value=>({...value,from:e.target.value}))}/></label>
   <label>종료 (UTC)<input aria-label="업무 기록 종료 (UTC)" type="datetime-local" value={draft.to} onChange={e=>setDraft(value=>({...value,to:e.target.value}))}/></label>
   <button type="submit"><RefreshCw size={13}/> 조회·점검</button>
   <div className="ops-period-shortcuts"><button type="button" onClick={()=>preset(1)}>최근 1시간</button><button type="button" onClick={()=>preset(24)}>최근 24시간</button></div>
  </form>}/>
  {periodError&&<p role="alert" className="ops-error">{periodError}</p>}
  <div className="ops-scope-bar"><span>연결 점검은 현재 · 기록 {window.from.replace('T',' ')} ~ {window.to.replace('T',' ')} UTC</span><label><input type="checkbox" checked={auto} onChange={e=>setAuto(e.target.checked)}/> 1분 자동 갱신</label></div>
  {loading&&<p role="status" className="ops-loading">서비스와 작업 원장을 점검하고 있습니다…</p>}{error&&<p role="alert" className="ops-error">{error}</p>}
  <div className="ops-kpis ops-kpis-six">
   <OceanStatCard label="포착 평균 API 응답" value={capturedLatency} unit={finiteMetric(requests?.average_latency_ms)&&requests?.request_count?'ms':undefined} note={`선택 기간에 포착한 응답 ${requests?countMetric(requests.request_count):'—'}건`} icon={<Activity size={23}/>} tone="blue"/>
   <OceanStatCard label="서비스 가동률" value="미산정" note="기간별 성공·실패 점검 원장 필요" icon={<Server size={23}/>} tone="emerald"/>
   <OceanStatCard label="포착 HTTP 오류율" value={requestRate} note={requests?`오류 ${countMetric(requests.error_count)} / 응답 ${countMetric(requests.request_count)}`:'현재 프로세스 응답 기준'} icon={<TriangleAlert size={23}/>} tone="rose"/>
   <OceanStatCard label="현재 연결 확인" value={data?`${services.length-failed.length} / ${services.length}`:'—'} note="이번 요청에서 점검한 서비스" icon={<Database size={23}/>} tone="cyan"/>
   <OceanStatCard label="배치 원장" value={data?batches.length:'—'} unit="개" note="각 원장의 상태·실행 시각 별도 확인" icon={<RefreshCw size={23}/>} tone="emerald"/>
   <OceanStatCard label="사용자 접속 수" value="미집계" note="실제 접속·종료 세션 원장 미연결" icon={<Users size={23}/>} tone="violet"/>
  </div>
  <div className="ops-main-grid ops-service-main">
   <OceanPanel title="서비스 의존성과 상태도" icon={<Workflow size={19}/>}><p className="ops-panel-note">구성 관계는 참고도이며 각 노드의 상태는 이번 연결 점검 결과입니다.</p><div className="ops-dependency-diagram"><div className="ops-user-node"><Users size={22}/><strong>사용자</strong><small>로컬 웹 브라우저</small></div><ArrowDown size={18} className="ops-flow-arrow"/><div className="ops-api-node"><Server size={21}/><strong>데이터 API</strong><small>현재 요청 응답</small></div><ArrowDown size={18} className="ops-flow-arrow"/><div className="ops-dependency-nodes">{services.map(s=><button type="button" key={s.id} aria-pressed={current?.id===s.id} onClick={()=>setSelected(s.id)}><Database size={20}/><strong>{s.name}</strong><span className={stateClass(s.state)}>{displayState(s.state)}</span></button>)}</div></div>{current&&<div className="ops-service-evidence"><strong>{current.name}</strong><p>{current.basis}</p><small>{current.latency_ms==null?'응답시간 미측정':`${current.latency_ms} ms · 이번 1회`}</small></div>}</OceanPanel>
   <OceanPanel title="최근 업무 점검 타임라인" icon={<Clock size={19}/>} action={<a href="#service-records">전체 기록 보기 →</a>}><div className="ops-inline-tabs">{['전체',...Object.keys(data?.level_counts||{})].map(l=><button type="button" aria-pressed={level===l} key={l} onClick={()=>setLevel(l)}>{l} {l==='전체'?data?.log_count??'—':data.level_counts[l]}</button>)}</div><div className="ops-timeline">{logs.slice(0,8).map((l:any)=><article key={l.service_log_id}><time>{l.check_time?.replace('T',' ').slice(0,16)}</time><div><span className="ops-status">{l.issue_level}</span><strong>{l.service_name} · {l.station_name}</strong><p>{l.issue_detail}</p></div></article>)}{data&&!logs.length&&<p className="ops-empty">선택 범위의 업무 기록이 없습니다. 연결 점검 결과는 서비스별 상태에서 확인하세요.</p>}</div></OceanPanel>
   <OceanPanel title="서비스별 상태 요약" icon={<Layers size={19}/>}><div className="ops-service-list">{services.map(s=><button type="button" key={s.id} aria-pressed={current?.id===s.id} onClick={()=>setSelected(s.id)}><CheckCircle2 size={17}/><strong>{s.name}</strong><span className={stateClass(s.state)}>{displayState(s.state)}</span><small>{s.latency_ms==null?'단일 점검':`${s.latency_ms} ms`}</small></button>)}</div><p className="ops-panel-note">확인 시각 {data?.checked_at||'조회 대기'}</p><p className="ops-panel-note">외부 지도 타일·실제 AI 추론·보고서 생성은 이 점검에 포함되지 않습니다.</p></OceanPanel>
  </div>
  <div className="ops-main-grid ops-service-bottom">
   <OceanPanel title="수집·문서·이전 배치 상태" icon={<RefreshCw size={19}/>}><div className="ops-batch-cards">{batches.map(b=><article key={b.name}><h3>{b.name}</h3><span className="ops-status">{b.reported_state||b.status}</span><p>{b.completed!=null?`${b.completed} / ${b.total??'분모 미등록'}`:'진척 분모 별도 확인'}</p><small>{b.reported_at||'원장 시각 미등록'}</small><details><summary>실행·원장 근거</summary><p>{b.process?.state} {b.pid?`· PID ${b.pid}`:''}</p><p>{b.process?.started_at}</p>{b.process?.start_matches===false&&<p className="ops-error">시작 시각 불일치 · PID 재사용 가능</p>}<p>{b.source_path}</p><p>OS lock은 이번 점검에서 확인하지 않았습니다.</p></details></article>)}</div></OceanPanel>
   <OceanPanel title="업무 점검 기록" icon={<FileText size={19}/>} className="ops-records-panel"><div id="service-records" className="ops-log-filters"><label><Search size={14}/><input aria-label="기록 검색" placeholder="서비스·관측소·내용 검색" value={keyword} onChange={e=>setKeyword(e.target.value)}/></label><select aria-label="기록 서비스" value={service} onChange={e=>setService(e.target.value)}><option value="">전체 서비스</option>{logServices.map(s=><option key={s}>{s}</option>)}</select><select aria-label="기록 등급" value={level} onChange={e=>setLevel(e.target.value)}><option>전체</option>{Object.keys(data?.level_counts||{}).map(l=><option key={l}>{l}</option>)}</select></div><div className="ops-scroll"><table className="ops-table"><thead><tr>{['시각 (UTC)','서비스/관측소','등급','내용'].map(h=><th key={h}>{h}</th>)}</tr></thead><tbody>{logs.map((l:any)=><tr key={l.service_log_id}><td>{l.check_time?.replace('T',' ').slice(0,16)}</td><td>{l.service_name}<small>{l.station_name}</small></td><td><span className="ops-status">{l.issue_level}</span></td><td>{l.issue_detail}</td></tr>)}{!logs.length&&<tr><td colSpan={4} className="ops-empty">{loading?'조회 중…':error?'조회 실패':keyword||service||level!=='전체'?'선택 조건에 해당하는 기록이 없습니다.':'저장된 업무 점검 기록이 없습니다.'}</td></tr>}</tbody></table></div><p className="ops-panel-note">표시 {logs.length} / 반환 {data?.logs.length??'—'} / 기간 전체 {data?.log_count??'—'}건</p></OceanPanel>
   <OceanPanel title="알림 및 확인 사항" icon={<TriangleAlert size={19}/>} action={<Link to="/alerts">알림 보기 →</Link>}><div className="ops-connection-warning"><strong>현재 연결 확인 실패 {data?failed.length:'—'}건</strong><p>{failed.map(s=>s.name).join(', ')||'이번 점검 대상의 결과입니다. 전체 서비스의 무장애를 보증하지 않습니다.'}</p></div><div className="ops-level-cards">{Object.entries(data?.level_counts||{}).map(([key,value])=><button type="button" aria-pressed={level===key} onClick={()=>setLevel(key)} key={key}><span>{key} 업무 기록</span><strong>{String(value)}건</strong></button>)}</div><p className="ops-panel-note">해역별 SLA·동시 접속자·통합 트레이스 원장은 아직 연결되지 않았습니다.</p></OceanPanel>
  </div>
  <details className="ops-scope-details"><summary>HTTP 계수 범위·시각·수집 근거</summary>{requests?<><p>상태 {requests.status} · {requests.capture_complete_for_requested_window===true?'요청 기간 포착 완료':'요청 기간 일부만 포착'} · {requests.coverage}</p><p>포착 {requests.captured_from||'기록 없음'} ~ {requests.captured_to||'기록 없음'} · 정의 {requests.error_definition}</p></>:<p>HTTP 응답 계수 근거를 조회하지 못했습니다.</p>}<p>현재 프로세스가 완료한 응답만 포함하며 재시작·보존 한도 밖의 기록을 소급해 채우지 않습니다. 서비스 가동률과 별도입니다.</p><p>{data?.log_note}</p><p>{data?.batch_note}</p></details>
 </div>;
}
