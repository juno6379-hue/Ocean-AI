# MLOps 버전·비교·등록·배포

**2026-12-10 전수 확대:** 기본 `/forecasting`과 `/forecasting?workspace=fusion-expansion`에서 218항목·2,127채널·4,674개 비교 과제를 조회한다. 기존 관측 범위 bookmark와 `/forecasting?workspace=lab`, `all-observations`, `fusion`, `long-term`, `seasonal`은 유지한다. 새 전수 흐름은 단일·동기 cohort와 전체 ragged 통합을 구별하며, TRAIN-only 전처리·Validation 고정 선정·동일 origin/target 및 사전 고정 TEST를 사용한다. 실제 준비·후보 처리·독립 fit 호출·저장 artifact·Validation 완료·TEST 완료는 서로 다른 수치다. 전체 CLASSICAL을 넓게 순회한 다음 사전 선언 DEEP 단계로 진행한다. 전수 원천 준비 중에는 공유 캐시 동시 쓰기를 막기 위해 TEST를 닫고 실제 Validation 그래프를 제공한다. 원천에 없는 의미·기간·센서·좌표·승인을 만들어 입력조건을 통과시키지 않는다. [50번 실행·잔여 과제](50_ALL_OBSERVATION_FUSION_EXPANSION.md) · [진행](50_FUSION_EXPANSION_PROGRESS.json) · [독립 replay](50_FUSION_EXPANSION_REPLAY.json).

현행화: 2026-12-09 · 운영 승인 경로는 [상세 릴리스 범위](../ocean-ai-platform/docs/82_SOURCE_CONTRACT_AND_MODEL_EXECUTION_RELEASE.md)를 따른다.

## 개발용 다중 모델·장기 예측 화면

최신 **전체 관측 항목 비교**는 `/forecasting?workspace=all-observations`다. 218개 항목·2,127개 source/station/item/depth 채널을 보존하고 채널당 18계열·20설정을 동일 24h Lookback·1/6/24h origin/target으로 평가한다. 첫 수온·염분·유속 60설정은 실제 학습·2026년 1~6월 TEST·120회 fresh reload 검증을 마쳤다. Validation으로 고정한 지평별 선정, 실제 유효 TRAIN 월·창 수·Epoch·수렴 미확인·실측/예측/잔차와 전체 split 지표를 화면에 표시한다. TEST 결과로 재선정하지 않는다. 전체 큐는 실행 중이며 독립 검증 대기 결과는 공개 성능 CSV에서 제외한다. [48번 선정·검증·제한](48_ALL_OBSERVATION_MODEL_SEARCH.md) · [현행 진행](48_ALL_OBSERVATION_MODEL_PROGRESS.json) · [지평별](48_ALL_OBSERVATION_MODEL_METRICS.csv) · [월별 지표](48_ALL_OBSERVATION_MONTHLY_METRICS.csv).

이 비교는 원문 숫자 기반의 채널별 단변량 개발 실험이다. 방향/벡터/프로파일·다중 관측소 pooling의 요구조건, 이상탐지·QC 독립 정답과 물리 원천 승인을 생략하지 않는다. 재현 검증은 담당 승인자의 운영 승인과 다르며 이 트랙에서 운영 Registry·배포 포인터를 자동 변경하지 않는다. 조위 10년 이상·7/14/30일 연구는 47번의 별도 프로토콜로 유지한다.

`/forecasting`과 `/mlops?workspace=prediction`은 [다중 모델 실험실](43_MULTIMODEL_PREDICTION_LAB.md), [실제 후보 평가](44_PREDICTION_MODEL_EVALUATION.md), [ARIMA/SARIMAX·TFT·iTransformer 확장](45_PREDICTION_EXTENSION_IMPLEMENTATION.md)을 연결한다. [계절별 단기 비교](46_SEASONAL_FORECAST_STUDY.md)는 별도 보존한다.

최신 `/forecasting?workspace=long-term`은 실제 10년 이상 입력을 확인한 원천 코드에 12계열·7/14/30일·독립/통합·단/다변량·6종 Lookback·직접/잔차 비교를 실행한다. 같은 목표시각의 실측·모델별 예측·잔차 그래프, 설정·학습시간·Epoch, 전체 Macro 및 관측소·월별 TEST 지표를 연결한다. 현재 전체 4,803개 작업은 실행 중이고, 인천 대표 12계열 결과는 Validation이다. TEST 공개와 최종 선정·승인·배포가 완료된 것으로 해석하지 않는다. 정확한 기간·원천·학습 불가 사유·검증과 남은 작업은 [47번 실행 문서](47_ALL_STATION_LONG_TERM_FORECAST.md)를 따른다.

