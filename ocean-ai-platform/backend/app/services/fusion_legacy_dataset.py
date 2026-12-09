"""Separate tide-only recovery; never change the frozen multivariate population.

Only TRAIN/VALIDATION annual caches are used. Streaming NPY reads omit the
trailing Jan-1 TEST-boundary floating-point row in the final annual archive.
"""
from __future__ import annotations
from pathlib import Path
import gzip
import zipfile
import numpy as np
from app.services import fusion_dataset as data
from app.services import long_term_forecast_data as old

VERSION='fusion-legacy-univariate-data-1'
LEGACY_ROOT=Path('D:/AI_Observation/outputs/long-term-forecast-20261209')
ROOT=data.ROOT/'legacy-recovery'


def pretest_array(path, cutoff_serial, target):
    with zipfile.ZipFile(path)as archive:
        with archive.open('hour_end_serial.npy')as stream:
            serial=np.lib.format.read_array(stream,allow_pickle=False)
        count=int(np.searchsorted(serial,cutoff_serial,side='left'))
        with archive.open('means.npy')as stream:
            version=np.lib.format.read_magic(stream)
            shape,fortran,dtype=(np.lib.format.read_array_header_1_0(stream)if version==(1,0)else np.lib.format.read_array_header_2_0(stream))
            if fortran or dtype.hasobject or len(shape)!=2 or shape[0]!=len(serial)or not 0<=target<shape[1]:
                raise data.FusionError('LEGACY_CACHE_ARRAY_SCHEMA_INVALID')
            size=count*shape[1]*dtype.itemsize;binary=stream.read(size)
            if len(binary)!=size:raise data.FusionError('LEGACY_CACHE_TRUNCATED')
            values=np.frombuffer(binary,dtype=dtype).reshape(count,shape[1])[:,target].copy()
        return serial[:count].copy(),values


