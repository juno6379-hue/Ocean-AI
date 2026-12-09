"""Resumable single-candidate training worker with no TEST input surface.

The outer study service owns the full resource matrix and validation-only
selection. This worker persists real progress and verified artifacts for one job;
an incomplete job is not represented as a completed model.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import argparse
import hashlib
import json
import os
import re

import numpy as np

from app.ml.long_term_forecasters import fit_candidate, predict_candidate, _digest


def _now():
    return datetime.now(timezone.utc).isoformat()


def _write(path, value):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
        separators=(",", ":")), encoding="utf-8")
    os.replace(temporary, path)


def _packet(packet, prefix):
    if not isinstance(packet, dict) or set(packet) & {"test", "x_test", "y_test", "test_metrics"}:
        raise ValueError("Training worker accepts separated TRAIN or VALIDATION packets only")
    return {prefix + "_" + key: packet[key] for key in ("origin_times", "target_times", "station_ids") if key in packet}


def run_candidate_job(job, train_packet, validation_packet, outdir, callback=None):
    """Resume a completed verified job, or fit a fresh immutable job directory.

    TRAIN/VALIDATION packets contain x,y,origin_times,target_times,station_ids;
    TRAIN optionally contains harmonic_times/values/station_ids. No TEST packet
    is accepted or opened by this function.
    """
    if not isinstance(job, dict) or job.get("schema_version") != "long-term-model-job-1":
        raise ValueError("An explicitly frozen long-term model job is required")
    job_id = job.get("job_id", "")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", job_id):
        raise ValueError("Invalid training job identity")
    job_sha = _digest(job)
    folder = Path(outdir) / job_id;folder.mkdir(parents=True, exist_ok=True)
    plan = folder / "job.json"; status_path = folder / "status.json"
    if plan.exists():
        if json.loads(plan.read_bytes()) != job:
            raise ValueError("Existing job settings differ from frozen training plan")
    else:
        _write(plan, job)
    if status_path.exists():
        previous = json.loads(status_path.read_bytes())
        if previous.get("job_sha256") != job_sha:
            raise ValueError("Existing training job manifest hash differs")
        if previous.get("status") == "SUCCEEDED":
            descriptor = previous["artifact"]
            if hashlib.sha256(Path(descriptor["path"]).read_bytes()).hexdigest() != descriptor["sha256"]:
                raise ValueError("Completed candidate manifest was altered")
            comparison = folder / "validation-predictions.npz"
            if hashlib.sha256(comparison.read_bytes()).hexdigest() != previous["validation_predictions_sha256"]:
                raise ValueError("Completed validation predictions were altered")
            # Fresh deserialization must reproduce stored validation predictions.
            predicted = predict_candidate(descriptor, validation_packet["x"], validation_packet["origin_times"],
                validation_packet["target_times"], station_ids=validation_packet.get("station_ids"),
                seasonal_baseline=validation_packet.get("seasonal_baseline"))
            with np.load(comparison, allow_pickle=False) as stored:
                if not np.allclose(predicted, stored["prediction"], atol=1e-9, rtol=1e-9):
                    raise ValueError("Resumed candidate predictions do not reproduce checkpoint")
            return {**previous, "resumed_verified": True}
        # Partial optimizer state is not silently resumed from arbitrary epochs.
        raise ValueError("Incomplete job requires an explicit new attempt identity; no fake epoch resume")
    status = dict(schema_version="long-term-model-job-status-1",job_id=job_id,job_sha256=job_sha,
        status="RUNNING",started_at=_now(),candidate_id=job["spec"]["candidate_id"],
        family=job["spec"]["family"],test_opened=False,development_only=True,operational_writes=0)
    _write(status_path, status)
    config = dict(job["config"])
    config.update(_packet(train_packet, "train"))
    config.update(_packet(validation_packet, "validation"))
    for suffix in ("times", "values", "station_ids"):
        key = "harmonic_" + suffix
        if key in train_packet:
            config["harmonic_train_" + suffix] = train_packet[key]
    if "seasonal_baseline" in validation_packet:
        config["validation_seasonal_baseline"] = validation_packet["seasonal_baseline"]

    def progress(event):
        status["training"] = event;status["updated_at"] = _now();_write(status_path, status)
        if callback:
            callback(event)

    try:
        result = fit_candidate(job["spec"],train_packet["x"],train_packet["y"],
            validation_packet["x"],validation_packet["y"],config,folder,progress)
        predictions = result.pop("validation_predictions")
        replay = predict_candidate(result['artifact'], validation_packet['x'], validation_packet['origin_times'],
            validation_packet['target_times'], station_ids=validation_packet.get('station_ids'),
            seasonal_baseline=validation_packet.get('seasonal_baseline'))
        if not np.allclose(replay,predictions,atol=1e-9,rtol=1e-9):
            raise ValueError('Fresh artifact reload changed actual validation predictions')
        file = folder / "validation-predictions.npz"
        np.savez_compressed(file, prediction=predictions)
        status.update(result,status="SUCCEEDED",completed_at=_now(),
            validation_predictions_sha256=hashlib.sha256(file.read_bytes()).hexdigest(),
            fresh_checkpoint_reload_verified=True,
            checkpoint_resume_policy="FRESH_LOAD_REPLAY_COMPLETE_JOBS_ONLY")
        _write(status_path,status)
        return status
    except Exception as error:
        status.update(status="FAILED",completed_at=_now(),error_type=type(error).__name__,
            error_reason=str(error)[:600])
        _write(status_path,status)
        raise


def _load_packet(descriptor):
    path = Path(descriptor["path"])
    with path.open("rb") as stream:
        actual_sha = hashlib.file_digest(stream,"sha256").hexdigest()
    if actual_sha != descriptor["sha256"]:
        raise ValueError("Training packet digest mismatch")
    with np.load(path,allow_pickle=False) as data:
        return {key:data[key] for key in data.files}


def main():
    parser=argparse.ArgumentParser(description="Run one explicitly frozen long-term development candidate")
    parser.add_argument("--job",type=Path,required=True);parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args();job=json.loads(args.job.read_bytes())
    inputs=job.get("inputs",{})
    if set(inputs)!={"train","validation"}:
        raise ValueError("CLI job inputs must contain TRAIN and VALIDATION only")
    result=run_candidate_job(job,_load_packet(inputs["train"]),_load_packet(inputs["validation"]),args.output)
    print(json.dumps({key:result[key] for key in ("job_id","status","candidate_id","family","test_opened")},ensure_ascii=False))


if __name__=="__main__":
    main()
