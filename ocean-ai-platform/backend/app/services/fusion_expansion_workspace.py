"""Read-only, local-development projections of the entire expansion queue."""
from __future__ import annotations

import importlib
import hashlib
import json
import math
from pathlib import Path
import re

from app.services.prediction_lab import LabError, markers


_EXPANSION = re.compile(r'fexp-[0-9a-f]{24}')
_CAMPAIGN = re.compile(r'fusion-[0-9a-f]{24}')
_PRIVATE_KEYS = frozenset({'lab_token', 'token_sha256', 'access_token', 'authorization', 'cookie', 'api_key'})


def _public(value):
    if isinstance(value, dict):
        if any(str(key).lower() in _PRIVATE_KEYS for key in value):
            raise LabError('EXPANSION_PRIVATE_FIELD_REJECTED', 409)
        for key, member in value.items():
            _public(key)
            _public(member)
    elif isinstance(value, (list, tuple)):
        for member in value:
            _public(member)
    elif isinstance(value, str):
        if re.match(r'^[A-Za-z]:[\\/]', value) or value.startswith(('\\\\', 'file://')):
            raise LabError('EXPANSION_PRIVATE_PATH_REJECTED', 409)
    elif isinstance(value, float) and not math.isfinite(value):
        raise LabError('EXPANSION_NONFINITE_METADATA_REJECTED', 409)
    return value


def _invoke(module, name, *args, **kwargs):
    try:
        implementation = importlib.import_module('app.services.' + module)
        function = getattr(implementation, name)
    except (ImportError, AttributeError):
        raise LabError('FUSION_EXPANSION_IMPLEMENTATION_NOT_READY', 503) from None
    try:
        value = function(*args, **kwargs)
    except FileNotFoundError:
        raise LabError('FUSION_EXPANSION_DATA_NOT_PREPARED', 503) from None
    except Exception as error:
        if isinstance(error, LabError):
            raise
        code = getattr(error, 'code', None)
        status = getattr(error, 'status_code', getattr(error, 'status', None))
        if isinstance(code, str) and type(status) is int and 400 <= status <= 599:
            raise LabError(code, status) from None
        raise
    if not isinstance(value, dict):
        raise LabError('FUSION_EXPANSION_PROJECTION_INVALID', 409)
    return _public(dict(value, markers=markers()))


def context(*, root=None):
    return _invoke('fusion_expansion_catalog', 'public_catalog', root=root)


def list_expansions(*, root=None):
    return _invoke('fusion_expansion_benchmark', 'list_expansions', root=root)


def get_expansion(expansion_id, *, case_ids=None, root=None):
    if not isinstance(expansion_id, str) or not _EXPANSION.fullmatch(expansion_id):
        raise LabError('FUSION_EXPANSION_NOT_FOUND', 404)
    if case_ids is not None and (not isinstance(case_ids,list) or not 1<=len(case_ids)<=50
            or len(set(case_ids))!=len(case_ids) or any(not isinstance(c,str) or not re.fullmatch(r'fcase-[0-9a-f]{24}',c) for c in case_ids)):
        raise LabError('FUSION_EXPANSION_CASE_SELECTION_INVALID',422)
    return _invoke('fusion_expansion_benchmark', 'get_expansion', expansion_id, root=root, case_ids=case_ids)


def get_campaign(campaign_id, *, root=None):
    if not isinstance(campaign_id, str) or not _CAMPAIGN.fullmatch(campaign_id):
        raise LabError('FUSION_EXPANSION_CAMPAIGN_NOT_FOUND', 404)
    return _invoke('fusion_expansion_benchmark', 'get_campaign', campaign_id, root=root)


