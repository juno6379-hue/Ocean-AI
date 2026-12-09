"""Prepare private typed multi-node TRAIN/VALIDATION packets; never train or push."""
from __future__ import annotations

import argparse
from datetime import datetime,timezone
import json
from pathlib import Path

from app.core.atomic_io import install_os_replace_retry
from app.services import fusion_dataset as data


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-root',type=Path,default=data.ROOT)
    parser.add_argument('--profiles',nargs='+',choices=['water','salinity','speed','direction','vector','tide'],default=['water','salinity','speed','direction','vector'])
    parser.add_argument('--legacy-recovery-only',action='store_true')
    args=parser.parse_args(argv);install_os_replace_retry();args.output_root.mkdir(parents=True,exist_ok=True)
    if args.legacy_recovery_only:
        from app.services import fusion_legacy_dataset
        value=fusion_legacy_dataset.prepare_all(output_root=args.output_root/'legacy-recovery')
        print(json.dumps({k:value[k]for k in ('status','requested_codes','ready','blocked','test_values_decoded','model_fits')}),flush=True)
        return 0 if value['blocked']==0 else 1
    inventory=data.recovery_inventory(output_root=args.output_root)
    receipt=dict(schema_version='fusion-preparation-execution-1',created_at_utc=datetime.now(timezone.utc).isoformat(),status='RUNNING',producer_sha256=data.sha(data.__file__),inventory_channels=inventory['channels'],model_fits=0,test_values_decoded=False,profiles=[])
    status_path=args.output_root/'actual-preparation.json';data._write(status_path,receipt)
    choices={'water':('SCALAR','WATER_TEMP'),'salinity':('SCALAR','SALINITY'),'speed':('SCALAR','CURRENT_SPEED'),'direction':('CIRCULAR','CURRENT_DIRECT'),'vector':('VECTOR','CURRENT_SPEED'),'tide':('SCALAR','TIDE_LEVEL_VEGA')}
    for profile in args.profiles:
        kind,item=choices[profile]
        try:
            spec=data.default_spec(kind,item,**(dict(stations=('DT_0001','DT_0013','DT_0014'),source='GR_OBS_ST')if profile=='tide'else{}))
            value=data.prepare_dataset(spec,output_root=args.output_root)
            manifest=value['manifest']
            brief=dict(profile=profile,status='READY_TRAIN_VALIDATION',dataset_id=value['dataset_id'],manifest_sha256=value['manifest_sha256'],nodes=[n['station']for n in manifest['nodes']],representation=manifest['representation'],features=len(manifest['features']),target_components=manifest['component_count'],splits={k:dict(rows=v['rows'],qualified_months=sum(c['qualified']for c in v['coverage']))for k,v in manifest['splits'].items()})
        except Exception as error:
            brief=dict(profile=profile,status='BLOCKED',reason_code=error.code if isinstance(error,data.FusionError)else type(error).__name__)
        receipt['profiles'].append(brief);receipt['updated_at_utc']=datetime.now(timezone.utc).isoformat();data._write(status_path,receipt)
        print(json.dumps(brief),flush=True)
    receipt['status']='PREPARATION_COMPLETE'if all(p['status']=='READY_TRAIN_VALIDATION'for p in receipt['profiles'])else'PARTIAL_PREPARATION_WITH_BLOCKERS'
    data._write(status_path,receipt)
    return 0 if receipt['status']=='PREPARATION_COMPLETE'else 1


if __name__=='__main__':raise SystemExit(main())
