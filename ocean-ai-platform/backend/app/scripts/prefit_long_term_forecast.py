"""Launch exactly two owner-bound staged TRAIN/VALIDATION processes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    from app.core.atomic_io import install_os_replace_retry
    install_os_replace_retry()
    from app.services.long_term_forecast_prefit import freeze_launch, worker_loop, _write
    parser = argparse.ArgumentParser()
    parser.add_argument('--study-id')
    parser.add_argument('--preparation-plan', type=Path)
    parser.add_argument('--data-root', type=Path)
    parser.add_argument('--owner-pid', type=int)
    parser.add_argument('--job-id', action='append')
    parser.add_argument('--max-jobs-per-worker', type=int)
    parser.add_argument('--launch', type=Path)
    parser.add_argument('--worker-index', type=int)
    args = parser.parse_args()
    if args.launch is not None:
        if args.worker_index not in {0, 1}:
            parser.error('--worker-index must be 0 or 1')
        result = worker_loop(args.launch, args.worker_index)
        print(json.dumps({k: result.get(k) for k in ('worker_index', 'status', 'published', 'failed', 'stop_reason', 'test_opened')}), flush=True)
        return
    if any(v is None for v in (args.study_id, args.preparation_plan, args.data_root, args.owner_pid)):
        parser.error('--study-id --preparation-plan --data-root --owner-pid are required')
    path, launch = freeze_launch(args.study_id, args.preparation_plan, args.data_root,
                                expected_owner_pid=args.owner_pid, job_ids=args.job_id,
                                max_jobs_per_worker=args.max_jobs_per_worker)
    processes = []
    for slot in range(2):
        stdout = (path.parent / ('worker-' + str(slot) + '.stdout.log')).open('wb')
        stderr = (path.parent / ('worker-' + str(slot) + '.stderr.log')).open('wb')
        try:
            process = subprocess.Popen([sys.executable, '-m', 'app.scripts.prefit_long_term_forecast',
                                        '--launch', str(path), '--worker-index', str(slot)],
                                       stdout=stdout, stderr=stderr, env=os.environ.copy(),
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        finally:
            stdout.close()
            stderr.close()
        processes.append(process)
    _write(path.parent / 'supervisor.json', dict(schema_version='long-term-prefit-supervisor-1',
           launch_sha256=launch['launch_sha256'], supervisor_pid=os.getpid(), workers=2,
           worker_pids=[p.pid for p in processes], inherits_inference_environment=True,
           cli_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), test_opened=False))
    # Child ownership is bound to the authoritative coordinator, not an unbounded
    # independent daemon. Every child exits after its current job on owner loss.
    codes = [p.wait() for p in processes]
    _write(path.parent / 'supervisor-result.json', dict(exit_codes=codes, worker_count=2, test_opened=False))
    print(json.dumps(dict(launch_directory=str(path.parent), worker_exit_codes=codes, workers=2, test_opened=False)), flush=True)
    if any(code != 0 for code in codes):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
