import {useEffect,useState} from 'react';
import {Link,useSearchParams} from 'react-router-dom';
import {Waves,Bell,Settings,ArrowRight,ShieldCheck,RefreshCw,Activity,ClipboardCheck,ScrollText,Database,Clock3} from 'lucide-react';
import {API_BASE_URL,apiClient} from '../api/client';
import {observationContext} from '../data/observationPeriod';
import {OceanPageHeader,OceanPanel,OceanEmptyState} from '../components/OceanWorkspace';
import '../styles/mlopsLakeSupport.css';

const labels:Record<string,string>={QC_CHANGE:'QC 변경',AI_LABEL:'AI 라벨',REPORT:'보고서',MODEL_DEPLOY:'모델 배포'};
export default function OperationsSupport(){
 const [search,setSearch]=useSearchParams(),[data,setData]=useState<Record<string,any>>({}),[errors,setErrors]=useState<string[]>([]),[busy,setBusy]=useState(true),[revision,setRevision]=useState(0);
 const context=observationContext(search),query=(search.get('q')||'').trim().toLowerCase();
 const link=(path:string)=>{const next=new URLSearchParams(context);if(path==='/forecasting'&&search.get('station'))next.set('station',search.get('station')!);return path+(next.size?'?'+next.toString():'');};
 useEffect(()=>{
  const control=new AbortController();setBusy(true);setErrors([]);setData({});
  const endpoints=[['services','/service-monitoring/overview'],['approvals','/approvals/pending'],['runtime','/runtime'],['tests','/test-auto/results'],['models','/forecasting/models']] as const;
  void Promise.all(endpoints.map(async([key,path])=>{try{return {key,value:(await apiClient.get(API_BASE_URL+path,{signal:control.signal})).data};}catch{return {key,value:null};}}))
   .then(rows=>{if(control.signal.aborted)return;setData(Object.fromEntries(rows.map(row=>[row.key,row.value])));setErrors(rows.filter(row=>!row.value).map(row=>({services:'서비스 상태',approvals:'검토 대기함',runtime:'실행 환경',tests:'시험 기록',models:'조위 모델 등록부'}[row.key])));setBusy(false);});
  return()=>control.abort();
 },[revision]);
 const pending=Array.isArray(data.approvals?.approvals)?data.approvals.approvals:null;
 const tests=Array.isArray(data.tests?.results)?data.tests.results:null,services=Array.isArray(data.services?.services)?data.services.services:null;
 const rows=[{id:'forecast',title:'조위 예측 · 기준선',terms:'조위 예측 기준선 forecast tide baseline 관측 모델',icon:Waves,path:'/forecasting',description:'등록 표준 관측으로 기준선을 실행하고, 입력 시각·단위와 예측값을 확인합니다.'},
  {id:'alerts',title:'알림 & 이슈',terms:'알림 이슈 승인 검토 alerts issue approval QC 라벨 보고서',icon:Bell,path:'/alerts',description:'대기 중인 검토 대상을 찾아 담당자 인증 후 근거와 의견을 남깁니다.'},
  {id:'system',title:'시스템 관리',terms:'시스템 사용자 권한 연결 시험 감사 system settings runtime audit',icon:Settings,path:'/system',description:'실행 환경과 연결 상태, 실제 시험 기록을 구분해 확인합니다.'}];
 const visible=rows.filter(row=>!query||row.terms.toLowerCase().includes(query));
 return <div className="ocean-page operations-support-page">
  <OceanPageHeader eyebrow="OPERATIONS SUPPORT CENTER" title="운영 지원 센터" description="조위 기준선부터 검토·승인과 시스템 연결까지 업무 흐름을 이어갑니다."
   assistant={{title:'AI 운영 어시스턴트',text:'실제 실행 근거와 승인 상태를 확인한 뒤 필요한 업무로 이동하세요.',href:link('/service-monitoring')}}
   actions={<><label>지원 업무 검색<input aria-label="운영 지원 업무 검색" placeholder="조위, 알림, 시스템…" value={search.get('q')||''} onChange={event=>setSearch(previous=>{const next=new URLSearchParams(previous);if(event.target.value)next.set('q',event.target.value);else next.delete('q');return next;},{replace:true})}/></label><button disabled={busy} onClick={()=>setRevision(value=>value+1)}><RefreshCw size={13}/>{busy?'조회 중':'새로고침'}</button></>}/>
  {errors.length>0&&<p role="alert" className="support-error">{errors.join(' · ')} 조회 실패. 확인하지 못한 상태를 정상이나 0건으로 표시하지 않습니다.</p>}
  <nav className="operations-support-nav" aria-label="운영 지원 업무 바로가기">{rows.map(row=><Link key={row.id} to={link(row.path)}><row.icon size={25}/><span><strong>{row.title}</strong><small>{row.id==='forecast'?'예측·관측과 기준선':row.id==='alerts'?'검토·승인과 이슈 대응':'실행 환경·연결·시험'}</small></span></Link>)}</nav>
  {!visible.length&&<OceanEmptyState>검색한 업무가 없습니다. 조위·알림·시스템으로 검색하거나 검색어를 지워 주세요.</OceanEmptyState>}
  {visible.map(row=><section id={'support-'+row.id} key={row.id} className={'operations-support-row '+(row.id==='forecast'?'forecast-row':row.id+'-row')} aria-label={row.title}>
   <div className="operations-section-banner"><row.icon/><h2>{row.title}</h2><p>{row.description}</p><Link to={link(row.path)}>자세히 보기 <ArrowRight size={12}/></Link></div>
   {row.id==='forecast'?<>
    <OceanPanel title="조위 기준선 실행" icon={<Waves/>} description="마지막 관측값을 유지하는 persistence 기준선입니다. 학습된 AI 모델의 예측과 구분합니다." action={<Link to={link('/forecasting')}>기준선 열기</Link>}>
     <div className="support-baseline-preview"><div><strong>{search.get('station')||'선택'}</strong><small>관측소를 지정해 실행</small></div><div><strong>1–168</strong><small>선택 가능한 예측 시간</small></div><div><strong>{Array.isArray(data.models?.models)?data.models.models.length:'—'}</strong><small>등록 조위 모델 · 실행 검증 별도</small></div></div>
     <p className="support-note">실행 전 예측 그래프와 수치는 만들지 않습니다. 기준선 화면에서 실제 기준 관측시각·단위를 확인하고 실행하세요.</p>
    </OceanPanel>
    <OceanPanel title="관측 · 모델 연결" icon={<Activity/>}><ul className="support-service-list"><li><span>기준 관측</span><b>등록 표준 조위</b><small>선택 cutoff가 있으면 일치하는 원시 UTC 관측이 함께 연결된 행만 사용합니다.</small></li><li><span>기준선 방식</span><b>Persistence</b><small>예측 horizon 동안 마지막 표준 값을 유지합니다.</small></li><li><span>실행 결과</span><b>명시 실행 후 제공</b><small>학습 성능·정상 운영·최종 QC 승인을 대신하지 않습니다.</small></li></ul></OceanPanel>
    <OceanPanel title="기준선과 운영 모델" icon={<ShieldCheck/>}><p className="support-note">등록 모델 수가 실제 배포·운영 모델 수를 뜻하지 않습니다. 데이터셋·성능 수용 기준·승인 및 serving 검증은 모델 관리에서 확인합니다.</p><div className="support-links"><Link to={link('/mlops')}>모델 관리</Link><Link to={link('/observations')}>실측 관측 보기</Link><Link to={link('/data-lake')}>원천 근거</Link></div></OceanPanel>
   </>:row.id==='alerts'?<>
    <OceanPanel title="검토·승인 대기 대상" icon={<Bell/>} action={<Link to={link('/alerts')}>대기함 열기</Link>}>{pending?.length?<ul className="support-priority-list">{pending.slice(0,5).map((item:any)=><li key={item.target_type+':'+item.target_id}><strong>{labels[item.target_type]||item.target_type} · {item.data?.title||item.data?.station_id||item.target_id}</strong><span>{item.status} · 대상 {item.target_id}</span></li>)}</ul>:<OceanEmptyState>{pending?'현재 대기 중인 검토 대상이 없습니다.':busy?'대기함 조회 중…':'검토 대기 상태를 확인하지 못했습니다.'}</OceanEmptyState>}</OceanPanel>
    <OceanPanel title="업무별 대기 현황" icon={<ClipboardCheck/>}><div className="support-approval-types">{Object.entries(labels).map(([type,label])=><div key={type}><small>{label}</small><strong>{pending?pending.filter((item:any)=>item.target_type===type).length:'—'}</strong></div>)}</div><p className="support-note">대기 건수입니다. 장애 심각도·이상 발생 건수 또는 처리 SLA와 다릅니다.</p></OceanPanel>
    <OceanPanel title="검토 처리 흐름" icon={<ShieldCheck/>}><ol className="support-step-list"><li>검토 대상과 원문 근거 확인</li><li>reviewer/admin 담당자 인증</li><li>검토 의견 작성 후 승인·반려</li><li>필요한 별도 workflow 재개</li></ol><p className="support-note">일반 승인과 QC 후보의 stop/resume workflow는 서로 다른 계약입니다. 최종 QC 검토는 해당 QC 화면에서 진행합니다.</p><Link className="support-detail-link" to={link('/qc')+(context.size?'&':'?')+'data_mode=LIVE'}>QC 검토 화면으로 이동 →</Link></OceanPanel>
   </>:<>
    <OceanPanel title="실행 환경" icon={<Settings/>}><div className="support-mini-metrics"><div><small>현재 자료 환경</small><strong>{data.runtime?data.runtime.is_demo?'DEMO':'LIVE':'—'}</strong></div><div><small>MDC 자동 수집</small><strong>{data.runtime?data.runtime.mdc_sync_enabled?'켜짐':'꺼짐':'—'}</strong></div></div><p className="support-note">실행 환경 설정과 실제 수집 성공률을 구분합니다. 사용자·권한 전체 집계는 제공되는 인증 인터페이스에서 확인합니다.</p><div className="support-links"><Link to={link('/system')}>설정·연결 시험</Link></div></OceanPanel>
    <OceanPanel title="연결 서비스 상태" icon={<Database/>} action={<Link to={link('/service-monitoring')}>상세 점검</Link>}>{services?<ul className="support-service-list">{services.map((service:any)=><li key={service.id}><span>{service.name}</span><b className={['RESPONDING','REACHABLE','AVAILABLE'].includes(service.state)?'':'warning'}>{service.state}</b><small>{service.basis}</small></li>)}</ul>:<OceanEmptyState>{busy?'연결 상태 조회 중…':'서비스 점검 상태를 확인하지 못했습니다.'}</OceanEmptyState>}</OceanPanel>
    <OceanPanel title="실행·감사 근거" icon={<ScrollText/>}><div className="support-mini-metrics"><div><small>표시 시험 기록</small><strong>{tests?tests.length:'—'}</strong></div><div><small>실패 기록</small><strong>{tests?tests.filter((item:any)=>item.test_status==='FAILED').length:'—'}</strong></div></div><p className="support-note">표시 값은 시험 결과 등록부입니다. 사용자 작업 감사 로그와 구분하며, 없는 감사 이력을 만들어 표시하지 않습니다.</p><Link className="support-detail-link" to={link('/system')}>실행 기록과 근거 확인 →</Link></OceanPanel>
   </>}
  </section>)}
  <p className="support-note"><Clock3 size={12}/> 연결 점검 {data.services?.checked_at||'미확인'} · 상태 확인은 기간 가동률이나 운영 승인과 별도입니다.</p>
 </div>;
}
