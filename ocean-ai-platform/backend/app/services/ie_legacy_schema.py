"""Pinned scientific-station SQL export mappings, separate from DT schemas.

Indices are zero-based CSV positions. Raw exports are SQL MIN aggregates, not
proof of instantaneous raw sensor sampling, QC acceptance, or channel receipt.
There is no fallback to a different wind or tide sensor.
"""
from pathlib import Path
import hashlib
import json
import math
import os


DEFAULT_ROOT = Path(os.getenv('LEGACY_SPOOL_ROOT', r'D:\AI_Observation\source\historical\spool(2001_2021)'))
CATALOG = {
    'IE_0060': {
        'expected_columns':186, 'sql_sha256':'6ebab2ef6965a1a09672633d07e4c4fa13c7de4c4ad51671821d1204697aa219',
        'fields': {
            'tide':(2,'IOSLM.TD','cm',19),
            'pressure':(134,'IWPTB','hPa',151),
            'speed':(104,'IWWDM.MNSPA','m/s',121),
            'direction':(107,'IWWDM.MNDIA','deg',124),
        },
    },
    'IE_0061': {
        'expected_columns':87, 'sql_sha256':'82f22e303d5109fb44f85f05064dfdd038b03de76e15606bb5dfe78b165f748a',
        'fields': {
            'tide':(62,'GOWHM_Hlat1','cm',79),
            'pressure':(29,'GWPTB_PS1','hPa',46),
            'speed':(2,'GWWDM_WS1','m/s',19),
            'direction':(5,'GWWDM_WD1','deg',22),
        },
    },
    'IE_0062': {
        'expected_columns':273, 'sql_sha256':'226d9f3add1f755239d21dcc44aa5d8ab4a0f56fa4ea15923aa4ce88210a322a',
        'fields': {
            'tide':(119,'SOWHM_Hlat1','cm',136),
            'pressure':(41,'SWPTB_PS1','hPa',58),
            'speed':(5,'SWWDM_WS1','m/s',22),
            'direction':(2,'SWWDM_WD1','deg',19),
        },
    },
}


def schema_for(station_code, *, root=None, verify_sql=True):
    if station_code not in CATALOG:
        raise ValueError('IE_STATION_SCHEMA_NOT_REGISTERED')
    spec=CATALOG[station_code];sql=Path(root or DEFAULT_ROOT)/'00_sql'/(station_code+'.sql')
    if verify_sql:
        if not sql.is_file() or hashlib.sha256(sql.read_bytes()).hexdigest()!=spec['sql_sha256']:
            raise ValueError('IE_SOURCE_SQL_DIGEST_MISMATCH')
    result=dict(schema_version='ie-legacy-scientific-station-1',station_code=station_code,
        expected_columns=spec['expected_columns'],station_column=0,clock_column=1,
        receive_column=spec['expected_columns']-1,source_sql_name=sql.name,source_sql_sha256=spec['sql_sha256'],
        source_type='OBSERVATION_EXPORT_SQL_MIN',clock_basis='NATIVE_SOURCE_CLOCK_UNVERIFIED_TIMEZONE',
        source_identity_transform='RTRIM_SQLPLUS_EXPORT_PADDING_NO_CASE_OR_CODE_ALIAS_CHANGE',
        receive_semantics='MIN_ACROSS_ITEMS_NOT_SELECTED_CHANNEL_RECEIPT_PROOF',
        unit_basis='LITERAL_SQL_LABEL_NO_DATUM_OR_PHYSICAL_SENSOR_CONTINUITY_APPROVAL',
        qc_interpreted=False,operational_writes=0,
        fields={name:dict(value_column=value[0],qc_column=value[0]+1,mqc_column=value[0]+2,
            native_item_code=value[1],unit_sql_label=value[2],sql_line=value[3],
            aggregation='CIRCULAR_DEGREES_OF_AVAILABLE_FINITE_UNIQUE_CLOCKS' if name=='direction' else 'ARITHMETIC_MEAN_OF_AVAILABLE_FINITE_UNIQUE_CLOCKS')
            for name,value in spec['fields'].items()})
    result['schema_mapping_sha256']=hashlib.sha256(json.dumps(result,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode('utf-8')).hexdigest()
    return result


def csv_columns(station_code):
    if station_code not in CATALOG:raise ValueError('IE_STATION_SCHEMA_NOT_REGISTERED')
    return {f'c{i:03d}':'VARCHAR' for i in range(CATALOG[station_code]['expected_columns'])}


def hourly_sample_policy(native_cadence_seconds, *, fraction=.5):
    """Declared engineering rule; the caller must freeze TRAIN-derived cadence."""
    if (isinstance(native_cadence_seconds,bool) or not isinstance(native_cadence_seconds,(int,float))
            or not math.isfinite(native_cadence_seconds) or not 0<native_cadence_seconds<=3600):
        raise ValueError('TRAIN_NATIVE_CADENCE_NOT_RESOLVED')
    if isinstance(fraction,bool) or not isinstance(fraction,(int,float)) or not 0<fraction<=1:
        raise ValueError('HOURLY_SAMPLE_FRACTION_INVALID')
    expected=3600/native_cadence_seconds
    return dict(expected_native_samples_per_hour=expected,minimum_unique_finite_clocks=int(math.ceil(expected*fraction)),
        fraction_of_expected_native_samples=fraction,cadence_seconds=native_cadence_seconds,
        cadence_basis='CALLER_FROZEN_TRAIN_CLOCK_EVIDENCE_REQUIRED',official_qc_threshold=False,
        target='AVAILABLE_OBSERVATION_HOURLY_ARITHMETIC_MEAN_NOT_INSTANTANEOUS_TIDE',
        bin_interval='[H,H+1H)',label='BIN_END_NATIVE_CLOCK',imputation=False)


def archive_metadata(*, root=None):
    directory=Path(root or DEFAULT_ROOT)/'01_raw'/'해양과학기지'
    output=[]
    for code in CATALOG:
        files=[dict(path=str(p),name=p.name,year=int(p.name[:4]),bytes=p.stat().st_size)
               for p in sorted(directory.glob('*-'+code+'-전체.txt'))]
        nonempty=[f['year'] for f in files if f['bytes']>0]
        output.append(dict(station_code=code,annual_files=len(files),empty_years=[f['year'] for f in files if not f['bytes']],
            nonempty_years=nonempty,files=files,raw_archive_year_count=len(nonempty),
            archive_calendar_span_years=(max(nonempty)-min(nonempty)+1) if nonempty else 0,
            ten_year_actual_training_verified=False,
            status='ARCHIVE_PERIOD_LT_TEN_YEARS' if not nonempty or max(nonempty)-min(nonempty)+1<10 else 'FIELD_FINITE_COVERAGE_AUDIT_REQUIRED'))
    return output
