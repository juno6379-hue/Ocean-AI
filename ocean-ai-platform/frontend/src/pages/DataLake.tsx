import {useEffect,useState} from 'react';
import {Link,useSearchParams} from 'react-router-dom';
import {Database,ShieldCheck,FileCheck2,Files,Layers3,Hash,BrainCircuit,Network,RefreshCw,ArrowRight,BookOpen,Clock3,Boxes} from 'lucide-react';
import {API_BASE_URL,apiClient} from '../api/client';
import FoundationLake from '../components/FoundationLake';
import SourceExplorerView from '../components/forecasting/SourceExplorerView';
import {OceanPageHeader,OceanStatCard,OceanPanel,OceanEmptyState} from '../components/OceanWorkspace';
import {observationContext,observationPeriod,selectObservationSource} from '../data/observationPeriod';
import '../styles/mlopsLakeSupport.css';

type Packets={lake:any;mapping:any;mlops:any;legacy:any};
const empty:Packets={lake:null,mapping:null,mlops:null,legacy:null};
const amount=(value:unknown)=>typeof value==='number'&&Number.isFinite(value)?value.toLocaleString('ko-KR'):'—';

export default function DataLake(){
 const [search]=useSearchParams();
 return search.get('view')==='source-explorer'?<SourceExplorerView/>:<DataLakeOverview/>;
}