개발 세션과 long-term campaign은 운영 Registry·승인 입력 큐와 분리한다. 아래의 승인·등록·serving 경로를 자동으로 통과시키지 않는다.

## 버전 추적과 후보의 근거

`ModelRegistry`는 모델·Dataset·Feature·Label·전처리 버전, 지표, artifact 경로, 배포 상태·대상·시각과 Champion 상태를 보존한다. 새 비교 경로는 committed job ID, report/artifact SHA, 분할 snapshot·정책 hash와 독립 검토 이력을 `metrics_json.provenance`로 연결한다. `RetrainingHistory`는 이 검증된 후보 등록 단계에서 실제 worker 학습 시작·종료 시각과 비교 결과를 기록한다.

클라이언트가 제출한 지표나 업로드 경로만으로 `/models`에 모델을 적재하지 않는다. `/candidates/register`와 호환 `/models`는 검증된 비교 영수증 및 해당 모델 버전의 실제 독립 검토를 요구한다. 등록 결과는 `PENDING_APPROVAL`/`CANDIDATE`이며 등록만으로 serving하지 않는다.

## 비교 실행과 정책

[preflight](../ocean-ai-platform/backend/app/ml/comparison_runner.py)는 [승인 Dataset v2](18_DATASET_REGISTRY.md), 원천 receipt, 고정 세 분할, 동일 test origin/target, source/feature as-of와 정확한 입력 hash를 확인한다. 정책에는 과업·domain·item·target·단위·자료형·horizon·lookback·Feature ID와 아래 내용이 고정된다.

| 정책 | 고정하는 내용 |
|---|---|
| `SPLIT_PROTOCOL` | 분할 전략, Dataset ID·참여 digest·기간, 잠긴 holdout, embargo·분리 그룹 |
| `EVALUATION_PROTOCOL` | train-only 전처리, validation 후보 선택, 명시적 train+validation 재fit 선택, 후보 파라미터, 동일 test pair, worker의 한정 lease/시도 정책 |
| `ACCEPTANCE_POLICY` | 과업별 표본·성능·오류·수치 호출 지연 및 비용 조건 |

최종 test를 tuning에 사용하지 않는다. 수용 임계값은 versioned 정책 초안과 실제 reviewer 승인을 구분한다. 예를 들어 5% 개선폭은 공학적 제안이며 가이드 규정이나 사용자 승인값이 아니다. 승인 기준이 없으면 `NOT_DEFINED` 또는 구체적 blocker로 남긴다.

## 자료형과 평가 범위

72개 `(domain,item,task)` 키는 `REPRESENTATION_BASELINE_SCOPE_PARTIAL`이다. 자료형 6종·업무 알고리즘 3종의 연결이며 72개 업무 전체의 운영 적합성 또는 72개 학습 모델이 아니다.

| 자료형 | 현재 기준선/평가 범위 |
|---|---|
| Scalar | persistence와 train 전처리·validation 선택 Ridge, 승인 단위의 MAE/RMSE/bias |
| Circular direction | cos/sin 표현과 wrapped degree error, 명시된 paired magnitude |
| Signed HF radial | 부호를 보존한 값, 승인 geometry/QC/coverage |
| Vector UV | 승인된 명시적 grid cell·좌표계의 UV와 vector norm error; 전체 공간장 예측은 별도 |
| Profile bins | 단일 target/unit과 고정된 bin 대응; 방향 bin은 원주 오차, 임의 혼합 단위·보간 없음 |
| Trajectory | 명시된 WGS84 position endpoint와 위도 절댓값 85도 미만 범위, dateline 처리·구면 근사 거리; 유도 유속·추가 channel은 별도 계약 필요 |

Forecast는 기준선·Ridge를 같은 잠긴 test pair에서 평가한다. 이상탐지는 NORMAL/BAD 근거에 맞춘 robust score와 조정하지 않은 point/event 지표를 사용한다. 품질검토는 NORMAL/SUSPECT/BAD/MISSING 담당 Label과 규칙 결과·`NOT_EVALUATED`의 전체 비교, agreement·false-good 등을 보고한다. 학습 점수의 이진 성능은 NORMAL/BAD 부분집합임을 표시하고 최종 QC 판정을 만들지 않는다.

`validate_metrics` 호환 helper는 FORECASTING의 MAE/RMSE/latency와 분류의 precision/recall/F1/AUROC/FPR/FNR/latency, 유한수·범위를 검사한다. helper 통과만으로 비교·수용·승인을 증명하지 않는다. `/champion-challenger`는 저장 지표 두 개를 조회하는 API이며 동일 holdout의 기존 Champion 재평가 실행기가 아니다. 현재 비교 adapter의 기준선·후보 평가와 기존 운영 모델의 paired 재평가는 구분한다.

