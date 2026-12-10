import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {compile,frontend} from './qc-sample-workspace-runtime.mjs';
import {catalog,queue,queuePage,queueList,campaign,comparison,reliability,expansion,campaignId,hash,hex} from './fusion-expansion-fixtures.mjs';
const contract=await import(compile(resolve(frontend,'data/fusionExpansion.ts')));
const plot=await import(compile(resolve(frontend,'data/fusionModels.ts')));

test('Catalog preserves all native items, exact channels, legacy denominator and candidates without calling them complete',()=>{
 const c=catalog();assert.equal(contract.readExpansionContext(c),c);assert.equal(c.items.length,218);assert.equal(c.channels.length,2127);assert.equal(c.legacy_entities.length,325);assert.equal(c.cases.filter(r=>r.status==='READY_TRAIN_VALIDATION').length,1);assert.equal(contract.readExpansionList(queueList()).length,1);const page=contract.readExpansionQueue(queuePage(queue(c)),expansion,c);assert.equal(page.cases.length,50);assert.equal(page.total_cases,60);
 for(const mutate of [v=>v.channels.push(v.channels[0]),v=>v.items.pop(),v=>v.channels[0].case_ids=['fcase-'+hex(999,24)],v=>v.cases[0].nodes[0].grain={depth_step:'different'},v=>v.cases[0].node_ids.reverse(),v=>v.items[0].reason_codes=null,v=>v.legacy_entities.push(v.legacy_entities[0])]){const wrong=structuredClone(c);mutate(wrong);assert.throws(()=>contract.readExpansionContext(wrong));}
});

test('Exact filters do not collapse stations, sources or grains and unknown auxiliary items remain searchable',()=>{
 const c=catalog(),first=c.channels[0],q={source:first.source,station:first.station,item:first.item};const selected=contract.filterExpansionChannels(c.channels,q);assert.ok(selected.length>0);assert.ok(selected.every(r=>r.source===first.source&&r.station===first.station&&r.item===first.item));assert.ok(contract.filterExpansionChannels(c.channels,{item:'GNSS_X'}).length>0);assert.ok(contract.filterExpansionChannels(c.channels,{search:'GNSS_COORDINATE_PROTOCOL_REQUIRED'}).every(r=>r.item==='GNSS_X'));assert.equal(contract.expansionGrain({depth_step:0,depth_from:-1,depth_to:null}),'depth_step: 0 · depth_from: -1');
});

test('Stage, node-specific population, global population and exact dataset bindings must all match',()=>{
 const c=campaign(),keys=c.models.map(m=>m.model_id),body={split:'TEST',node_index:0,horizon_hours:1,model_ids:keys};assert.equal(contract.readExpansionCampaign(c,campaignId),c);const p=comparison(c,body);assert.equal(contract.readExpansionComparison(p,c,'TEST',0,1,keys),p);assert.equal(contract.expansionPairHash(c,'TEST',0),c.pair_population_sha256_by_node.TEST[c.dataset.node_ids[0]]);
 for(const mutate of [v=>v.stage='DEEP',v=>v.expansion_id='fexp-'+hex(999,24),v=>v.case_id='fcase-'+hex(999,24),v=>v.pair_population_sha256=c.pair_population_sha256.TEST,v=>v.global_pair_population_sha256=hex(999),v=>v.node_id='FOREIGN',v=>v.dataset_manifest_sha256=hex(999),v=>v.metrics[0].skill_vs_persistence=Infinity,v=>v.metrics[0].r2=NaN,v=>v.metrics[0].rmse=-1,v=>v.rows[0].pair_id='foreign',v=>v.rows[0].target_time='2026-02-01 06:00:00']){const wrong=structuredClone(p);mutate(wrong);assert.throws(()=>contract.readExpansionComparison(wrong,c,'TEST',0,1,keys));}
 const sourceWrong=structuredClone(c);sourceWrong.dataset.nodes[0].grain={depth_step:'different'};assert.throws(()=>contract.readExpansionCampaign(sourceWrong,campaignId,catalog(),expansion));
 const wrong=structuredClone(c);delete wrong.pair_population_sha256_by_node;assert.throws(()=>contract.expansionPairHash(wrong,'TEST',0));
});

