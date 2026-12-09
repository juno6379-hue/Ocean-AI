"""Seal before-TEST contrasts or evaluate the fixed pairs after TEST release."""
import argparse
import json
from pathlib import Path

from app.services import fusion_contrasts as contrasts


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--freeze',nargs=5,metavar='CAMPAIGN')
    mode.add_argument('--campaign')
    p.add_argument('--expected-plan-sha256');p.add_argument('--expected-report-sha256')
    p.add_argument('--benchmark-root',type=Path);p.add_argument('--output-root',type=Path)
    a=p.parse_args(argv)
    if a.freeze:
        result=contrasts.freeze(a.freeze,benchmark_root=a.benchmark_root,output_root=a.output_root)
    else:
        if not a.expected_plan_sha256 or not a.expected_report_sha256:p.error('evaluate requires both expected SHA256 values')
        result=contrasts.evaluate(a.campaign,expected_plan_sha256=a.expected_plan_sha256,expected_report_sha256=a.expected_report_sha256,
            benchmark_root=a.benchmark_root,output_root=a.output_root)
    print(json.dumps(result,sort_keys=True))


if __name__=='__main__':main()
