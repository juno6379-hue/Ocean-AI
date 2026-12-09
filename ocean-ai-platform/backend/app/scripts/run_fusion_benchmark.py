"""Prepare and run an isolated typed local/pooled/spatial development study."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    select=parser.add_mutually_exclusive_group(required=True)
    select.add_argument('--campaign-id')
    select.add_argument('--dataset-id')
    select.add_argument('--dataset-spec',type=Path)
    select.add_argument('--target-type',choices=['SCALAR','CIRCULAR','VECTOR'])
    parser.add_argument('--target-item')
    parser.add_argument('--manifest-sha256')
    parser.add_argument('--models',help='Comma-separated predeclared model IDs; default is the implemented catalogue')
    parser.add_argument('--max-candidates',type=int)
    parser.add_argument('--output-root',type=Path)
    parser.add_argument('--data-root',type=Path)
    parser.add_argument('--prepare-only',action='store_true')
    args=parser.parse_args()
    for key in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','NUMEXPR_NUM_THREADS'):os.environ[key]='1'
    from app.core.atomic_io import install_os_replace_retry
    install_os_replace_retry()
    from app.services import fusion_dataset as data,fusion_benchmark as benchmark
    if args.campaign_id:cid=args.campaign_id
    else:
        if args.dataset_id:
            if not args.manifest_sha256:parser.error('--dataset-id requires --manifest-sha256')
            dataset_id,manifest_sha=args.dataset_id,args.manifest_sha256
        else:
            if args.dataset_spec:spec=json.loads(args.dataset_spec.read_bytes())
            else:
                item=args.target_item or ('WATER_TEMP' if args.target_type=='SCALAR' else 'CURRENT_DIRECT' if args.target_type=='CIRCULAR' else 'CURRENT_SPEED')
                spec=data.default_spec(args.target_type,item)
            options={'output_root':args.data_root} if args.data_root else {}
            prepared=data.prepare_dataset(spec,**options)
            dataset_id,manifest_sha=prepared['dataset_id'],prepared['manifest_sha256']
        value=benchmark.create_campaign(dataset_id,manifest_sha,model_ids=args.models.split(',') if args.models else None,root=args.output_root,data_root=args.data_root)
        cid=value['campaign_id']
    if not args.prepare_only:benchmark.run_campaign(cid,root=args.output_root,max_candidates=args.max_candidates)
    value=benchmark.get_campaign(cid,root=args.output_root)
    print(json.dumps({key:value[key] for key in ('campaign_id','status','phase','total_candidates','completed_candidates','failed_candidates','selection_frozen','test_evaluated')},sort_keys=True))


if __name__=='__main__':main()