## Durable worker와 API

[job_queue.py](../ocean-ai-platform/backend/app/ml/job_queue.py)는 SQLite WAL 큐의 멱등 job ID·동일 scope 중복 방지, lease·fencing token·heartbeat, 한정 시도·quarantine을 구현한다. 결과 확정 전에 원천·입력·코드를 다시 검사한다. stale worker는 결과를 확정할 수 없다. 큐 완료는 모델 자동 등록·승인이 아니다.

```text
GET  /api/mlops/summary
GET  /api/mlops/readiness
GET  /api/mlops/adapters
GET  /api/mlops/retrain-history
POST /api/mlops/protocols/draft
POST /api/mlops/protocols/{sha256}/decision
POST /api/mlops/training/enqueue
GET  /api/mlops/training/jobs
POST /api/mlops/candidates/review
POST /api/mlops/candidates/register
POST /api/mlops/models/{model_version}/decision
POST /api/mlops/models/{model_version}/deploy
POST /api/mlops/models/{model_version}/rollback
GET  /api/mlops/serving/health?scope_key=...
POST /api/mlops/serving/predict
```

`POST /api/mlops/retrain`은 worker 사용이 꺼져 있으면 501이다. 켜져 있어도 고정 승인 manifest가 없으면 `FIXED_APPROVED_MANIFEST_REQUIRED` 409이며 임의 split이나 가짜 PENDING 학습 이력을 만들지 않는다. manifest가 있으면 승인 입력 큐 경로로 위임한다. 현재 MLOps 화면은 고정 승인3Dataset 선택→manifest 생성·SHA preflight→큐/재학습 요청을 연결한다. 실제 승인 입력0·계정 미설정·worker 사용 미설정 때문에 요청 버튼은 비활성화된다.

worker CLI는 backend에서 `python -m app.scripts.model_training_worker --poll-seconds 10`이다. `OCEAN_TRAINING_WORKER_ENABLED` 기본값은 0이며 운영자가 명시적으로 설정해야 한다. worker는 application DB를 읽기 전용으로 사용하고 승인·등록·배포를 하지 않는다. 자동 학습 일정·신규 자료/drift trigger는 별도 운영 연결이며 main의 MDC scheduler와 다르다.

## 독립 검토·serving·rollback

1. worker의 실제 committed report/artifact와 동일 test pair를 독립 재현한다. reviewer의 `MODEL_INDEPENDENT_REVIEW`는 정확한 report SHA와 모델 버전에 결합된다.
2. 후보를 등록한 뒤 전용 model decision으로 report·artifact가 포함된 배포 identity를 승인한다. 일반 승인 화면에서 Registry 문자열을 `APPROVED`로 바꾸는 것만으로 이 gate를 통과하지 못한다.
3. `deployment_target=loopback`인 수치 JSON pilot을 명시적으로 배포한다. 실제 수치 smoke test 후 pointer·Registry를 변경하고, DB commit 실패 시 이전 pointer를 복원한다. 임의 H5/pickle을 실행하지 않는다.
4. serving health는 현재 프로세스에서 정확한 artifact의 예측과 승인·원천·코드 무결성을 확인한다. serving API는 loopback으로 제한된다. 최신 승인 철회 또는 코드 fingerprint 변경 시 거부한다.
5. 이전 scope identity의 `MODEL_ROLLBACK` 승인이 있어야 rollback한다. 이전 artifact를 보존하고, 승인 없는 rollback은 pointer/DB를 변경하지 않는다.

현재 정책은 `(domain,item,task,target_variable)`마다 한 Champion이다. horizon·단위는 정확한 report SHA에 포함되지만 여러 horizon Champion을 동시에 운영하는 기능은 아니다. worker의 `local_call_p95_ms`는 수치 함수 호출 시간이며 전체 API p95·throughput·운영 비용의 실증과 다르다.

2026-10-08 13:09 KST 운영 DB에서 source 승인·Dataset·Model Registry·RetrainingHistory·ApprovalHistory는 모두 0이다. 13:10:55 KST GET 검증에서는 canonical worker의 설정·fresh heartbeat·실제 프로세스가 확인됐고 큐는 비어 있다. readiness는 `BLOCKED`, `approved_input_ready=false`, 수용 기준 `NOT_DEFINED`, serving health는 409 `NO_ACTIVE_LOCAL_MODEL`이다. 공개 복사본이 실행 중인 것이 아니라 기존 canonical worker의 상태이며, 코드와 시험 통과를 실제 학습·운영 모델 선정·배포 완료로 세지 않는다.