def prepare_station(station, *, output_root=ROOT, legacy_root=LEGACY_ROOT):
    legacy_root=Path(legacy_root)
    saved_path=data._safe(legacy_root/('station-'+station+'-private.json'),legacy_root)
    saved=data._read(saved_path);summary=saved['summary'];plan=data._read(legacy_root/'active-data-plan.json');old._verified_plan(plan)
    if saved['plan_sha256']!=plan['plan_sha256']or summary['readiness_status']!='UNIVARIATE_ONLY_SEPARATE_STUDY_REQUIRED':
        raise data.FusionError('LEGACY_UNIVARIATE_SEPARATE_RECOVERY_NOT_APPLICABLE')
    if summary.get('item_code')not in old.TIDES or summary.get('target_array_index')!=old.TIDES.index(summary['item_code']):
        raise data.FusionError('LEGACY_EXACT_TARGET_CHANNEL_NOT_VERIFIED')
    p=plan['policy'];a=old._serial(p['train_start']);b=old._serial(p['train_end']);c=old._serial(p['validation_end']);target=summary['target_array_index']
    receipts=[r for r in saved['receipts']if int(r['year'])<old._native(p['validation_end']).year]
    serials=[];columns=[];lineage=[]
    for r in receipts:
        if r.get('station_code')!=station or r.get('channel_names',[])[target]!=summary['item_code']:
            raise data.FusionError('LEGACY_SOURCE_STATION_OR_CHANNEL_IDENTITY_CHANGED')
        if r['receipt_sha256']!=old.digest({k:v for k,v in r.items()if k!='receipt_sha256'}):raise data.FusionError('LEGACY_RECEIPT_CONTENT_CHANGED')
        path=data._safe(r['arrays']['path'],legacy_root)
        if data.sha(path)!=r['arrays']['sha256']:raise data.FusionError('LEGACY_CACHE_SHA_CHANGED')
        source=data._safe(Path(plan['source_root'])/r['source']['relative'],plan['source_root']);stat=source.stat()
        if (stat.st_size,stat.st_mtime_ns)!=(r['source']['bytes'],r['source']['mtime_ns']):raise data.FusionError('LEGACY_ORIGINAL_SOURCE_STAT_CHANGED')
        times,values=pretest_array(path,c,target);serials.append(times);columns.append(values)
        lineage.extend(dict(hour_serial=int(t),row_id=data.digest(dict(station=station,item=summary['item_code'],hour_serial=int(t),source_sha256=r['source']['sha256'],cache_sha256=r['arrays']['sha256'],value=float(v))),cache_sha256=r['arrays']['sha256'],source_sha256=r['source']['sha256'])for t,v in zip(times,values)if np.isfinite(v))
    serial=np.concatenate(serials);values=np.concatenate(columns)
    if len(np.unique(serial))!=len(serial)or np.any(np.diff(serial)!=1):raise data.FusionError('LEGACY_ANNUAL_CACHE_GRID_INCOMPLETE')
    valid=np.isfinite(values);monthly=old._month_coverage(serial,valid,p['train_start'],p['train_end'])
    qualified=sum(m['coverage']>=p['min_month_coverage']for m in monthly)
    lookup={int(t):i for i,t in enumerate(serial)};ids={r['hour_serial']:r['row_id']for r in lineage}
    parts={s:dict(x=[],y=[],origins=[],targets=[],pairs=[],membership=[])for s in ('TRAIN','VALIDATION')}
    for index,t in enumerate(serial):
        t=int(t)
        if t%24 or t-167<a or index<167 or not valid[index-167:index+1].all():continue
        future=[t+h for h in old.HORIZON_HOURS];target_indices=[lookup.get(h)for h in future]
        if any(i is None or not valid[i]for i in target_indices):continue
        split='TRAIN'if t<b else'VALIDATION';boundary=b if split=='TRAIN'else c
        if t<a or t>=boundary or max(future)>=boundary:continue
        origin=old._clock(t);targets=[old._clock(h)for h in future]
        member=dict(station=station,item=summary['item_code'],origin_time=origin,target_times=targets,feature_first_serial=t-167,feature_last_serial=t,feature_count=168,feature_clock_step_hours=1,target_row_ids=[ids[h]for h in future],origin_row_id=ids[t],split=split)
        pair=data.digest(member);member['pair_id']=pair;part=parts[split]
        part['x'].append(values[index-167:index+1]);part['y'].append(values[target_indices]);part['origins'].append(origin);part['targets'].append(targets);part['pairs'].append(pair);part['membership'].append(member)
    fit_targets=sorted({t for row in parts['TRAIN']['targets']for t in row});fit_months=sorted({t[:7]for t in fit_targets});reasons=[]
    if qualified<120:reasons.append('TARGET_SOURCE_MONTHS_BELOW_120')
    if len(fit_months)<120:reasons.append('ACTUAL_TARGET_FIT_MONTHS_BELOW_120')
    if not fit_targets or old._native(fit_targets[-1])<old._native(fit_targets[0]).replace(year=old._native(fit_targets[0]).year+10):reasons.append('ACTUAL_TARGET_FIT_SPAN_BELOW_TEN_YEARS')
    if len(parts['TRAIN']['x'])<60 or len(parts['VALIDATION']['x'])<30:reasons.append('UNIVARIATE_TRAIN_OR_VALIDATION_ORIGINS_INSUFFICIENT')
    binding=dict(schema_version=VERSION,station=station,item=summary['item_code'],source_plan_sha256=plan['plan_sha256'],source_private_receipt_sha256=data.sha(saved_path),source_cache_sha256=[r['arrays']['sha256']for r in receipts],producer_sha256=data.sha(__file__),lookback_hours=168,horizons_minutes=[h*60 for h in old.HORIZON_HOURS],origin_stride_minutes=1440,window={k:p[k]for k in ('train_start','train_end','validation_end','test_origin_end','target_tail_end')},population='TARGET_ONLY_MAX168H_SEPARATE_NOT_COMPARABLE_TO_OLD_MULTIVARIATE')
    dataset_id='legacy-fusion-'+data.digest(binding)[:24];folder=data._safe(Path(output_root)/dataset_id,output_root);folder.mkdir(parents=True,exist_ok=True)
    receipt=dict(schema_version=VERSION,dataset_kind='RECOVERED_SINGLE_NODE_LEGACY_TIDE',dataset_id=dataset_id,binding=binding,status='READY_TRAIN_VALIDATION'if not reasons else'BLOCKED',reason_codes=reasons,station=station,item=summary['item_code'],qualified_source_train_months=qualified,effective_target_fit_months=len(fit_months),actual_fit_target_first=fit_targets[0]if fit_targets else None,actual_fit_target_last=fit_targets[-1]if fit_targets else None,original_multivariate_status_preserved=summary['readiness_status'],splits={},test_values_decoded=False,test_packet_written=False,original_source_full_rehash_repeated=False,source_cache_full_sha_verified=True,no_imputation=True,physical_units_or_qc_approved=False,grid_available=False,node_count=1)
    if not reasons:
        for split,part in parts.items():
            directory=folder/split;directory.mkdir(exist_ok=True);x=np.asarray(part['x'])[:,None,:,None];y=np.asarray(part['y'])[:,None,:,None]
            ms=data._write(directory/'membership.json',dict(rows=part['membership'],membership_sha256=data.digest(part['membership'])),immutable=True)
            arrays=data._npz(directory/'packet.npz',x=x,y=y,seasonal=np.repeat(x[:,:,-1:,:],3,axis=2),origin_times=np.asarray(part['origins']),target_times=np.asarray(part['targets']),pair_ids=np.asarray(part['pairs']))
            receipt['splits'][split]=dict(rows=len(x),arrays=arrays,membership=dict(name='membership.json',sha256=ms))
        binary=gzip.compress(data.base.canonical(dict(rows=lineage,source_receipts=receipts)),mtime=0);(folder/'source-lineage.json.gz').write_bytes(binary)
        receipt['source_lineage']=dict(name='source-lineage.json.gz',sha256=data.sha(folder/'source-lineage.json.gz'))
    data._write(folder/'manifest.json',receipt,immutable=True)
    return dict(dataset_id=dataset_id,manifest_sha256=data.sha(folder/'manifest.json'),manifest_path=str(folder/'manifest.json'),manifest=receipt)


