"""Bounded standalone holdout runner; no primary-worker/model/source mutation."""
from __future__ import annotations
import os
for _name in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','NUMEXPR_NUM_THREADS'):
    os.environ[_name]='1'

import argparse
import json
from pathlib import Path


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase',choices=('prepare','finalize'),default='prepare')
    parser.add_argument('--dataset-id');parser.add_argument('--manifest-sha256');parser.add_argument('--holdout-id')
    parser.add_argument('--preparation-receipt',type=Path)
    parser.add_argument('--root',type=Path);parser.add_argument('--data-root',type=Path)
    args=parser.parse_args(argv)
    from app.services import fusion_station_holdout as service
    try:
        if args.phase=='finalize':
            if not args.holdout_id:parser.error('--holdout-id is required for finalize')
            report=service.finalize_holdouts(args.holdout_id,root=args.root,data_root=args.data_root)
            print(json.dumps(dict(status='TEST_EVALUATED',holdout_id=report['holdout_id'],folds=len(report['folds']))));return 0
        if args.preparation_receipt:
            packet=json.loads(args.preparation_receipt.read_bytes());profiles=packet['profiles']
        else:
            if not args.dataset_id or not args.manifest_sha256:parser.error('dataset-id/manifest-sha256 or preparation-receipt required')
            profiles=[dict(dataset_id=args.dataset_id,manifest_sha256=args.manifest_sha256)]
        result=[]
        for profile in profiles:
            value=service.prepare_holdouts(profile['dataset_id'],profile['manifest_sha256'],root=args.root,data_root=args.data_root)
            result.append(dict(dataset_id=profile['dataset_id'],holdout_id=value['holdout_id'],pretest_sha256=value['pretest_sha256'],folds=len(value['folds']),path=value['path']))
        root=args.root or service.ROOT
        receipt=dict(schema_version=service.VERSION,status='PRETEST_CLOSED',studies=result,folds=sum(r['folds']for r in result),test_values_decoded=False,operational_writes=0)
        service.save(root/'actual-pretest-completion.json',receipt)
        print(json.dumps(dict(status='PRETEST_CLOSED',studies=len(result),folds=receipt['folds'],test_values_decoded=False)));return 0
    except Exception as error:
        print(json.dumps(dict(status='FAILED',error_type=type(error).__name__,reason=str(error)),ensure_ascii=True));return 1


if __name__=='__main__':raise SystemExit(main())
