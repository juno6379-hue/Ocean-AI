"""Synthetic, independent contract tests for the held-out study evaluator."""
from copy import deepcopy
from datetime import datetime,timedelta
import hashlib

import numpy as np
import pytest

from app.services.forecast_study_evaluation import (
    StudyEvaluationError, build_evaluation_protocol, freeze_validation_selection,
    evaluate_test, regression_metrics, _digest,
)


def protocol(**changes):
    defaults = dict(horizons_minutes=[1, 60], min_validation_origins=2, min_test_origins=2,
                    min_station_count=1, min_season_count=1, require_complete_station_month_grid=False,
                    lookback_steps=2, history_minutes=10, input_spacing_seconds=600, bootstrap_replicates=100)
    return build_evaluation_protocol(**{**defaults, **changes})


def packet(p, station="DT_0001", month="2025-01", split="VALIDATION", n=6, seed=None):
    seed = p["seeds"][0] if seed is None else seed
    start = datetime.fromisoformat(month + "-01")
    finish = start.replace(year=start.year+1,month=1) if start.month==12 else start.replace(month=start.month+1)
    train_end = start+timedelta(days=15);validation_end = start+timedelta(days=23)
    first = train_end if split=="VALIDATION" else validation_end
    clocks = [first+timedelta(minutes=p["origin_stride_minutes"]*i) for i in range(n)]
    width = len(p["horizons_minutes"])*p["dimensions"]
    actual = np.arange(n*width,dtype=float).reshape(n,width)/100+5
    errors = ({"Persistence":4.,"SeasonalNaive":3.,"Ridge-a0.1":.5,"Ridge-a1":1.,"Ridge-a10":2.,"LSTM":.4,"iTransformer":.8}
              if split=="VALIDATION" else {"Persistence":4.,"SeasonalNaive":3.,"Ridge-a0.1":3.,"Ridge-a1":0.,"Ridge-a10":1.,"LSTM":2.,"iTransformer":.8})
    predictions = {spec["model_id"]:(actual+errors[spec["model_id"]]).tolist() for spec in p["model_specs"]}
    training = {}
    for spec in p["model_specs"]:
        neural = spec["role"]=="NEURAL"
        training[spec["model_id"]] = {"seed":seed,"checkpoint_sha256":hashlib.sha256((station+month+str(seed)+spec["model_id"]).encode()).hexdigest(),
            "preprocessing_fit":"TRAIN_ONLY","actual_epochs":20 if neural else 0,"best_epoch":12 if neural else 0,
            "checkpoint_selection":"VALIDATION_ONLY" if neural else "TRAIN_FIT_NO_EPOCH_SELECTION"}
    return dict(cohort_id=station+"-"+month,kind=p["kind"],station=station,season="WINTER" if month[-2:]=="01" else "AUTUMN" if month[-2:]=="10" else "SPRING" if month[-2:]=="04" else "SUMMER",
        seed=seed,split=split,horizons_minutes=p["horizons_minutes"],dimensions=p["dimensions"],
        source=dict(source_group=p["source_group"],station_code=station,item_code=p["item_code"],month=month,depth_step=None,depth_from=None,depth_to=None),
        origin_times=[t.isoformat(sep=" ") for t in clocks],pair_ids=[station+month+split+str(i) for i in range(n)],
        target_times=[[(t+timedelta(minutes=h)).isoformat(sep=" ") for h in p["horizons_minutes"]] for t in clocks],
        feature_latest_times=[t.isoformat(sep=" ") for t in clocks],actual=actual.tolist(),predictions=predictions,
        persistence=(actual+4).tolist(),seasonal_naive=(actual+3).tolist(),training=training,
        split_boundaries={"start":start.isoformat(sep=" "),"train_end":train_end.isoformat(sep=" "),"validation_end":validation_end.isoformat(sep=" "),"end":finish.isoformat(sep=" ")})


def test_metric_formula_signed_bias_two_skill_references_and_degenerate_cases():
    actual=np.array([[1.],[2.],[3.]])
    m=regression_metrics(actual,actual+1,actual+2,actual+4)
    assert m["mae"]==m["rmse"]==m["bias"]==1
    assert m["r2"]==pytest.approx(-.5)
    assert m["skill_vs_persistence"]==pytest.approx(.5)
    assert m["skill_vs_seasonal_naive"]==pytest.approx(.75)
    m=regression_metrics(np.ones((3,1)),np.ones((3,1)),np.ones((3,1)),np.ones((3,1)))
    assert m["r2"] is None and m["skill_vs_persistence"] is None and m["skill_vs_seasonal_naive"] is None
    assert m["physical_unit"] is None
    with pytest.raises(StudyEvaluationError,match="INVALID_ACTUAL"):
        regression_metrics(actual*np.nan,actual,actual,actual)