test('Before frozen TEST no score can pass through, while circular and numeric-vector exports preserve raw components',()=>{
 for(const kind of ['SCALAR','CIRCULAR','VECTOR']){const c=campaign('CLASSICAL',kind),keys=c.models.map(m=>m.model_id),body={split:'TEST',node_index:0,horizon_hours:1,model_ids:keys},p=comparison(c,body);contract.readExpansionComparison(p,c,'TEST',0,1,keys);const csv=plot.fusionCSV(p);assert.match(csv,/dataset_manifest_sha256/);assert.match(csv,new RegExp('actual_'+c.dataset.target_components[0]));if(kind==='CIRCULAR'){const rows=plot.plotRows(p,'FIRST');assert.ok(Math.abs(rows[0].display_errors[keys[0]]-2)<1e-10);assert.ok(Math.abs(rows[1].display_actual-361)<1e-10);}c.selection_frozen=false;assert.throws(()=>contract.readExpansionComparison(p,c,'TEST',0,1,keys));}
});

test('Queue report cannot silently change catalog or refer to foreign cases and stage campaign IDs',()=>{
 const c=catalog(),q=queuePage(queue(c));for(const mutate of [v=>v.catalog_sha256=hex(999),v=>v.cases[0].case_id='fcase-'+hex(999,24),v=>v.cases[0].campaign_ids.CLASSICAL='foreign',v=>v.cases[0].campaign_ids.OTHER=campaignId,v=>v.total_cases=50,v=>v.stage_counts.CLASSICAL.total=50]){const wrong=structuredClone(q);mutate(wrong);assert.throws(()=>contract.readExpansionQueue(wrong,expansion,c));}assert.equal(q.catalog_sha256,hash);
});

test('Downloads carry source, stage, both population hashes and full precision raw and wrapped residuals',()=>{
 const c=campaign('CLASSICAL','CIRCULAR'),keys=c.models.map(m=>m.model_id),p=comparison(c,{split:'TEST',node_index:0,horizon_hours:1,model_ids:keys});const csv=contract.expansionComparisonCSV(p,c);for(const field of ['scope_version','expansion_id','case_id','stage','pair_population_sha256','global_pair_population_sha256','source','station','grain','layout','actual_sin',keys[0]+'_wrapped_error_degrees'])assert.ok(csv.includes('"'+field+'"'));assert.ok(csv.includes(String(p.rows[0].actual[0])));assert.ok(csv.includes(c.dataset.nodes[0].source));
});

test('A single classical reference is retained when another neural seed is displayed and strong baselines remain in defaults',()=>{
 const groups=[{group_id:'p',family:'Persistence',scope:'LOCAL',feature_set:'UNIVARIATE'},{group_id:'s',family:'SeasonalNaive',scope:'LOCAL',feature_set:'UNIVARIATE'},...Array.from({length:12},(_,i)=>({group_id:'r'+i,family:'Ridge',scope:'POOLED',feature_set:'MULTIVARIATE',parameters:{alpha:1}}))];const chosen=contract.defaultExpansionGroups(groups,'r11');assert.equal(chosen[0],'r11');assert.ok(chosen.includes('p')&&chosen.includes('s'));assert.ok(chosen.length<=10);
 const models=[{model_id:'reference-one',group_id:'p',status:'SUCCEEDED',seed:1,reference_stage:'CLASSICAL'},...[1,2,3].map(seed=>({model_id:'nn-'+seed,group_id:'nn',status:'SUCCEEDED',seed,reference_stage:null}))];assert.deepEqual(contract.expansionSelectedModels(models,['p','nn'],'2').map(m=>m.model_id),['reference-one','nn-2']);assert.equal(contract.expansionSelectedModels(models,['p','nn'],'ALL').length,4);
 assert.equal(contract.expansionRunAvailable({stage_status:{DEEP:{campaign_available:true,status:'BLOCKED_CLASSICAL_STAGE_INPUT'}}},'DEEP'),false,'The authoritative queue closes a skipped deep stage even if a precreated plan exists');
});

