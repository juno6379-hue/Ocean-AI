import {useCallback,useEffect,useMemo,useRef,useState} from 'react';
import {useSearchParams} from 'react-router-dom';
import {API_BASE_URL,apiClient} from '../api/client';
import {comparisonSessionOwner} from './comparisonSession';
import {useDocumentVisible} from './documentVisibility';
import {predictionLabRequest,downloadLab,sha256} from './predictionLab';
import {expansionId,readExpansionList,readExpansionQueue,readExpansionCampaign,readExpansionComparison,readExpansionReliability,expansionPairHash} from './fusionExpansion';
import {fusionId,plotRows,readFusionReliability} from './fusionModels';
import {readLongTermList} from './longTermForecast';
import {readStudyList} from './forecastStudy';
import {readObservationCampaignList,stable} from './allObservationModels';
import {hubContext,readHubSelection,writeHubSelection,filterHubCases,datasetProjection,metricRows,observationCoverage,datasetCoverage,stationOptions,selectedGroup,permittedTest,unitLabel,readHubReferences,readHubReferenceCampaign,readHubReferenceComparison,referenceDataset,guardHubModelFamilies,hubComparisonCSV,comparisonFilename,type HubSelection,type HubDataset,type HubOption} from './forecastingHub';

const message=(e:unknown)=>e instanceof Error?e.message:'저장 결과 조회 실패';
const terminal=(v:string)=>['SUCCEEDED','COMPLETE','FAILED','PARTIAL','COMPLETED_ELIGIBLE_GRID_WITH_EXPLICIT_BLOCKS'].includes(v)||v.startsWith('FAILED_')||v.startsWith('BLOCKED_');