def test_validation_only_ridge_alpha_and_local_family_are_not_reselected_on_test():
    p=protocol();val=packet(p);test=packet(p,split="TEST")
    selector=freeze_validation_selection([val],p)
    assert all(v["selected_model_id"]=="LSTM" for v in selector["selectors"])
    report=evaluate_test([test],selector,p)
    assert report["test_winner_reselected"] is False
    for row in report["cohort_metrics"]:
        ridge=next(f for f in row["families"] if f["family"]=="Ridge")
        assert ridge["chosen_model_id"]=="Ridge-a0.1"
        assert ridge["metrics"]["mae"]==pytest.approx(3)
        assert row["selected_local_policy"]["model_id"]=="LSTM"
        assert row["selected_local_policy"]["metrics"]["mae"]==pytest.approx(2)
        assert next(c for c in row["configurations"] if c["model_id"]=="Ridge-a1")["metrics"]["mae"]==0
    assert report["seed_variability"]["status"]=="NOT_ESTIMABLE"
    assert all(v["confidence_interval"]["status"]=="NOT_ESTIMABLE" for v in report["paired_uncertainty"])


def test_october_validation_can_never_select_january_test_model():
    p=protocol();jan=packet(p);october=packet(p,month="2025-10")
    october["predictions"]["iTransformer"]=deepcopy(october["actual"])
    selector=freeze_validation_selection([jan,october],p)
    for row in selector["selectors"]:
        assert row["selected_model_id"]==("LSTM" if row["cohort_id"].endswith("2025-01") else "iTransformer")
    assert "NO_LATER_SEASON_INFORMATION" in selector["selection_scope"]
    report=evaluate_test([packet(p,split="TEST"),packet(p,month="2025-10",split="TEST")],selector,p)
    assert report["coverage"]["cohorts"]==2


def test_macro_equal_cells_differs_from_pooled_micro_when_one_station_has_more_origins():
    p=protocol();va=packet(p,n=100);vb=packet(p,station="DT_0002",n=2)
    ta=packet(p,split="TEST",n=100);tb=packet(p,station="DT_0002",split="TEST",n=2)
    ta["predictions"]["LSTM"]=deepcopy(ta["actual"])
    tb["predictions"]["LSTM"]=(np.array(tb["actual"])+10).tolist()
    r=evaluate_test([ta,tb],freeze_validation_selection([va,vb],p),p)
    row=next(v for v in r["macro_per_horizon"] if v["horizon_minutes"]==1 and v["family"]=="LSTM")
    assert row["macro"]["mae"]==pytest.approx(5)
    assert row["micro"]["mae"]==pytest.approx(20/102)
    assert row["station_season_cell_count"]==2
    assert row["independent_observation_count"] is None


@pytest.mark.parametrize("change,error",[
    (lambda p:p["source"].update(station_code="DT_9999"),"EXACT_NATIVE_SOURCE"),
    (lambda p:p["source"].update(item_code="TIDE_LEVEL_MIROS"),"EXACT_NATIVE_SOURCE"),
    (lambda p:p.update(season="AUTUMN"),"SEASON_AND_SOURCE"),
    (lambda p:p.update(seed=99),"SEED_NOT_PREDECLARED"),
    (lambda p:p["origin_times"].__setitem__(1,p["origin_times"][0]),"STRICTLY_CHRONOLOGICAL"),
    (lambda p:p["pair_ids"].__setitem__(1,p["pair_ids"][0]),"PAIR_IDENTITIES"),
    (lambda p:p["predictions"].pop("LSTM"),"MODEL_CONFIGURATION_SET"),
    (lambda p:p["training"]["LSTM"].update(actual_epochs=14),"INSUFFICIENT_TRAINING"),
    (lambda p:p["training"]["LSTM"].update(checkpoint_selection="TEST_ONLY"),"VALIDATION_ONLY"),
    (lambda p:p["training"]["Ridge-a1"].update(checkpoint_selection="VALIDATION_ONLY"),"NON_NEURAL"),
])
def test_source_origin_model_seed_and_checkpoint_contracts_fail_explicitly(change,error):
    p=protocol();v=packet(p);change(v)
    with pytest.raises(StudyEvaluationError,match=error):freeze_validation_selection([v],p)


def test_target_feature_and_model_origin_alignment_must_match_exact_declared_axes():
    p=protocol();v=packet(p)
    v["target_times"][0][0]=v["origin_times"][0]
    with pytest.raises(StudyEvaluationError,match="EXACT_DECLARED_HORIZON"):freeze_validation_selection([v],p)
    v=packet(p);v["feature_latest_times"][0]=(datetime.fromisoformat(v["origin_times"][0])+timedelta(minutes=1)).isoformat()
    with pytest.raises(StudyEvaluationError,match="FUTURE_OBSERVATION"):freeze_validation_selection([v],p)
    v=packet(p);v["prediction_pair_ids"]={"LSTM":v["pair_ids"][::-1]}
    with pytest.raises(StudyEvaluationError,match="DIFFERENT_ORIGIN_ORDER"):freeze_validation_selection([v],p)