def get_reliability(campaign_id, *, root=None):
    if not isinstance(campaign_id, str) or not _CAMPAIGN.fullmatch(campaign_id):
        raise LabError('FUSION_EXPANSION_CAMPAIGN_NOT_FOUND', 404)
    public = get_campaign(campaign_id, root=root)
    if public.get('test_evaluated') is not True or public.get('selection_frozen') is not True:
        raise LabError('FUSION_TEST_NOT_READY', 409)
    if any(not isinstance(public.get(key), str) or not re.fullmatch(r'[0-9a-f]{64}', public[key])
           for key in ('report_sha256', 'comparison_sha256', 'reliability_sha256')):
        raise LabError('FUSION_RELIABILITY_HASH_BINDING_INVALID', 409)
    base = root if root is not None else importlib.import_module('app.services.fusion_expansion_benchmark').ROOT
    directory = Path(base) / campaign_id

    def file(name):
        if not isinstance(name, str) or Path(name).name != name or '/' in name or '\\' in name:
            raise LabError('FUSION_RELIABILITY_ARTIFACT_PATH_REJECTED', 409)
        path = directory / name
        for parent in (directory.parent, directory, path):
            if parent.is_symlink() or getattr(parent, 'is_junction', lambda: False)():
                raise LabError('FUSION_RELIABILITY_REPARSE_REJECTED', 409)
        if not path.is_file():
            raise LabError('FUSION_RELIABILITY_NOT_READY', 409)
        return path

    def checksum(path):
        with path.open('rb') as stream:
            return hashlib.file_digest(stream, 'sha256').hexdigest()

    def read(name, expected=None, code='FUSION_RELIABILITY_CHANGED'):
        path = file(name)
        if path.stat().st_size > 64 * 1024 * 1024:
            raise LabError('FUSION_RELIABILITY_PUBLIC_RESOURCE_BOUND', 409)
        binary = path.read_bytes()
        if expected is not None and hashlib.sha256(binary).hexdigest() != expected:
            raise LabError(code, 409)
        try:
            value = json.loads(binary)
        except (ValueError, UnicodeError):
            raise LabError('FUSION_RELIABILITY_JSON_INVALID', 409) from None
        if not isinstance(value, dict):
            raise LabError('FUSION_RELIABILITY_JSON_INVALID', 409)
        return value

    report = read('report.json', public.get('report_sha256'), 'FUSION_RELIABILITY_REPORT_CHANGED')
    if any(not isinstance(report.get(key), str) or not re.fullmatch(r'[0-9a-f]{64}', report[key])
           for key in ('selector_sha256', 'comparison_sha256', 'reliability_sha256')):
        raise LabError('FUSION_RELIABILITY_HASH_BINDING_INVALID', 409)
    dataset = public['dataset']
    bound = dict(campaign_id=campaign_id, stage=public['stage'], dataset_id=dataset['dataset_id'],
                 dataset_manifest_sha256=dataset['manifest_sha256'])
    if any(report.get(key) != value for key, value in bound.items()):
        raise LabError('FUSION_RELIABILITY_REPORT_DATASET_CHANGED', 409)
    selector = read('selector.json', report.get('selector_sha256'), 'FUSION_RELIABILITY_SELECTOR_CHANGED')
    if (selector.get('case_id') != public['case_id'] or selector.get('stage') != public['stage']
            or selector.get('dataset_id') != dataset['dataset_id']
            or selector.get('dataset_manifest_sha256') != dataset['manifest_sha256']
            or selector.get('selection_basis') != 'VALIDATION_ONLY'
            or selector.get('all_candidates_closed') is not True or selector.get('test_used') is not False):
        raise LabError('FUSION_RELIABILITY_SELECTOR_BINDING_CHANGED', 409)
    comparison = report.get('comparison')
    if not isinstance(comparison, dict):
        raise LabError('FUSION_RELIABILITY_COMPARISON_CHANGED', 409)
    try:
        canonical = json.dumps(comparison, sort_keys=True, ensure_ascii=False, separators=(',', ':'),
                               allow_nan=False).encode('utf8')
    except ValueError:
        raise LabError('FUSION_RELIABILITY_COMPARISON_CHANGED', 409) from None
    comparison_sha = hashlib.sha256(canonical).hexdigest()
    if (comparison_sha != report.get('comparison_sha256')
            or comparison_sha != public.get('comparison_sha256')
            or checksum(file(comparison.get('name'))) != comparison.get('sha256')):
        raise LabError('FUSION_RELIABILITY_COMPARISON_CHANGED', 409)
    reliability_sha = report.get('reliability_sha256')
    if not isinstance(reliability_sha, str) or reliability_sha != public.get('reliability_sha256'):
        raise LabError('FUSION_RELIABILITY_CHANGED', 409)
    payload = read('reliability.json', reliability_sha)
    if (payload.get('schema_version') != 'fusion-reliability-1'
            or any(payload.get(key) != report.get(key) for key in
                   ('dataset_id', 'dataset_manifest_sha256', 'selector_sha256', 'comparison_sha256'))
            or not isinstance(payload.get('report'), dict)):
        raise LabError('FUSION_RELIABILITY_PAYLOAD_BINDING_CHANGED', 409)
    return _public(dict(payload, campaign_id=campaign_id, report_sha256=public['report_sha256'],
                        scope_version='ALL_CHANNELS_V2', expansion_id=public['expansion_id'],
                        case_id=public['case_id'], stage=public['stage'], reliability_sha256=reliability_sha,
                        markers=markers()))


def compare(campaign_id, *, root=None, **request):
    if not isinstance(campaign_id, str) or not _CAMPAIGN.fullmatch(campaign_id):
        raise LabError('FUSION_EXPANSION_CAMPAIGN_NOT_FOUND', 404)
    return _invoke('fusion_expansion_benchmark', 'compare', campaign_id, root=root, **request)
