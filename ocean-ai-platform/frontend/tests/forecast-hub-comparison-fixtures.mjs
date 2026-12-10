// Synthetic UI fixtures only; values are never claimed as saved real scores.
import {campaign,catalog,queue,queuePage,queueList,hash,hex,window as period} from './fusion-expansion-fixtures.mjs';
import {markers} from './prediction-lab-fixtures.mjs';
export {catalog,queue,queuePage,queueList,markers,hash,hex};
export function evaluatedCampaign({kind='SCALAR',locked=false}={}){
 const c=campaign('CLASSICAL',kind);c.dataset.clock_basis='NATIVE_TEST_FIXTURE';
 c.dataset.target_components=kind==='SCALAR'?['WATER_TEMP']:kind==='CIRCULAR'?['CURRENT_DIRECT_sin','CURRENT_DIRECT_cos']:['CURRENT_NUMERIC_X','CURRENT_NUMERIC_Y'];
 c.dataset.features=c.dataset.target_components.map(key=>({key})).concat([{key:'AIR_PRES'}]);
 c.dataset.split_counts={TRAIN:1200,VALIDATION:32,TEST:locked?undefined:32};
 c.dataset.nodes=c.dataset.nodes.map((n,i)=>({...n,coordinates:{latitude:34+i,longitude:126+i},coordinate_evidence:{basis:'SYNTHETIC_ONLY'}}));
 c.test_evaluated=!locked;c.selection_frozen=!locked;
 c.models=c.models.map(model=>{const ridge=model.family==='Ridge';
  const section=split=>({per_node:c.dataset.node_ids.map((node_id,ni)=>({node_id,per_horizon:c.dataset.horizons_minutes.map(horizon_minutes=>{
   const scale=split==='VALIDATION'?(ridge?1:2):(ridge?3:.5);
   return {horizon_minutes,mae:scale,rmse:scale+.125+ni*.01,bias:kind==='VECTOR'?null:ridge?-.25:.1,r2:kind==='SCALAR'?.5:null,skill_vs_persistence:ridge?(split==='TEST'?-5:.5):0,samples:32,
    component_bias:kind==='VECTOR'?[.25,-.75]:undefined};
  })}))});
  return {...model,parameters:ridge?{alpha:1}:{},validation:section('VALIDATION'),...(locked?{}:{test:section('TEST')})};
 });
 c.groups=c.groups.map(group=>({...group,model_ids:c.models.filter(m=>m.group_id===group.group_id).map(m=>m.model_id),parameters:group.family==='Ridge'?{alpha:1}:{},
  validation:{per_node_horizon:c.dataset.node_ids.flatMap(node_id=>c.dataset.horizons_minutes.map(horizon_minutes=>({node_id,horizon_minutes,selection_loss_mean:group.family==='Ridge'?1:2,selection_loss_std:null})))}}));
 c.selected_by_horizon={'60':'fg-ridge','360':'fg-ridge','1440':'fg-ridge'};
 return c;
}
export function hubFixture(c,project,patches=[]){
 const selection={originMode:'EXPANSION',item:'WATER_TEMP',station:'',source:'',grainKey:'',expansionId:c.expansion_id,caseId:c.case_id,campaignId:c.campaign_id,stage:'CLASSICAL',nodeIndex:0,horizonHours:1,split:'VALIDATION',modelIds:c.models.map(m=>m.model_id),component:'FIRST'};
 return {context:catalog(),queue:{...queue(),total_cases:60,prepared_cases:1},campaign:c,selection,selectedDataset:{caseId:c.case_id,targetItem:'WATER_TEMP',targetLabel:'수온',targetType:c.dataset.target_type,source:c.dataset.nodes[0].source,nodeIds:c.dataset.node_ids,nodes:c.dataset.nodes,window:period,splitCounts:c.dataset.split_counts,datasetId:c.dataset.dataset_id,manifestSha256:c.dataset.manifest_sha256,label:'합성 UI fixture',originMode:'EXPANSION'},
  items:[{value:'WATER_TEMP',label:'수온'}],stations:c.dataset.node_ids.map((value,i)=>({value,label:['통영 관측소','거제 관측소','부산 관측소'][i]})),datasets:[],referenceDatasets:[],groups:c.groups,models:c.models,metrics:[],selectedGroupId:c.selection_frozen?'fg-ridge':null,
  packet:null,rows:[],loading:false,detailLoading:false,error:'',unitLabel:c.dataset.target_type==='CIRCULAR'?'도 · 원문 각도 조건':'원천 수치 · 단위 미승인',targetLabel:'수온',
  comparison:{loading:false,error:'',offset:0,limit:500,totalRows:null},reliability:null,reliabilityError:'',reliabilityLoading:false,coverage:{start:'2024-01-01',end:'2026-06-30'},legacyStudies:[],researchRuns:[],totals:{},progress:{},modelFamilies:['Persistence','Ridge'],casePage:{index:0,totalPages:1,total:1},
  actions:{select:patch=>{patches.push(patch);project?.(patch);},refresh:()=>{},compare:()=>{},exportComparison:()=>{},setCasePage:()=>{}}};
}
