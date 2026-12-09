import {sha256,validLabMarkers} from './predictionLab';

const finite=(v:unknown):v is number=>typeof v==='number'&&Number.isFinite(v);
const categories=['MULTIVARIATE_EFFECT','POOLING_EFFECT','GRAPH_EFFECT'];
export const contrastCategoryLabel=(v:string)=>({MULTIVARIATE_EFFECT:'다변량 ↔ 단변량 비교',POOLING_EFFECT:'통합 ↔ 관측소별 비교',GRAPH_EFFECT:'그래프 모델과 NoGraph 대조'}[v]||v);

export function expectedFusionContrasts(campaign:any){
 const result:any[]=[];
 const find=(family:string,scope:string,feature_set:string,alpha?:number)=>{
  const matches=campaign.groups.filter((g:any)=>g.family===family&&g.scope===scope&&g.feature_set===feature_set&&(alpha===undefined||g.parameters?.alpha===alpha));
  if(matches.length!==1)throw new Error('사전에 고정한 직접 비교 그룹이 누락되거나 중복되었습니다.');
  return matches[0].group_id;
 };
 const add=(category:string,candidate_group_id:string,reference_group_id:string)=>result.push({category,candidate_group_id,reference_group_id});
 for(const alpha of [.1,1,10]){
  for(const scope of ['LOCAL','POOLED'])add('MULTIVARIATE_EFFECT',find('Ridge',scope,'MULTIVARIATE',alpha),find('Ridge',scope,'UNIVARIATE',alpha));
  for(const feature of ['UNIVARIATE','MULTIVARIATE'])add('POOLING_EFFECT',find('Ridge','POOLED',feature,alpha),find('Ridge','LOCAL',feature,alpha));
 }
 for(const [candidate,reference]of [['TemporalGNN','TemporalGRU'],['STGCN','TemporalCNN_NoGraph']])
  for(const feature of ['UNIVARIATE','MULTIVARIATE'])add('GRAPH_EFFECT',find(candidate,'POOLED',feature),find(reference,'POOLED',feature));
 return result;
}

export function readFusionContrasts(v:any,campaign:any){
 const d=campaign.dataset;
 if(!v||v.schema_version!=='fusion-direct-contrasts-1'||!validLabMarkers(v.markers)||!campaign.test_evaluated||!campaign.selection_frozen||v.campaign_id!==campaign.campaign_id||v.report_sha256!==campaign.report_sha256||v.dataset_id!==d.dataset_id||v.dataset_manifest_sha256!==d.manifest_sha256||!sha256(v.contrast_plan_sha256)||v.pretest_frozen!==true||v.test_reselection!==false||v.protocol?.bootstrap_replicates!==2000||v.protocol?.primary_block_days!==7||v.protocol?.confidence_level!==.95||v.protocol?.familywise_error_control_claimed!==false||!Array.isArray(v.contrasts)||!Array.isArray(v.rows))throw new Error('직접 비교의 데이터·TEST·사전 계획 근거가 다릅니다.');
 const expected=expectedFusionContrasts(campaign),key=(c:any)=>`${c.category}:${c.candidate_group_id}:${c.reference_group_id}`;
 if(v.contrasts.length!==16||new Set(v.contrasts.map(key)).size!==16||v.contrasts.some((c:any)=>!expected.some(e=>key(e)===key(c))||typeof c.contrast_id!=='string'||!c.contrast_id||c.contrast_id.length>128)||new Set(v.contrasts.map((c:any)=>c.contrast_id)).size!==16)throw new Error('다변량·통합·그래프의 사전16대조가 다릅니다.');
 const ids=new Set(v.contrasts.map((c:any)=>c.contrast_id)),stations=['ALL_NODES_MACRO',...d.node_ids],unique=new Set();
 const interval=(x:any)=>x===null||x&&finite(x.low)&&finite(x.high)&&x.low<=x.high&&x.confidence_level===.95&&Number.isInteger(x.finite_replicates)&&x.finite_replicates>=1900&&x.finite_replicates<=2000;
 if(v.rows.length!==16*stations.length*d.horizons_minutes.length*3)throw new Error('직접 비교의 전체 노드·예측시간·민감도 범위가 다릅니다.');
 for(const r of v.rows){
  const identity=`${r.contrast_id}:${r.station}:${r.horizon_minutes}:${r.block_days}`;
  if(!ids.has(r.contrast_id)||!stations.includes(r.station)||!d.horizons_minutes.includes(r.horizon_minutes)||![3,7,14].includes(r.block_days)||unique.has(identity)||!finite(r.candidate_rmse)||r.candidate_rmse<0||!finite(r.reference_rmse)||r.reference_rmse<0||!finite(r.rmse_improvement)||Math.abs(r.rmse_improvement-(r.reference_rmse-r.candidate_rmse))>1e-8||!interval(r.improvement_interval)||!interval(r.skill_interval))throw new Error('직접 비교 신뢰구간·기준 모델·모집단 대응이 다릅니다.');
  const skill=r.reference_rmse>0?1-r.candidate_rmse/r.reference_rmse:null;
  if(skill===null?r.skill_vs_reference!==null:!finite(r.skill_vs_reference)||Math.abs(skill-r.skill_vs_reference)>1e-8)throw new Error('직접 비교 Skill의 기준이 다릅니다.');
  const ci=r.improvement_interval,interpretation=ci?ci.low>0?'SUPPORTED_IMPROVEMENT_WITHIN_FIXED_TEST':ci.high<0?'SUPPORTED_WORSE_WITHIN_FIXED_TEST':'NO_CLEAR_DIFFERENCE_WITHIN_FIXED_TEST':'INSUFFICIENT_EVIDENCE';
  if(r.interpretation!==interpretation)throw new Error('직접 비교의 개선 판단과 구간이 다릅니다.');
  unique.add(identity);
 }
 if(v.contrasts.some((c:any)=>!categories.includes(c.category)))throw new Error('직접 비교의 목적이 다릅니다.');
 return v;
}