근거 코드: [routes_mlops.py](../ocean-ai-platform/backend/app/api/routes_mlops.py), [실행 route](../ocean-ai-platform/backend/app/api/routes_mlops_execution.py), [candidate 권위](../ocean-ai-platform/backend/app/ml/candidate_authority.py), [serving](../ocean-ai-platform/backend/app/ml/serving.py). 최신 전체 회귀는 [10/8 감사](10_IMPLEMENTATION_AUDIT.md)와 [current_status.json](current_status.json)을 따른다.

새 [fitted anomaly6모드](25_ANOMALY_AI.md)는 별도 개발 JSON artifact이며 실제 source 승인·72업무 비교·ModelRegistry를 우회하지 않는다. workflow resume 역시 MLOps 추천만 반환하고 training_enqueued/model_registered/deployment_performed는 false다. 실제 계정 설정은 사용자 지시로 운영 시점에 수행한다.
## 10/8 단계별 보완 결과

실제3 native 원천의 동일 TEST각97쌍 비교에서 persistence가 세 TEST오차 모두 낮지만 VALIDATION으로 선정한 WATER_TEMP Ridge를 사후 변경하지 않는다. 격리 정상 권한 E2E는 source→v2→fixedpolicy→worker→독립 reviewer replay→registry→authenticated prediction→배포2회→approved rollback을 완주했다. fixture 모델2건과 원시 artifact는 운영 등록이 아니다. 현재 source/task 학습 준비0이며 source inventory의 운영 수null은 별도 serving readiness에서 검증한다. [29](29_DEVELOPMENT_STAGE_EXECUTION.md).

후속 [개발용 학습·시험 배포](30_EXPERIMENTAL_TRAIN_DEPLOYMENT.md)는2026-07 GR 인천3항목 전체133,876행을 새 고정 날짜 분할로 비교했다. 각 TRAIN25,920행으로5개 Ridge alpha를 적합하고 VALIDATION8,640행의 MAE로 세 PERSISTENCE를 선정했다. TEST전체30,187쌍은 독립 sklearn 오라클과 일치했다. 16개 의존 파일을 고정한 별도8011 serving은 운영 champion/승인/registry와 별도이며 운영 모델 수0을 유지한다. UI의 시험 패널에서 실제 예측을 요청한다.


## 12/9 다변량·관측소 통합·방향·벡터·그래프 확장

새 비교는 `/forecasting?workspace=fusion`에 연결한다. 모델별 실제 학습·Validation, 공통 관측소/예측시간, LOCAL/POOLED·단/다변량, 고정3seed, 실측·예측·잔차·성능·신뢰구간을 같은 데이터셋에서 조회한다. TemporalGNN/STGCN은 실제 좌표 지점 그래프이며 각각 동일 temporal NoGraph 대조군을 둔다. 15개 leave-one-station-out Ridge 실험은 known-node 주 비교와 별도로 학습·선정에서 관측소를 제외한다.

모든132후보가 종료된 뒤 seed 평균 Validation 오차로 group을 선정하고 불변 selector에 결합해 TEST를 처음 물질화한다. TEST 결과로 group/seed를 다시 선정하지 않는다. 신뢰도는 관측소 코드 동일 가중 Macro RMSE, 함께 짝지은 native 달력 블록 7일(3/14일 민감도),2,000회 점별95% 구간과 seed 변동으로 보강한다. 3seed 표준편차를 모집단 신뢰구간으로 해석하거나 다중비교 오류율 통제·모든 항목의 운영 최적 모델을 주장하지 않는다. 실제 건수·재로드·한계·회귀와 결과 집계는 [49](49_FUSION_TYPED_SPATIAL_MODEL_COMPARISON.md)에 기록한다.

기존 47/48번 동결 실행과 별도 버전이며 source의 단위/시계/센서 물리 승인, 운영 ModelRegistry·Champion·serving·배포 쓰기는 수행하지 않는다. 복구된10년 단변량 입력과 새3노드 단기 입력을 이전17노드 장기 다변량 실험의 통과로 소급 변경하지 않는다.


12/10 위 융합 트랙의660설정/1,260artifact를 실제 학습·재생 검증했다. 사전등록16직접대조·관측소제외15fold와 항목별 선택/TEST 성능·실패/악화 근거는 [49 최종 결과](49_FUSION_TYPED_SPATIAL_MODEL_COMPARISON.md)를 따른다. 모델을 복잡성이나 같은 TEST 순위로 다시 선정하지 않으며 실제 원문 단위·시간대·센서 유효기간 승인과 prospective 평가를 운영 수용과 구분한다.