def test_selector_sha_source_checkpoint_and_strict_local_val_before_test_are_enforced():
    p=protocol();selector=freeze_validation_selection([packet(p)],p);test=packet(p,split="TEST")
    changed=deepcopy(selector);changed["selectors"][0]["selected_model_id"]="Ridge-a1"
    with pytest.raises(StudyEvaluationError,match="DIGEST_MISMATCH"):evaluate_test([test],changed,p)
    changed_test=deepcopy(test);changed_test["training"]["LSTM"]["checkpoint_sha256"]="f"*64
    with pytest.raises(StudyEvaluationError,match="CHECKPOINT_DIFFERS"):evaluate_test([changed_test],selector,p)
    changed=deepcopy(selector);changed["contexts"][0]["max_validation_target"]=test["origin_times"][0]
    changed["selector_sha256"]=_digest({k:v for k,v in changed.items() if k!="selector_sha256"})
    with pytest.raises(StudyEvaluationError,match="STRICTLY_BEFORE"):evaluate_test([test],changed,p)


def test_original_july_test_cannot_be_reused_or_protocol_silently_changed():
    with pytest.raises(StudyEvaluationError,match="JULY_2026_TEST_FORBIDDEN"):
        protocol(allowed_months=["2026-07"])
    p=protocol();selector=freeze_validation_selection([packet(p)],p)
    with pytest.raises(StudyEvaluationError,match="PROTOCOL_MISMATCH"):
        evaluate_test([packet(p,split="TEST")],selector,{**p,"selection_metric":"rmse"})
    with pytest.raises(StudyEvaluationError,match="HISTORY_SPAN"):
        protocol(history_minutes=1440)


def test_fixed_coverage_missing_seed_or_station_month_cannot_drop_difficult_cells():
    p=protocol(min_station_count=2)
    with pytest.raises(StudyEvaluationError,match="STATION_SEASON_COVERAGE"):freeze_validation_selection([packet(p)],p)
    p=protocol(require_complete_station_month_grid=True)
    with pytest.raises(StudyEvaluationError,match="STATION_MONTH_GRID"):freeze_validation_selection([packet(p)],p)
    p=protocol(seeds=[1,2])
    with pytest.raises(StudyEvaluationError,match="MISSING_PREDECLARED_COHORT_SEED"):freeze_validation_selection([packet(p,seed=1)],p)


def test_seed_variability_is_descriptive_and_does_not_increase_independent_observation_count():
    p=protocol(seeds=[1,2]);val=[packet(p,seed=s) for s in p["seeds"]];test=[packet(p,seed=s,split="TEST") for s in p["seeds"]]
    test[1]["predictions"]["LSTM"]=(np.array(test[1]["actual"])+4).tolist()
    report=evaluate_test(test,freeze_validation_selection(val,p),p)
    assert report["seed_variability"]["status"]=="DESCRIPTIVE_SEED_VARIATION"
    row=next(r for r in report["seed_variability"]["rows"] if r["family"]=="LSTM" and r["horizon_minutes"]==1)
    assert row["mae_seed_std"]==pytest.approx(np.sqrt(2))
    assert report["seed_variability"]["independent_observation_count_increased"] is False


def test_paired_block_confidence_is_reproducible_and_conditional_when_enough_blocks_exist():
    p=protocol(horizons_minutes=[1],bootstrap_block_minutes=30,min_bootstrap_blocks=4)
    val=packet(p,n=60);test=packet(p,split="TEST",n=60)
    frozen=freeze_validation_selection([val],p)
    one=evaluate_test([test],frozen,p);two=evaluate_test([test],frozen,p)
    assert one["paired_uncertainty"]==two["paired_uncertainty"]
    assert all(v["confidence_interval"]["status"]=="CONDITIONAL_BLOCK_BOOTSTRAP" for v in one["paired_uncertainty"])
    assert all(v["confidence_interval"]["population_generalization_established"] is False for v in one["paired_uncertainty"])


def test_frozen_matrices_and_input_protocol_are_never_mutated():
    p=protocol();v=packet(p);t=packet(p,split="TEST");original=deepcopy((p,v,t))
    evaluate_test([t],freeze_validation_selection([v],p),p)
    assert (p,v,t)==original


def test_predeclared_300_epoch_study_budget_is_validated_without_claiming_convergence():
    p=protocol(max_neural_epochs=300);v=packet(p);t=packet(p,split="TEST")
    for pkt in [v,t]:
        for name in ["LSTM","iTransformer"]:
            pkt["training"][name].update(actual_epochs=300,best_epoch=299,budget_exhausted=True)
    report=evaluate_test([t],freeze_validation_selection([v],p),p)
    assert report["cohort_metrics"][0]["training"]["LSTM"]["budget_exhausted"] is True
    assert "EPOCH_COUNT_ALONE_DOES_NOT_ESTABLISH_CONVERGENCE_OR_OPERATIONAL_READINESS" in report["limitations"]
    with pytest.raises(StudyEvaluationError,match="MAX_NEURAL_EPOCHS"):
        protocol(max_neural_epochs=301)
    p=protocol(max_neural_epochs=100)
    with pytest.raises(StudyEvaluationError,match="INSUFFICIENT_TRAINING"):
        freeze_validation_selection([v],p)