test('Explicit reported-grain feature binding never changes zero-valued depth fields to NULL',()=>{
 const c=catalog(),target=c.cases[0].nodes[0],cov=c.channels.find(x=>x.station===target.station&&x.source===target.source&&x.item!==c.cases[0].target_item);assert.ok(cov);cov.grain={depth_step:'0',depth_from:'0',depth_to:'0'};target.feature_bindings={[cov.item]:{choice_id:cov.choice_id,source:cov.source,station:cov.station,grain:cov.grain,target_grain:target.grain,binding_basis:'EXACT_REPORTED_GRAIN_SYNTHETIC_FIXTURE'}};contract.readExpansionContext(c);const wrong=structuredClone(c);wrong.cases[0].nodes[0].feature_bindings[cov.item].grain={depth_step:null,depth_from:null,depth_to:null};assert.throws(()=>contract.readExpansionContext(wrong),/공변량/);
});

test('Ragged sources can exclude a node only with explicit frozen-before-fit readiness reasons',()=>{
 const context=catalog(),c=campaign(),missing=c.dataset.node_ids.at(-1);c.dataset.node_ids=c.dataset.node_ids.slice(0,-1);c.dataset.nodes=c.dataset.nodes.slice(0,-1);c.dataset.declared_node_count=3;c.dataset.excluded_nodes_before_fit=[{node_id:missing,reason_codes:['ACTUAL_TRAIN_OR_VALIDATION_COVERAGE_OR_ORIGINS_INSUFFICIENT']}];contract.readExpansionCampaign(c,campaignId,context,expansion);const wrong=structuredClone(c);wrong.dataset.excluded_nodes_before_fit=[];assert.throws(()=>contract.readExpansionCampaign(wrong,campaignId,context,expansion),/제외 근거/);wrong.dataset.layout='SYNCHRONOUS_NODE_CUBE';assert.throws(()=>contract.readExpansionCampaign(wrong,campaignId,context,expansion));
});

test('Ragged uncertainty binds stage, dataset, selected policy, node-specific reports and equal-node Macro intervals',()=>{
 const c=campaign(),value=reliability(c),checked=contract.readExpansionReliability(value,c);assert.equal(checked.analysis.rows.length,18);assert.equal(checked.analysis.ragged_macro_intervals.length,18);
 for(const mutate of [v=>v.stage='DEEP',v=>v.reliability_sha256=hex(999),v=>v.comparison_sha256=hex(999),v=>v.report.per_node[c.dataset.node_ids[0]].station_ids=['FOREIGN'],v=>v.report.node_macro_intervals[0].nodes=1,v=>v.report.node_macro_intervals[0].seed_replicates=3,v=>v.report.node_macro_intervals[0].improvement_ci=[2,1],v=>v.report.node_macro_intervals[0].valid_replicates=100,v=>v.report.node_macro_intervals[0].selected_by_validation=true]){const wrong=structuredClone(value);mutate(wrong);assert.throws(()=>contract.readExpansionReliability(wrong,c));}
 const pending=structuredClone(value);pending.report.node_macro_intervals[0]={...pending.report.node_macro_intervals[0],status:'INSUFFICIENT_CALENDAR_BLOCKS',nonempty_blocks:2,valid_replicates:0,rmse_ci:null,improvement_ci:null};contract.readExpansionReliability(pending,c);c.test_evaluated=false;assert.throws(()=>contract.readExpansionReliability(value,c));
});