/** One shared mount across six views; owns only an empty comparison capability. */
export default function useForecastingHub({mode='model'}:{mode?:'model'|'source-explorer'}={}){
 const [search,setSearch]=useSearchParams(),visible=useDocumentVisible();
 const selection=useMemo(()=>readHubSelection(search),[search]),navigation=useRef({search,setSearch});navigation.current={search,setSearch};
 const [revision,setRevision]=useState(0),[context,setContext]=useState<any>(null),[expansions,setExpansions]=useState<any[]>([]),[queue,setQueue]=useState<any>(null),[campaignFrame,setCampaignFrame]=useState<{id:string;value:any}|null>(null);
 const [loading,setLoading]=useState(true),[detailLoading,setDetailLoading]=useState(false),[error,setError]=useState(''),[legacyStudies,setLegacyStudies]=useState<any[]>([]),[names,setNames]=useState<Map<string,string>>(new Map());
 const [referenceDatasets,setReferenceDatasets]=useState<HubDataset[]>([]);
 const [casePage,setCasePage]=useState(0),[packetFrame,setPacketFrame]=useState<{key:string;value:any}|null>(null),[compareLoading,setCompareLoading]=useState(false),[compareError,setCompareError]=useState('');
 const [reliabilityFrame,setReliabilityFrame]=useState<{key:string;value:any}|null>(null),[reliabilityLoading,setReliabilityLoading]=useState(false),[reliabilityError,setReliabilityError]=useState('');
 const owner=useRef<ReturnType<typeof comparisonSessionOwner>|null>(null),pending=useRef<AbortController|null>(null),serial=useRef(0),manualModels=useRef(search.has('models'));
 const contextRef=useRef(context);contextRef.current=context;
 const reference=selection.originMode==='COMPLETED_FUSION';
 const frameId=selection.originMode+'|'+selection.campaignId;
 const selectedReference=referenceDatasets.find(d=>d.caseId===selection.caseId)||null;
 const campaignCandidate=campaignFrame?.id===frameId?campaignFrame.value:null;
 const candidateAllowed=reference?Boolean(selectedReference):Boolean(context&&filterHubCases(context,selection).some((c:any)=>c.case_id===selection.caseId));
 const campaign=campaignCandidate&&candidateAllowed&&(reference||campaignCandidate.expansion_id===selection.expansionId&&campaignCandidate.case_id===selection.caseId&&campaignCandidate.stage===selection.stage)?campaignCandidate:null;
 const current=useRef({campaign,selection,visible});current.current={campaign,selection,visible};

 useEffect(()=>{
  if(mode!=='model')return;
  const owned=comparisonSessionOwner();owner.current=owned;
  return()=>{pending.current?.abort();owner.current=null;void owned.dispose().catch(()=>{});};
 },[mode]);

 useEffect(()=>{
  const control=new AbortController();setLoading(true);setError('');
  const work=[predictionLabRequest('/fusion-expansion/context',{signal:control.signal}).then(hubContext),mode==='model'?predictionLabRequest('/fusion-expansion/expansions',{signal:control.signal}).then(readExpansionList):Promise.resolve([]),mode==='model'?predictionLabRequest('/fusion/campaigns',{signal:control.signal}).then(readHubReferences):Promise.resolve([])]as const;
  void Promise.allSettled(work).then(([catalogResult,listResult,referenceResult])=>{
   if(control.signal.aborted)return;const errors=[];
   if(catalogResult.status==='fulfilled')setContext(catalogResult.value);else{setContext(null);errors.push('원천 목록: '+message(catalogResult.reason));}
   if(listResult.status==='fulfilled')setExpansions(listResult.value);else errors.push('실행 목록: '+message(listResult.reason));
   if(referenceResult.status==='fulfilled')setReferenceDatasets(referenceResult.value);else errors.push('완료된 기준실험: '+message(referenceResult.reason));
   setError(errors.join(' · '));setLoading(false);
  });
  return()=>control.abort();
 },[mode,revision]);

 const matchingReferences=useMemo(()=>referenceDatasets.filter(d=>(!selection.item||d.targetItem===selection.item||d.targetType==='VECTOR'&&selection.item==='CURRENT_DIRECT')&&(!selection.source||d.source===selection.source)&&(!selection.station||d.nodes.some(n=>n.station===selection.station))&&(!selection.grainKey||stable(d.grain)===selection.grainKey)),[referenceDatasets,selection]);
 useEffect(()=>{
  if(mode!=='model')return;
  const patch:Partial<HubSelection>={};
  if(!selection.expansionId&&expansions[0])patch.expansionId=expansions[0].expansion_id;
  const noExplicitOrigin=!navigation.current.search.has('origin_mode')&&!navigation.current.search.has('case')&&!navigation.current.search.has('campaign');
  if(noExplicitOrigin||reference&&!selection.caseId){const pick=matchingReferences.find(d=>d.campaignId===selection.campaignId)||matchingReferences.find(d=>d.targetItem==='WATER_TEMP')||matchingReferences[0];if(pick)Object.assign(patch,{originMode:'COMPLETED_FUSION',caseId:pick.caseId,campaignId:pick.campaignId||'',nodeIndex:0});}
  // URLSearchParams writes do not queue like React state. Commit initial defaults together.
  if(Object.keys(patch).length)navigation.current.setSearch(old=>writeHubSelection(old,patch),{replace:true});
 },[mode,expansions,selection.expansionId,referenceDatasets,matchingReferences,reference,selection.caseId,selection.campaignId]);

 useEffect(()=>{
  const control=new AbortController();
  void apiClient.get(API_BASE_URL+'/stations',{params:{limit:1000},signal:control.signal}).then(response=>{
   if(control.signal.aborted)return;const map=new Map<string,string>();
   for(const r of Array.isArray(response.data)?response.data:[]){const name=r.name||r.station_name;if(typeof r.station_id==='string'&&typeof name==='string'&&!name.includes('\ufffd'))map.set(r.station_id,name);}
   setNames(map);
  }).catch(()=>{});return()=>control.abort();
 },[]);

 useEffect(()=>{
  if(mode!=='model')return;const control=new AbortController();
  const paths=[['장기 조위 연구','/long-term-studies',readLongTermList,'long-term'],['계절별 조위 연구','/studies',readStudyList,'seasonal'],['단변량 항목 비교','/all-observations/campaigns',readObservationCampaignList,'all-observations']]as const;
  void Promise.allSettled(paths.map(async([label,path,reader,workspace])=>({label,workspace,rows:reader(await predictionLabRequest(path,{signal:control.signal}))}))).then(results=>{
   if(control.signal.aborted)return;setLegacyStudies(results.flatMap(r=>r.status==='fulfilled'?r.value.rows.map((row:any)=>({...row,label:r.value.label,workspace:r.value.workspace,href:'/forecasting?workspace='+r.value.workspace+'&'+(r.value.workspace==='all-observations'?'campaign='+row.campaign_id:'study='+row.study_id)})):[]));
  });return()=>control.abort();
 },[mode,revision]);

 const filterKey=stable([selection.item,selection.station,selection.source,selection.grainKey]);
 useEffect(()=>setCasePage(0),[filterKey]);
 const filteredCases=useMemo(()=>filterHubCases(context,selection),[context,selection]);
 const pageSize=50,pages=Math.max(1,Math.ceil(filteredCases.length/pageSize)),page=Math.min(casePage,pages-1);
 const visibleCases=filteredCases.slice(page*pageSize,(page+1)*pageSize);
 const caseIds=visibleCases.map((c:any)=>c.case_id);
 if(selection.caseId&&filteredCases.some((c:any)=>c.case_id===selection.caseId)&&!caseIds.includes(selection.caseId)){if(caseIds.length===50)caseIds.pop();caseIds.push(selection.caseId);}
 // Global progress remains readable even when the current item has no executable case.
 const hasMatchingCases=filteredCases.length>0;
 const caseQuery=(caseIds.length?caseIds:(context?.cases.slice(0,50).map((c:any)=>c.case_id)||[])).join(',');

 useEffect(()=>{
  setQueue(null);if(mode!=='model'||!visible||!context||!expansionId(selection.expansionId)||!caseQuery)return;
  const control=new AbortController();let timer:ReturnType<typeof setTimeout>|undefined;
  const load=async()=>{try{
   const value=readExpansionQueue(await predictionLabRequest('/fusion-expansion/expansions/'+selection.expansionId+'?case_ids='+caseQuery,{signal:control.signal}),selection.expansionId,contextRef.current,caseQuery.split(','));
   if(control.signal.aborted)return;setQueue(value);
   if(!reference&&hasMatchingCases&&!navigation.current.search.get('case')){
    const row=value.cases.find((c:any)=>c.stage_status?.[selection.stage]?.campaign_available)||value.cases[0];
    if(row)navigation.current.setSearch(old=>writeHubSelection(old,{caseId:row.case_id}),{replace:true});
   }
   if(!terminal(value.status))timer=setTimeout(()=>void load(),10000);
  }catch(e){if(!control.signal.aborted)setError(message(e));}};
  void load();return()=>{control.abort();if(timer)clearTimeout(timer);};
 },[mode,reference,visible,selection.expansionId,selection.stage,context,caseQuery,hasMatchingCases,revision]);

 const selectedCase=filteredCases.find((c:any)=>c.case_id===selection.caseId)||null;
 const caseState=queue?.cases.find((c:any)=>c.case_id===selection.caseId)||null;
 const available=reference?Boolean(selectedReference):caseState?.stage_status?.[selection.stage]?.campaign_available===true;
 const scopedId=reference?selectedReference?.campaignId||'':available?caseState.campaign_ids[selection.stage]:'';
 useEffect(()=>{
  if(mode!=='model'||(!reference&&!caseState))return;
  const next=available?scopedId:'';
  if(selection.campaignId!==next)navigation.current.setSearch(old=>writeHubSelection(old,{campaignId:next}),{replace:true});
 },[mode,reference,selection.caseId,selection.stage,selection.campaignId,caseState,scopedId,available]);

 useEffect(()=>{
  setCampaignFrame(null);setDetailLoading(false);
  if(mode!=='model'||!visible||!available||!fusionId(selection.campaignId)||!reference&&!context)return;
  const control=new AbortController();let timer:ReturnType<typeof setTimeout>|undefined;setDetailLoading(true);
  const load=async()=>{try{
   const raw=await predictionLabRequest((reference?'/fusion':'/fusion-expansion')+'/campaigns/'+selection.campaignId,{signal:control.signal});
   const value=reference?readHubReferenceCampaign(raw,selection.campaignId,selectedReference!):guardHubModelFamilies(readExpansionCampaign(raw,selection.campaignId,contextRef.current,selection.expansionId));
   if(control.signal.aborted)return;
   if(!reference&&(value.case_id!==selection.caseId||value.stage!==selection.stage))throw new Error('선택한 자료·학습 단계와 저장 결과가 다릅니다.');
   setCampaignFrame({id:frameId,value});setDetailLoading(false);
   if(!terminal(value.status))timer=setTimeout(()=>void load(),10000);
  }catch(e){if(!control.signal.aborted){setError(message(e));setDetailLoading(false);}}};
  void load();return()=>{control.abort();if(timer)clearTimeout(timer);};
 },[mode,reference,visible,selection.campaignId,selection.caseId,selection.stage,selection.expansionId,available,context,selectedReference,frameId,revision]);

 useEffect(()=>{
  if(!campaign)return;const patch:Partial<HubSelection>={};let changed=false;
  const index=selection.station?campaign.dataset.nodes.findIndex((n:any)=>n.station===selection.station):-1;
  if(selection.nodeIndex>=campaign.dataset.node_ids.length||index>=0&&selection.nodeIndex!==index){patch.nodeIndex=index>=0?index:0;changed=true;}
  if(!campaign.dataset.horizons_minutes.includes(selection.horizonHours*60)){patch.horizonHours=campaign.dataset.horizons_minutes[0]/60;changed=true;}
  if(selection.split==='TEST'&&!permittedTest(campaign)){patch.split='VALIDATION';changed=true;}
  if(!manualModels.current){
   const chosen=selectedGroup(campaign,patch.nodeIndex??selection.nodeIndex,patch.horizonHours??selection.horizonHours);
   const good=campaign.models.filter((m:any)=>m.status==='SUCCEEDED');const ordered=[...good.filter((m:any)=>m.group_id===chosen),...good.filter((m:any)=>m.family==='Persistence'),...good];
   const ids=[...new Set<string>(ordered.map((m:any)=>m.model_id))].slice(0,6);
   if(stable(ids)!==stable(selection.modelIds)){patch.modelIds=ids;changed=true;}
  }
  if(changed)navigation.current.setSearch(old=>writeHubSelection(old,patch),{replace:true});
 },[campaign,selection]);

 const expected=campaign?(selection.split==='TEST'?campaign.report_sha256:campaign.validation_snapshot_sha256):null;
 const scopeKey=stable([selection.originMode,selection.campaignId,selection.caseId,selection.stage,selection.nodeIndex,selection.horizonHours,selection.split,selection.modelIds,expected]);
 const scopeRef=useRef(scopeKey);scopeRef.current=scopeKey;
 useEffect(()=>{pending.current?.abort();serial.current++;setPacketFrame(null);setCompareLoading(false);setCompareError('');return()=>pending.current?.abort();},[scopeKey]);
 useEffect(()=>{if(!visible){pending.current?.abort();serial.current++;setCompareLoading(false);}},[visible]);

 useEffect(()=>{
  setReliabilityFrame(null);setReliabilityLoading(false);setReliabilityError('');
  if(!visible||!campaign||!permittedTest(campaign))return;
  const control=new AbortController();setReliabilityLoading(true);const key=campaign.campaign_id+'|'+campaign.report_sha256;
  predictionLabRequest((reference?'/fusion':'/fusion-expansion')+'/campaigns/'+campaign.campaign_id+'/reliability',{signal:control.signal}).then(value=>{if(!control.signal.aborted)setReliabilityFrame({key,value:reference?readFusionReliability(value,campaign):readExpansionReliability(value,campaign)});}).catch(e=>{if(!control.signal.aborted)setReliabilityError(message(e));}).finally(()=>{if(!control.signal.aborted)setReliabilityLoading(false);});
  return()=>control.abort();
 },[visible,reference,campaign]);

 const select=useCallback((patch:Partial<HubSelection>)=>{
  const previous=current.current.selection;const changesCase=['originMode','item','station','source','grainKey','expansionId','caseId'].some(k=>k in patch&&patch[k as keyof HubSelection]!==previous[k as keyof HubSelection]);
  if(patch.split==='TEST'&&!permittedTest(current.current.campaign)){setCompareError('Validation 선정 동결과 TEST 평가가 완료된 뒤 조회할 수 있습니다.');return;}
  let value={...patch};
  if(changesCase){manualModels.current=false;value={...value,campaignId:'',nodeIndex:0,split:'VALIDATION',modelIds:[]};if(!('caseId'in patch))value.caseId='';}
  if(patch.nodeIndex!==undefined&&previous.station&&current.current.campaign?.dataset.nodes[patch.nodeIndex]?.station!==previous.station)value.station='';
  if(patch.caseId?.startsWith('reference:')){value.originMode='COMPLETED_FUSION';value.campaignId=patch.caseId.slice(10);}
  else if(patch.caseId?.startsWith('fcase-'))value.originMode='EXPANSION';
  if(patch.stage!==undefined&&patch.stage!==previous.stage){manualModels.current=false;value={...value,campaignId:'',split:'VALIDATION',modelIds:[]};}
  if(patch.modelIds!==undefined&&!changesCase)manualModels.current=true;
  pending.current?.abort();serial.current++;
  navigation.current.setSearch(old=>writeHubSelection(old,value));
 },[]);

 const compare=useCallback(async({modelIds,offset=0,limit=500}:{modelIds?:string[];offset?:number;limit?:number}={})=>{
  const {campaign:c,selection:s,visible:active}=current.current;const keys=modelIds||s.modelIds;
  if(!active||!c||!owner.current){setCompareError('화면을 활성화하고 실제 학습 결과를 선택하세요.');return;}
  if(s.split==='TEST'&&!permittedTest(c)){setCompareError('선정 동결·TEST 평가 전입니다.');return;}
  if(!keys.length||keys.length>30||new Set(keys).size!==keys.length||keys.some(k=>!c.models.some((m:any)=>m.model_id===k&&m.status==='SUCCEEDED'))||stable(keys)!==stable(s.modelIds)){setCompareError('먼저 완료된 표시 모델을 선택하세요.');return;}
  if(!Number.isInteger(offset)||offset<0||!Number.isInteger(limit)||limit<1||limit>2000){setCompareError('표시 페이지 범위가 올바르지 않습니다.');return;}
  const hash=s.split==='TEST'?c.report_sha256:c.validation_snapshot_sha256;if(!sha256(hash)){setCompareError('저장된 평가 검증본이 아직 없습니다.');return;}
  const key=scopeRef.current,controller=new AbortController(),order=++serial.current,owned=owner.current;pending.current?.abort();pending.current=controller;setCompareLoading(true);setCompareError('');setPacketFrame(null);
  try{
   const session=await owned.acquire(controller.signal);if(controller.signal.aborted||key!==scopeRef.current)return;
   const ref=s.originMode==='COMPLETED_FUSION';const body={expected_report_sha256:hash,...(ref?{}:{expected_pair_population_sha256:expansionPairHash(c,s.split,s.nodeIndex),stage:c.stage}),model_ids:keys,node_index:s.nodeIndex,horizon_hours:s.horizonHours,split:s.split,limit,offset};
   const raw=await predictionLabRequest(`/sessions/${session.lab_id}/${ref?'fusion':'fusion-expansion'}/${c.campaign_id}/compare`,{token:session.lab_token,signal:controller.signal,body});
   const value=ref?readHubReferenceComparison(raw,c,s.split,s.nodeIndex,s.horizonHours,keys):readExpansionComparison(raw,c,s.split,s.nodeIndex,s.horizonHours,keys);
   if(!controller.signal.aborted&&order===serial.current&&key===scopeRef.current)setPacketFrame({key,value});
  }catch(e){if(/LAB_SESSION_EXPIRED/.test(message(e)))owned.forgetExpired();if(!controller.signal.aborted&&order===serial.current)setCompareError(message(e));}
  finally{if(!controller.signal.aborted&&order===serial.current)setCompareLoading(false);}
 },[]);

 const packet=packetFrame?.key===scopeKey?packetFrame.value:null;
 const rows=useMemo(()=>packet?plotRows(packet,selection.component):[],[packet,selection.component]);
 const selectedDataset=reference?campaign?referenceDataset(campaign):selectedReference:selectedCase?datasetProjection(selectedCase,context,campaign):null;
 const datasets:HubDataset[]=reference?matchingReferences:visibleCases.map((c:any)=>datasetProjection(c,context,campaign));
 const filteredChannels=context?.channels.filter((c:any)=>(!selection.item||c.item===selection.item)&&(!selection.source||c.source===selection.source))||[];
 const items:HubOption[]=context?.items.map((i:any)=>({value:i.item_code,label:i.label,count:context.channels.filter((c:any)=>c.item===i.item_code).length}))||[];
 const stations=stationOptions(filteredChannels,names);
 const coverage=datasetCoverage(selectedDataset,context?.channels||[]),overallCoverage=observationCoverage(context?.channels||[]);
 const reliability=reliabilityFrame?.key===campaign?.campaign_id+'|'+campaign?.report_sha256?reliabilityFrame?.value:null;
 const exportComparison=useCallback((format:'csv'|'json')=>{
  if(!packet||!campaign)return;const file=comparisonFilename(packet,campaign);
  downloadLab(file+'.'+format,format==='csv'?'\ufeff'+hubComparisonCSV(packet,campaign,selection.originMode):JSON.stringify({...packet,origin_namespace:selection.originMode,source_context:campaign.dataset.nodes[selection.nodeIndex],layout:campaign.dataset.layout||'SYNCHRONOUS_NODE_CUBE',clock_basis:campaign.dataset.clock_basis||'NATIVE_SOURCE_CLOCK_UNVERIFIED'},null,2),format==='csv'?'text/csv;charset=utf-8':'application/json');
 },[packet,campaign,selection.originMode,selection.nodeIndex]);
 const researchRuns=legacyStudies.map(r=>({kind:r.workspace,label:r.label,status:r.status,phase:r.phase,completed:Number.isInteger(r.completed_channels)?r.completed_channels:Number.isInteger(r.completed_jobs)?r.completed_jobs:Number.isInteger(r.completed_cohorts)?r.completed_cohorts:null,total:Number.isInteger(r.total_channels)?r.total_channels:Number.isInteger(r.total_jobs)?r.total_jobs:Number.isInteger(r.total_cohorts)?r.total_cohorts:null,href:r.href,scopeLabel:r.workspace==='long-term'?'사전 고정 장기 조위 적합 작업 수':r.workspace==='seasonal'?'월내 시간순 조위 실험 수':'단변량 원천 채널 수 · 후보 모델 수와 다름'}));
 return {context,queue,campaign,selection,selectedDataset,items,stations,datasets,expansions,referenceDatasets,models:campaign?.models||[],groups:campaign?.groups||[],metrics:metricRows(campaign,selection),packet,rows,loading,detailLoading,error,
  comparison:{loading:compareLoading,error:compareError,offset:packet?.offset??0,limit:500,totalRows:packet?.total_rows??null,returnedRows:packet?.returned_rows??0,hasMore:packet?packet.offset+packet.returned_rows<packet.total_rows:false},
  reliability,reliabilityLoading,reliabilityError,coverage,overallCoverage,legacyStudies,researchRuns,selectedGroupId:campaign?selectedGroup(campaign,selection.nodeIndex,selection.horizonHours):null,
  unitLabel:unitLabel(selectedDataset?.targetType||'SCALAR'),targetLabel:selectedDataset?.targetLabel||'관측항목 선택',
  totals:{items:context?.items.length??null,channels:context?.channels.length??null,stations:context?new Set(context.channels.map((c:any)=>c.station)).size:null,preparedCases:queue?.prepared_cases??null,testEvaluatedCampaigns:queue?.test_evaluated_campaigns??null},
  progress:{status:queue?.status||null,stageCounts:queue?.stage_counts||null,preparedCases:queue?.prepared_cases??null,totalCases:context?.cases.length??null},
  modelFamilies:[...new Set<string>((campaign?.models||[]).map((m:any)=>m.family))],casePage:{index:page,totalPages:pages,total:filteredCases.length,pageSize},
  actions:{select,compare,refresh:()=>setRevision(r=>r+1),exportComparison,setCasePage:(value:number)=>setCasePage(Math.max(0,Math.min(pages-1,value)))}};
}

export type ForecastingHubModel=ReturnType<typeof useForecastingHub>;