function DataLakeOverview(){
 const [search,setSearch]=useSearchParams(),period=observationPeriod(search),context=observationContext(search);
 const [packets,setPackets]=useState<Packets>(empty),[errors,setErrors]=useState<string[]>([]),[busy,setBusy]=useState(true),[revision,setRevision]=useState(0);
 const query=(search.get('q')||'').trim().toLowerCase(),contextQuery=context.size?'?'+context.toString():'';
 useEffect(()=>{
  const control=new AbortController();setBusy(true);setPackets(empty);setErrors([]);
  const routes=[['lake','/data-lake/foundation/summary'],['mapping','/source-contracts/auto-mapping/status'],['mlops','/mlops/readiness'],['legacy','/data-lake/summary']] as const;
  void Promise.all(routes.map(async([key,path])=>{
   try{return {key,value:(await apiClient.get(API_BASE_URL+path,{signal:control.signal})).data,error:''};}
   catch{return {key,value:null,error:{lake:'파일 레이크',mapping:'운영 매핑',mlops:'데이터셋 등록부',legacy:'이전 적재 통계'}[key]+' 조회 실패'};}
  })).then(rows=>{if(control.signal.aborted)return;setPackets(Object.fromEntries(rows.map(row=>[row.key,row.value])) as Packets);setErrors(rows.map(row=>row.error).filter(Boolean));setBusy(false);});
  return()=>control.abort();
 },[revision]);
 const groups=Array.isArray(packets.lake?.monthly_groups)?packets.lake.monthly_groups:[];
 const filteredGroups=groups.filter((row:any)=>!query||row.source.toLowerCase().includes(query));
 const files=groups.reduce((sum:number,row:any)=>sum+Number(row.files||0),0),baseline=packets.lake?.validation?.baseline_files;
 const allFiles=typeof baseline==='number'?baseline+Number(packets.lake?.validation?.new_monthly_verified_files||0):null;
 const datasetCount=packets.mlops?.counts?.datasets,colors=['#1684ff','#08b99e','#8b62ef'];
 let fileOffset=0;
 const chooseSource=(source:string)=>{setSearch(selectObservationSource(search,source));document.getElementById('lake-source-query')?.scrollIntoView({behavior:'smooth',block:'start'});};
 const pipeline=[
  {title:'Raw Data',subtitle:'원천 데이터',icon:Database,text:'파일·원문 값·QC·수층 보존',state:packets.lake?'검증본 연결':'조회 필요',href:'#lake-source-query'},
  {title:'Standardized Parquet',subtitle:'표준 조회층',icon:FileCheck2,text:'원천별 스키마와 공통 조회 뷰',state:packets.lake?`${amount(packets.lake.verified_monthly_files)}개 추가 파일 정산`:'조회 필요',href:'#lake-source-query'},
  {title:'Feature Store',subtitle:'특징·학습 입력',icon:Layers3,text:'시계·유효기간·데이터셋 계약',state:`등록 Dataset ${amount(datasetCount)}개`,href:'/mlops'+contextQuery},
  {title:'Label Store',subtitle:'검토와 라벨',icon:ShieldCheck,text:'원문 QC와 최종 검토 분리',state:'승인 범위별 관리',href:'/qc'+(context.size?contextQuery:'?data_mode=LIVE')},
  {title:'Vector DB',subtitle:'문서·지식 검색',icon:Network,text:'추출 문서와 검색 근거 연결',state:'문서 검색에서 확인',href:'/reports'+contextQuery},
  {title:'AI Services',subtitle:'분석·예측 서비스',icon:BrainCircuit,text:'실제 자료와 샘플 실행 구분',state:'학습·평가 근거 별도',href:'/ai-insights'+(context.size?contextQuery:'?data_mode=LIVE')}
 ];
 return <div className="ocean-page lake-reference-page">
  <OceanPageHeader eyebrow="DATA LAKE & AI PLAN" title="Data Lake & AI 계획" description="원천 보존부터 표준 조회, 검토와 학습까지 데이터의 연결 상태를 확인합니다."
   assistant={{title:'데이터가 만드는 더 스마트한 해양의 미래',text:'Parquet·Metadata Contract·운영 등록부의 역할을 구분하고 근거까지 연결합니다.',href:'/mlops'+contextQuery}}
   actions={<><label>표본 조회 월<input aria-label="레이크 표본 조회 월" type="month" value={period.to} onChange={event=>{if(!event.target.value)return;setSearch(previous=>{const next=new URLSearchParams(previous);next.set('from',event.target.value);next.set('to',event.target.value);next.delete('station');next.delete('item');return next;});}}/></label><button type="button" disabled={busy} onClick={()=>setRevision(value=>value+1)}><RefreshCw size={13}/>{busy?'조회 중':'데이터 현황 새로고침'}</button></>}/>
  {errors.length>0&&<p role="alert" className="support-error">{errors.join(' · ')}. 해당 값은 빈 상태로 표시합니다.</p>}
  <div className="ocean-kpi-grid">
   <OceanStatCard label="보유 원천 그룹" value={packets.lake?groups.length:null} unit="종" icon={<Database/>} note="추가 월별 자료의 원천별 집계"/>
   <OceanStatCard label="검증 Parquet 파일" value={amount(allFiles)} unit="개" tone="emerald" icon={<FileCheck2/>} note="기존 + 추가 파일 · 전체 보존 범위"/>
   <OceanStatCard label="운영 표준 Binding" value={amount(packets.mapping?.registered_bindings)} unit="행" tone="violet" icon={<Layers3/>} note="선택 적재 범위 · 전체 이력과 별도"/>
   <OceanStatCard label="문서 추출 처리" value={amount(packets.lake?.document_extraction?.completed)} unit="개" icon={<BookOpen/>} note="내용·의미 검토 완료와 별도"/>
   <OceanStatCard label="자동 운영 정책 계약" value={amount(packets.mapping?.auto_approved_contracts)} unit="건" tone="emerald" icon={<ShieldCheck/>} note="운영 매핑용 · 학습 승인 아님"/>
   <OceanStatCard label="등록 데이터셋" value={amount(datasetCount)} unit="개" tone="amber" icon={<Boxes/>} note={`승인 상태 ${amount(packets.mlops?.counts?.approved_datasets)}개`}/>
  </div>
  <p className="support-scope">상단은 전체 보존·등록부 현황입니다. 아래 월 선택은 Parquet 표본 조회에 적용되며, 원천별 행 수는 중복 제거한 유일 관측 수가 아닙니다.</p>
  <div className="lake-reference-top">
   <OceanPanel title="데이터 파이프라인 (Data Pipeline)" icon={<Network/>} description="보존·표준 조회·검토·학습의 각 단계에 연결된 기능으로 이동합니다." action={<a href="#lake-source-query">원천 조회 바로가기 <ArrowRight size={12}/></a>}>
    <div className="lake-pipeline">{pipeline.map((stage,index)=>{const content=<><stage.icon size={26}/><strong>{stage.title}</strong><span>{stage.subtitle}</span><p>{stage.text}</p><small>{stage.state}</small>{index<5&&<ArrowRight className="lake-stage-arrow" size={17}/>}</>;return stage.href.startsWith('#')?<a href={stage.href} key={stage.title} className={'lake-pipeline-stage stage-'+index}>{content}</a>:<Link to={stage.href} key={stage.title} className={'lake-pipeline-stage stage-'+index}>{content}</Link>;})}</div>
   </OceanPanel>
   <OceanPanel title="저장소 구성 및 데이터 계보" icon={<Database/>} description="대용량 값은 Parquet, 계약·검토·선택 운영 관측은 PostgreSQL에서 관리합니다.">
    <div className="lake-storage"><div className="lake-source-list">{groups.map((row:any,index:number)=><button key={row.source} onClick={()=>chooseSource(row.source)}><Database size={20} style={{color:colors[index%colors.length]}}/><span><strong>{row.source}</strong><small>{amount(row.rows)} 보유 행</small></span><b>{amount(row.files)}파일</b></button>)}</div>
     {files>0?<div className="lake-file-donut"><svg viewBox="0 0 180 180" role="img" aria-label="추가 월별 Parquet 파일의 원천별 구성"><circle cx="90" cy="90" r="65" fill="none" stroke="#edf4fc" strokeWidth="17"/>{groups.map((row:any,index:number)=>{const fraction=row.files/files,offset=fileOffset;fileOffset+=fraction;return <circle key={row.source} cx="90" cy="90" r="65" fill="none" stroke={colors[index%colors.length]} strokeWidth="17" pathLength="100" strokeDasharray={`${fraction*100} ${100-fraction*100}`} strokeDashoffset={-offset*100} transform="rotate(-90 90 90)"/>;})}<text x="90" y="83">추가 월별 파일</text><text x="90" y="106" className="lake-donut-total">{amount(files)}</text></svg><p>파일 수 구성 · 저장 용량 비율 아님</p></div>:<OceanEmptyState>{busy?'파일 구성 조회 중…':'파일 구성 근거가 없습니다.'}</OceanEmptyState>}
    </div>
   </OceanPanel>
  </div>
  <div className="lake-reference-bottom">
   <OceanPanel title="데이터 거버넌스" icon={<ShieldCheck/>} description="원문 근거와 사용 범위를 함께 확인합니다."><div className="lake-governance">{[[BookOpen,'메타데이터','원천 코드·단위·시계 정책'],[ShieldCheck,'품질 검토','원문 QC·규칙·최종 승인'],[Clock3,'버전과 계보','계약·Dataset·모델 판본'],[Hash,'무결성','파일 SHA·정확한 행 Binding']].map(([Icon,label,note])=>{const Symbol=Icon as typeof BookOpen;return <a href="#lake-source-query" key={String(label)}><Symbol size={24}/><strong>{String(label)}</strong><p>{String(note)}</p></a>;})}</div><p className="support-note">운영 정책 승인과 전체 의미·물리 센서·학습 승인은 각각의 범위를 확인합니다.</p></OceanPanel>
   <OceanPanel title="보유 원천 카탈로그" icon={<Files/>} description="현재 등록된 보존 원천입니다. 학습 Dataset registry와 구분합니다." action={<a href="#lake-source-query">전체 원천 조회</a>}><div className="ocean-toolbar"><label>원천 검색<input aria-label="레이크 원천 검색" value={search.get('q')||''} onChange={event=>setSearch(previous=>{const next=new URLSearchParams(previous);if(event.target.value)next.set('q',event.target.value);else next.delete('q');return next;},{replace:true})} placeholder="원천 코드 검색"/></label></div><div className="ocean-table-scroll"><table className="ocean-table"><thead><tr><th>원천</th><th>파일</th><th>보유 행</th><th>조회</th></tr></thead><tbody>{filteredGroups.map((row:any)=><tr key={row.source}><td><strong>{row.source}</strong></td><td>{amount(row.files)}</td><td>{amount(row.rows)}</td><td><button onClick={()=>chooseSource(row.source)}>Parquet 보기</button></td></tr>)}</tbody></table></div>{!filteredGroups.length&&<OceanEmptyState>{busy?'카탈로그 조회 중…':'현재 검색에 해당하는 원천이 없습니다.'}</OceanEmptyState>}</OceanPanel>
   <OceanPanel title="AI 고도화 로드맵" icon={<BrainCircuit/>} description="구현 단계와 실제 운영 수용을 구분해 진행합니다."><ol className="lake-roadmap"><li><b>P0</b><div><strong>원천 보존 · 공통 스키마</strong><p>파일 검증, 시스템 매핑과 정확한 Binding</p><a href="#lake-source-query">검증 근거 확인</a></div></li><li><b>P1</b><div><strong>품질 검토 · 목적별 학습</strong><p>원천 계약, 고정 분할, 업무별 비교·평가</p><Link to={'/mlops'+contextQuery}>학습·평가 준비도</Link></div></li><li><b>P2</b><div><strong>승인 · 배포 · 운영 모니터링</strong><p>승인된 모델의 실제 serving과 rollback 검증</p><Link to={'/service-monitoring'+contextQuery}>서비스 확인</Link></div></li></ol></OceanPanel>
  </div>
  <section id="lake-source-query" className="lake-raw-workspace"><FoundationLake key={revision}/></section>
  <details className="support-evidence"><summary>이전 PostgreSQL 적재 통계 등록부</summary>{packets.legacy?<p>파티션 {amount(packets.legacy.partitions)}개 · 등록 행 {amount(packets.legacy.rows)}건 · 결측 {amount(packets.legacy.missing)}건. 위의 Parquet 보유량·실제 Binding과 서로 다른 등록부입니다.</p>:<p>이전 적재 통계를 조회하지 못했습니다.</p>}</details>
 </div>;
}
