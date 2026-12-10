"""Prepare actual whole-inventory inputs in deterministic breadth-first order."""
from __future__ import annotations
import argparse
from collections import defaultdict,deque
from datetime import datetime,timezone
from pathlib import Path
from app.core.atomic_io import install_os_replace_retry
from app.services import fusion_expansion_catalog as catalog
from app.services import fusion_expansion_data as data


def preparation_order(cases):
 """Round-robin targets, sources, then stations; never rank by model scores."""
 groups=defaultdict(list)
 for c in cases:groups[(c['target_item'],c['source'])].append(c)
 queues={k:deque(sorted(v,key=lambda c:(0 if c['case_kind']=='NATIVE_CHANNEL_UNIVARIATE_LOCAL_FALLBACK'else 1,c['nodes'][0]['station'],c['case_id'])))for k,v in groups.items()}
 while queues:
  for key in sorted(list(queues)):
   yield queues[key].popleft()
   if not queues[key]:del queues[key]


def main(argv=None):
 install_os_replace_retry();parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--root',type=Path,default=catalog.ROOT);parser.add_argument('--build-catalog',action='store_true');parser.add_argument('--case-id');parser.add_argument('--max-cases',type=int,default=0);parser.add_argument('--all',action='store_true');parser.add_argument('--only-plan',action='store_true')
 args=parser.parse_args(argv)
 if args.build_catalog:catalog.build_catalog(root=args.root)
 full=catalog.private_catalog(root=args.root);cases=list(preparation_order(full['cases']))
 if args.case_id:cases=[c for c in cases if c['case_id']==args.case_id]
 if not args.all and not args.case_id and args.max_cases<=0 and not args.only_plan:parser.error('Explicit --max-cases, --case-id, --all or --only-plan is required')
 if args.max_cases>0:cases=cases[:args.max_cases]
 plan=dict(schema_version='fusion-expansion-preparation-order-1',catalog_sha256=full['catalog_sha256'],case_ids=[c['case_id']for c in cases],ordering='TARGET_SOURCE_ROUND_ROBIN_THEN_SINGLE_FALLBACK_AND_NATIVE_STATION',model_fits=0,test_values_decoded=False,producer=data.producer_binding())
 plan['plan_sha256']=catalog.digest(plan);catalog.write(args.root/'preparation-order.json',plan)
 if args.only_plan:return 0
 counts=defaultdict(int)
 for i,c in enumerate(cases):
  try:
   result=data.prepare_case(c['case_id'],output_root=args.root);state='READY_TRAIN_VALIDATION';detail=dict(dataset_id=result['dataset_id'],split_counts={s:v['rows']for s,v in result['manifest']['splits'].items()})
  except Exception as error:
   code=getattr(error,'code',type(error).__name__);state='RESOURCE_WAIT'if code.startswith('RESOURCE_WAIT')else'BLOCKED_ACTUAL_PREPARATION';detail=dict(reason_codes=[code])
  counts[state]+=1
  progress=dict(schema_version='fusion-expansion-preparation-progress-1',catalog_sha256=full['catalog_sha256'],order_plan_sha256=plan['plan_sha256'],attempted=i+1,requested=len(cases),whole_catalog_cases=len(full['cases']),counts=dict(counts),last_case_id=c['case_id'],last_status=state,last_detail=detail,as_of=datetime.now(timezone.utc).isoformat(),disk_free_bytes=data.shutil.disk_usage(args.root).free,model_fits=0,test_values_decoded=False)
  catalog.write(args.root/'preparation-progress.json',progress)
  print(catalog.canonical({k:v for k,v in progress.items()if k not in {'last_detail'}}).decode('utf8'),flush=True)
  if state=='RESOURCE_WAIT':return 2
 return 0


if __name__=='__main__':raise SystemExit(main())