def prepare_all(*, output_root=ROOT, legacy_root=LEGACY_ROOT):
    source=data._read(Path(legacy_root)/'all-station-readiness.json');codes=[s['station_code']for s in source['stations']if s['readiness_status']=='UNIVARIATE_ONLY_SEPARATE_STUDY_REQUIRED'];rows=[]
    for code in codes:
        try:
            value=prepare_station(code,output_root=output_root,legacy_root=legacy_root);m=value['manifest'];rows.append(dict(station=code,dataset_id=value['dataset_id'],manifest_sha256=value['manifest_sha256'],status=m['status'],reason_codes=m['reason_codes'],effective_target_fit_months=m['effective_target_fit_months'],qualified_source_train_months=m['qualified_source_train_months'],splits={s:p['rows']for s,p in m['splits'].items()}))
        except Exception as error:rows.append(dict(station=code,status='BLOCKED',reason_codes=[error.code if isinstance(error,data.FusionError)else type(error).__name__]))
    receipt=dict(schema_version=VERSION,status='PREPARATION_COMPLETE',requested_codes=codes,rows=rows,ready=sum(r['status']=='READY_TRAIN_VALIDATION'for r in rows),blocked=sum(r['status']=='BLOCKED'for r in rows),test_values_decoded=False,model_fits=0,old_17_node_multivariate_population_modified=False)
    data._write(Path(output_root)/'recovery-receipt.json',receipt)
    return receipt
