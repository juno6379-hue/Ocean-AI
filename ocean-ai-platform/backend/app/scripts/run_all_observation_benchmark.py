"""Create/resume an isolated all-observation scalar development comparison."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--request',type=Path,help='Frozen request JSON; no credentials or production DB writes')
    source.add_argument('--campaign-id')
    parser.add_argument('--output-root',type=Path)
    parser.add_argument('--max-fits',type=int,help='Bounded implementation check; leaves remaining candidates queued')
    parser.add_argument('--create-only',action='store_true')
    args = parser.parse_args()
    # Set before numpy/torch imports. Existing long-term workers are unaffected.
    for name in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','NUMEXPR_NUM_THREADS'):
        os.environ[name] = '1'
    from app.core.atomic_io import install_os_replace_retry
    install_os_replace_retry()
    from app.services import all_observation_benchmark as benchmark
    if args.request:
        result = benchmark.create_benchmark(json.loads(args.request.read_bytes()),root=args.output_root)
        campaign_id = result['benchmark_id']
    else:
        campaign_id = args.campaign_id
    if not args.create_only:
        benchmark.run_benchmark(campaign_id,root=args.output_root,max_fits=args.max_fits)
    result = benchmark.get_campaign(campaign_id,root=args.output_root)
    print(json.dumps({key:result[key] for key in ('campaign_id','status','phase','total_jobs','completed_jobs',
        'blocked_jobs','completed_candidates','failed_candidates','selection_frozen','test_evaluated')},ensure_ascii=False))


if __name__ == '__main__':
    main()
