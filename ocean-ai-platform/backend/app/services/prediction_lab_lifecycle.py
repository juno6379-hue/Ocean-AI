"""Bounded development-session resources and explicit capability-holder release.

Closing preserves the session record and every model file.  It is permitted
only for a still-authenticated, unchanged, empty comparison capability.
All mutations share the prediction lab's existing server-process lock.
"""
from __future__ import annotations

from datetime import datetime, timezone
import os
import re


DEFAULT_MAX_ACTIVE_SESSIONS = 64
MAX_ACTIVE_SESSIONS_BOUND = 128


def active_session_limit():
    from app.core.config import settings
    from app.services import prediction_lab as lab

    value = os.getenv('PREDICTION_LAB_MAX_ACTIVE_SESSIONS')
    if value is None:
        value = getattr(settings, 'PREDICTION_LAB_MAX_ACTIVE_SESSIONS', DEFAULT_MAX_ACTIVE_SESSIONS)
    elif re.fullmatch(r'[1-9][0-9]{0,2}', value):
        value = int(value)
    if type(value) is not int or not 1 <= value <= MAX_ACTIVE_SESSIONS_BOUND:
        raise lab.LabError('LAB_SESSION_LIMIT_CONFIG_INVALID', 503)
    return value


def close_empty_session(lab_id, token, expected_session_revision):
    from app.services import prediction_lab as lab

    if type(expected_session_revision) is not int or expected_session_revision < 1:
        raise lab.LabError('SESSION_REVISION_REQUIRED', 422)
    with lab._LOCK:
        record = lab._session(lab_id, token)
        if record.get('lab_id') != lab_id or record.get('schema_version') != lab.VERSION:
            raise lab.LabError('LAB_SESSION_SCOPE_MISMATCH')
        if record.get('revision') != expected_session_revision:
            raise lab.LabError('LAB_SELECTION_STALE')
        if (record.get('revision') != 1
                or not isinstance(record.get('runs'), list) or record['runs']
                or not isinstance(record.get('requests'), dict) or record['requests']):
            raise lab.LabError('LAB_SESSION_NOT_EMPTY')
        directory = lab._path(lab_id)
        if {entry.name for entry in directory.iterdir()} != {'session.json'}:
            raise lab.LabError('LAB_SESSION_HAS_ARTIFACTS')
        closed_at = datetime.now(timezone.utc).isoformat()
        updated = dict(record, revision=record['revision'] + 1, expires_at=closed_at,
                       closed_at=closed_at,
                       close_reason='CAPABILITY_HOLDER_RELEASED_EMPTY_COMPARISON_SESSION',
                       previous_expires_at=record['expires_at'])
        lab._save(lab._path(lab_id, 'session.json'), updated)
        return dict(schema_version='prediction-lab-session-close-1', lab_id=lab_id,
                    status='CLOSED', session_revision=updated['revision'], closed_at=closed_at,
                    session_preserved=True, artifacts_deleted=0, markers=lab.markers())
