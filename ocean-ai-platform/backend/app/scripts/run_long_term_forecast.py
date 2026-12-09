"""Local explicit one-worker runner; no production registry/DB mutation."""
import argparse,json,time
from pathlib import Path


def main():
    # Install before runner/model/data imports. Path.replace and artifact/status
    # atomic writes then share the same bounded, process-local I/O protection.
    from app.core.atomic_io import install_os_replace_retry
    install_os_replace_retry()
    from app.services.long_term_forecast_runner import run_campaign,request_stop
    parser=argparse.ArgumentParser()
    parser.add_argument('--study-id',required=True)
    parser.add_argument('--preparation-plan',type=Path)
    parser.add_argument('--data-root',type=Path)
    parser.add_argument('--max-jobs',type=int)
    parser.add_argument('--local-pipeline',action='store_true',help='Run source-verified LOCAL fits while other source files prepare; pooled/TEST remain locked')
    parser.add_argument('--request-stop',action='store_true',help='Ask the current control-enabled worker to finish its current job and exit')
    args=parser.parse_args()
    if args.request_stop:
        print(json.dumps(request_stop(args.study_id),ensure_ascii=False));return
    if args.preparation_plan is None or args.data_root is None:parser.error('--preparation-plan and --data-root are required for execution')
    if args.max_jobs is not None and args.max_jobs<1:parser.error('--max-jobs must be positive')
    import os,hashlib
    from app.core import atomic_io
    from app.services import long_term_forecast_study as campaign
    receipt=dict(atomic_io.installation_info(),worker_pid=os.getpid(),recorded_at_unix=time.time(),
        helper_sha256=hashlib.sha256(Path(atomic_io.__file__).read_bytes()).hexdigest(),
        cli_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    runtime=campaign._folder(args.study_id)/('atomic-io-runtime-'+str(os.getpid())+'-'+str(time.time_ns())+'.json')
    temporary=runtime.with_name(runtime.name+'.tmp');temporary.write_text(json.dumps(receipt,sort_keys=True),encoding='utf-8');os.replace(temporary,runtime)
    previous=None
    while True:
        result=run_campaign(args.study_id,args.preparation_plan,args.data_root,max_jobs=args.max_jobs,local_pipeline=args.local_pipeline)
        summary={key:result.get(key) for key in ['study_id','status','phase','completed_jobs','failed_jobs',
            'total_jobs','selection_frozen','test_evaluated','full_requested_scope_completed','job_counts']}
        summary['comparison_views']=len(result.get('comparison_views',[]))
        summary['source_scanned_files']=result.get('preparation',{}).get('scanned_files')
        line=json.dumps(summary,ensure_ascii=False)
        if line!=previous:print(line,flush=True);previous=line
        if (args.max_jobs is not None or not args.local_pipeline or result.get('status') in {'DATA_BLOCKED','FAILED','SUCCEEDED'}
            or result.get('test_evaluated') is True or result.get('phase') in {'FIT_FAILURES_TEST_CLOSED','CONTROLLED_STOP_PENDING_RESUME'}):
            break
        # One local process continues from newly READY sources into the frozen
        # global matrix. No synthetic rows or hidden source narrowing are used.
        time.sleep(30)


if __name__=='__main__':main()
