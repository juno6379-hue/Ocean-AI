import {useEffect,useRef,useState} from 'react';
import {Link,useSearchParams} from 'react-router-dom';
import {isAxiosError} from 'axios';
import {Bell,Check,X,ClipboardCheck,RefreshCw,ShieldCheck,FileText,BrainCircuit,Layers3} from 'lucide-react';
import {API_BASE_URL,apiClient} from '../api/client';
import {OceanPageHeader,OceanStatCard,OceanPanel,OceanEmptyState} from '../components/OceanWorkspace';
import {observationContext} from '../data/observationPeriod';
import '../styles/mlopsLakeSupport.css';

type ApprovalTask={target_type:string;target_id:string;status:string;data:Record<string,any>};
const labels:Record<string,string>={QC_CHANGE:'QC 변경',AI_LABEL:'AI 라벨',REPORT:'보고서',MODEL_DEPLOY:'모델 배포'};
export default function Alerts(){
 const [search,setSearch]=useSearchParams(),context=observationContext(search),contextQuery=context.size?'?'+context.toString():'';
 const [approvals,setApprovals]=useState<ApprovalTask[]|null>(null),[loading,setLoading]=useState(true),[error,setError]=useState(''),[message,setMessage]=useState(''),[revision,setRevision]=useState(0);
 const [actor,setActor]=useState<{user_id:string;role:string}|null>(null),[busy,setBusy]=useState(''),[comments,setComments]=useState<Record<string,string>>({});
 const lock=useRef(false),alive=useRef(true),mutation=useRef<AbortController|null>(null);
 const canReview=actor&&['reviewer','admin'].includes(actor.role);
 const type=search.get('type')||'',query=(search.get('q')||'').trim().toLowerCase();
 const update=(key:string,value:string)=>setSearch(previous=>{const next=new URLSearchParams(previous);if(value)next.set(key,value);else next.delete(key);return next;},{replace:true});
 useEffect(()=>{
  const control=new AbortController();alive.current=true;setLoading(true);setApprovals(null);setError('');
  apiClient.get(`${API_BASE_URL}/approvals/pending`,{signal:control.signal}).then(response=>{if(!Array.isArray(response.data.approvals))throw new Error('Invalid pending response');if(!control.signal.aborted)setApprovals(response.data.approvals);}).catch(()=>{if(!control.signal.aborted)setError('검토 대기 목록을 조회하지 못했습니다. 다시 확인해 주세요.');}).finally(()=>{if(!control.signal.aborted)setLoading(false);});
  apiClient.get(`${API_BASE_URL}/session`,{signal:control.signal}).then(response=>{if(!control.signal.aborted)setActor(response.data);}).catch(()=>{if(!control.signal.aborted)setActor(null);});
  return()=>{control.abort();alive.current=false;};
 },[revision]);
 useEffect(()=>()=>mutation.current?.abort(),[]);
 const handleAction=async(task:ApprovalTask,action:'approve'|'reject')=>{
  const id=task.target_type+':'+task.target_id,comment=(comments[id]||'').trim();
  if(lock.current||!canReview||!comment||!labels[task.target_type])return;
  lock.current=true;setBusy(id);setError('');setMessage('');const controller=new AbortController();mutation.current=controller;
  try{
   await apiClient.post(`${API_BASE_URL}/approvals/${action}`,{target_type:task.target_type,target_id:task.target_id,comment},{signal:controller.signal});
   if(!alive.current)return;
   setMessage(`${labels[task.target_type]} ${task.target_id}: ${action==='approve'?'승인':'반려'} 기록이 저장됐습니다.`);setComments(previous=>({...previous,[id]:''}));setRevision(value=>value+1);
  }catch(reason){
   if(!alive.current||controller.signal.aborted)return;
   const status=isAxiosError(reason)?reason.response?.status:null;
   if(status===401||status===403){setActor(null);setError('검토자 인증이 없거나 권한이 부족합니다. 담당자 연결 후 권한을 다시 확인하세요.');}
   else if(status===409){setMessage('대상 상태가 변경돼 처리하지 않았습니다. 새 목록과 근거를 다시 확인하세요.');setRevision(value=>value+1);}
   else setError('처리되지 않았습니다. 서버 연결과 검토 대상의 현재 상태를 확인하세요.');
  }finally{lock.current=false;if(alive.current)setBusy('');}
 };
 const visible=approvals?.filter(task=>(!type||task.target_type===type)&&(!query||`${task.target_id} ${task.target_type} ${labels[task.target_type]||''} ${JSON.stringify(task.data)}`.toLowerCase().includes(query)))||[];
 return <div className="ocean-page alerts-reference-page">
  <OceanPageHeader eyebrow="ALERTS & REVIEW" title="알림 & 이슈" description="실제 검토·승인 대기 대상을 확인하고, 근거와 검토 의견을 남깁니다." assistant={{title:'검토가 필요한 대상을 확인하세요',text:'현재 대기함의 건수와 담당자 권한을 확인한 뒤 처리합니다.',href:'/operations-support'+contextQuery}} actions={<><label>대상 검색<input aria-label="검토 대상 검색" value={search.get('q')||''} onChange={event=>update('q',event.target.value)} placeholder="관측소, 대상 ID, 유형…"/></label><button disabled={loading||!!busy} onClick={()=>setRevision(value=>value+1)}><RefreshCw size={13}/>목록·권한 다시 확인</button></>}/>
  <div className="ocean-kpi-grid five"><OceanStatCard label="현재 검토 대기" value={approvals?approvals.length:null} unit="건" icon={<Bell/>} tone="rose" note="전체 현재 대기함 · 기간 통계 아님"/>{[[ClipboardCheck,'QC_CHANGE'],[BrainCircuit,'AI_LABEL'],[FileText,'REPORT'],[Layers3,'MODEL_DEPLOY']].map(([Icon,key])=>{const Symbol=Icon as typeof Bell;return <OceanStatCard key={String(key)} label={labels[String(key)]+' 대기'} value={approvals?approvals.filter(task=>task.target_type===key).length:null} unit="건" icon={<Symbol/>} note="승인·반려 전 현재 상태"/>;})}</div>
  <OceanPanel title="검토·승인 대기함" icon={<ClipboardCheck/>} action={<Link to={'/operations-support'+contextQuery}>운영 지원 센터</Link>}>
   <div className="ocean-toolbar"><label>검토 유형<select aria-label="검토 대상 유형" value={type} onChange={event=>update('type',event.target.value)}><option value="">전체</option>{Object.entries(labels).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label><span className="ocean-badge">{actor?`${actor.user_id} · ${actor.role}`:'담당자 미연결'}</span><span className="support-note">{canReview?'의견을 작성하면 검토 처리가 가능합니다.':'화면 하단 담당자 연결에서 reviewer/admin 인증 후 권한을 다시 확인하세요.'}</span></div>
   <p className="support-note">이 대기함은 일반 승인 대상입니다. QC 후보의 stop/resume와 최종 품질 검토는 해당 QC 화면에서 진행합니다. 장애 심각도·SLA 수치는 이 목록에서 산정하지 않습니다.</p>
   {error&&<p role="alert" className="support-error">{error}</p>}{message&&<p role="status" className="support-note">{message}</p>}
   {loading?<OceanEmptyState>현재 검토 대기함을 조회하고 있습니다…</OceanEmptyState>:approvals&&visible.length===0?<OceanEmptyState>{approvals.length?'현재 검색·유형에 해당하는 대기 대상이 없습니다.':'현재 대기 중인 검토·승인 대상이 없습니다.'}</OceanEmptyState>:null}
   <div className="approval-reference-grid">{visible.map(task=>{const id=task.target_type+':'+task.target_id,content=task.data||{};return <article className="approval-card" key={id}><div><span className="ocean-badge">{labels[task.target_type]||task.target_type}</span><span>{task.status}</span></div><h3>{content.title||content.model_name||content.station_id||task.target_id}</h3><small>{task.target_id}</small><div className="approval-content"><p>원인·내용: {content.error_cause||content.quality_label||'대상 상세 근거를 확인하세요.'}</p><p>권고·현재 값: {content.qc_flag_final||content.version||'세부 화면에서 확인'}</p></div><label className="support-note" htmlFor={'review-'+id}>검토 의견</label><textarea id={'review-'+id} aria-label={task.target_id+' 검토 의견'} placeholder="근거를 확인한 내용과 판단 이유를 작성하세요." value={comments[id]||''} onChange={event=>setComments(previous=>({...previous,[id]:event.target.value}))} disabled={!!busy||!canReview}/><div className="approval-actions"><button disabled={!!busy||!canReview||!(comments[id]||'').trim()||!labels[task.target_type]} onClick={()=>void handleAction(task,'approve')}><Check size={14}/>{busy===id?'처리 중…':'승인'}</button><button disabled={!!busy||!canReview||!(comments[id]||'').trim()||!labels[task.target_type]} onClick={()=>void handleAction(task,'reject')}><X size={14}/>반려</button></div><Link className="support-detail-link" to={(task.target_type==='MODEL_DEPLOY'?'/mlops':task.target_type==='REPORT'?'/reports':'/qc')+contextQuery+(context.size?'&':'?')+(task.target_type==='REPORT'?'report='+encodeURIComponent(task.target_id):'data_mode=LIVE')}>관련 업무에서 근거 확인 →</Link></article>;})}</div>
  </OceanPanel>
  <p className="support-note"><ShieldCheck size={12}/> 승인 상태는 서버에서 현재 대상을 다시 검증합니다. 권한·대상 충돌은 성공으로 표시하지 않습니다.</p>
 </div>;
}
