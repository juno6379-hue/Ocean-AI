"""Run the declared whole-catalog typed forecast queue without source mutation."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import time


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expansion-id')
    parser.add_argument('--create',action='store_true')
    parser.add_argument('--root',type=Path)
    parser.add_argument('--data-root',type=Path)
    parser.add_argument('--max-candidates',type=int)
    parser.add_argument('--prepare-only',action='store_true')
    parser.add_argument('--continue',dest='continuous',action='store_true')
    parser.add_argument('--interval-seconds',type=int,default=30)
    args=parser.parse_args(argv)
    if args.max_candidates is not None and args.max_candidates<1:parser.error('max-candidates must be positive')
    if not 5<=args.interval_seconds<=300:parser.error('interval-seconds must be5..300')
    for key in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','NUMEXPR_NUM_THREADS'):
        os.environ[key]='1'
    from app.core.atomic_io import install_os_replace_retry
    install_os_replace_retry()
    from app.services import fusion_expansion_benchmark as benchmark
    import torch
    torch.set_num_threads(1)
    if args.create:
        result=benchmark.create_expansion(root=args.root,data_root=args.data_root)
        identifier=result['expansion_id']
    else:
        identifier=args.expansion_id
    if not identifier:parser.error('--create or --expansion-id is required')
    while True:
        result=benchmark.run_expansion(identifier,root=args.root,max_candidates=args.max_candidates,prepare_only=args.prepare_only)
        print(json.dumps({k:result[k]for k in ('expansion_id','status','phase','prepared_cases','total_cases','stage_counts','test_evaluated_campaigns')},ensure_ascii=False),flush=True)
        if not args.continuous or args.max_candidates or args.prepare_only or result['phase']=='ALL_DECLARED_STAGES_CLOSED':return 0
        time.sleep(args.interval_seconds)


if __name__=='__main__':raise SystemExit(main())
