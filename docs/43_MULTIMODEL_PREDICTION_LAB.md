# 43. 해양 예측 모델 실험실과 다중 모델 실행체계

후속 다관측소·사계절 Ridge/LSTM/iTransformer 장기 학습·지평별 비교는 [46번 보고서](46_SEASONAL_FORECAST_STUDY.md)를 따른다. 기존 실행 수치와 분할은 해당 실행의 기록으로 보존한다.

기준일: 2026-12-09. 추가 ARIMA/SARIMAX·TFT·iTransformer 구현·실행과 최신 상태는 [45번 보고서](45_PREDICTION_EXTENSION_IMPLEMENTATION.md)를 따른다. 사용자가 지시한 조위·해수유동·수온의 실제 학습·평가·시험 배포·실측 비교를 구현한다. 추가 지시의 기준모델·머신러닝·딥러닝·Transformer·시공간/물리 융합 모델은 실제 Adapter와 입력이 갖춰진 범위부터 실행한다. 모델 이름 목록, 구현 가능성, 실제 fitting·평가·배포 검증을 서로 구분한다.

## 목표 화면과 기존 구조

- `/forecasting`: **해양 예측 모델**. 실제 원천·관측소·항목·수심·기간 선택부터 후보 다중 선택, 시간순 분할, 학습·평가·선정, 개발 시험 배포, 동일 목표시각 실측·예측·오차 비교를 제공한다.
- `/mlops?workspace=prediction`: 같은 실험실 컴포넌트를 사용한다. 기존 MLOps 등록부·승인·운영 배포 검토 기능은 유지한다.
- 기존 조위 Persistence API와 기준선 진단은 호환성을 유지한다. 새로운 개발 실험을 승인된 운영 Model Registry 또는 Final QC로 승격하지 않는다.

```mermaid
flowchart LR
  P[보존 Parquet와 동결 카탈로그] --> L[정확한 원천·관측소·항목·수심 선택]
  L --> D[원문 SHA·행 계보를 가진 개발 Dataset]
  D --> S[고정 TRAIN / VALIDATION / TEST]
  S --> A[공통 Model Adapter]
  A --> V[TRAIN 적합·VALIDATION 선정]
  V --> T[동일 origin / target의 독립 TEST]
  T --> R[개발 모델·평가·실행 환경 보존]
  R --> E[해시를 검증한 로컬 시험 배포]
  E --> C[실측·예측·잔차·오차 비교]
  R -. 별도 승인과 수용 기준 .-> M[기존 운영 MLOps]
```

## 다중 에이전트 역할과 완료 판정

| 담당 | 소유 범위 | 최종 확인 기준 |
|---|---|---|
| A — 학습 실행·시험 배포 | `prediction_lab.py`, lab router, 해당 backend 시험 | 실제 비동기 작업·고정 분할·다중 horizon·후보 비교·release·재로드·stale 거부 |
| B — UI·상태 검증 | `PredictionLabWorkspace`, 자료형/응답 검증, Forecasting, frontend 시험 | 선택/적용/실행·모델 목록·진행/Loss·평가·배포·실측 비교·오류·이력 |
| C — 모델 Adapter·독립 점검 | `prediction_adapters.py`, 원저자 모델 이식, Adapter 시험 | 실제 fit/predict/save/load·공식 출처/라이선스·train-only 전처리·독립 재현 |
| 총괄 | 실제 Parquet loader·개발 gate·공통 메뉴/MLOps·통합 실행·문서 | 실제 세 관측종 학습·독립 수치 대조·실 API·회귀·화면 확인과 완료/미완료 구분 |

## 원천과 Metadata Contract

실제 월별 원천과 동결 검증 카탈로그를 사용한다. 2026-07 목록에는 조위 183·수온 109·유속 71개의 source/station/item/depth 조합, 합계 **363개 선택지**가 있다. 동일 관측소의 서로 다른 센서 코드·수심·원천은 합치지 않는다.

| 관측종 | 실제 확인한 시험 입력 | 조건 |
|---|---|---|
| 조위 | `GR_OBS_ST / DT_0001 / TIDE_LEVEL_VEGA` | 원문 관측시각 우세 간격 60초, 원문 숫자 단위 |
| 수온 | `GR_OBS_ST / DT_0001 / WATER_TEMP` | 원문 관측시각 우세 간격 60초, 원문 숫자 단위 |
| 고정 관측소 유속·유향 | `GD_OBS_BU / TW_0069 / CURRENT_SPEED + CURRENT_DIRECT` | 정확한 동일 시각 pair, 우세 간격 300초 |
| 다른 수층의 유속·유향 | `GD_OBS_VBU / KG_0024 / CURRENT_SPEED2 + CURRENT_DIRECT2` | 표층 코드, depth `0/0/0`, 1800초. 다른 수층과 혼합하지 않음 |

자료 원문의 단위·배율·기준면·시간대·실물 센서 유효기간·QC 의미는 이 실험으로 승인되지 않는다. 원문 날짜를 UTC로 바꾸지 않는다. 유향의 단위/방위/to-from 근거가 없는 경우 기본은 실제 유속 숫자의 scalar 예측이다. 명시적으로 선택한 조건부 polar 숫자 실험만 수학적 X/Y를 계산하며 물리적 동/북 U/V 또는 HF 공간장으로 표시하지 않는다. `CURRENT_V_SPEED`를 임의로 V 성분으로 해석하지 않는다.

선택 Dataset은 원천 manifest·파일 SHA·카탈로그 SHA·파일 행 locator·원문 값/QC·수심을 포함한다. 중복 clock은 임의 선택하지 않고 제외하며, 빈값·비수치·미존재 목표시각·시계열 간격 공백은 사유와 분모를 보존한다. 원문 `-99` 등을 승인된 결측 코드로 추정하지 않는다. 파일·manifest·선택 조건이 바뀌면 실행/재배포/비교를 차단한다.

## 분할·지평·선정 프로토콜

TRAIN → VALIDATION → TEST의 원문 시각 경계를 명시한다. 예측 기준시각과 모든 목표시각은 같은 분할에 속해야 하며 분할 경계를 넘는 학습 target은 제거한다. lookback에는 기준시각까지 실제 관측된 과거 행만 쓴다. 1·10·30·60·180·360·720·1440·2880·4320분 지평에서 실제 목표시각의 원문 행을 정확히 찾는다. 중간 미래 실측을 입력으로 넣는 teacher forcing이나 보간을 하지 않는다.

여러 지평을 선택하면 모든 지평의 정답과 필요한 과거 입력을 확보한 **공통 origin**으로 비교 집합을 고정한다. 관측주기·학습기간·TEST 길이가 지평을 수용하지 못하면 구체적인 부족 사유를 반환한다. 다른 화면에서 전달한 7월 9일 cutoff를 7월 말 전체 자료로 확장하지 않는다.

전처리·모델 계수는 TRAIN에서만 적합한다. VALIDATION으로 모델·하이퍼파라미터를 선정하고 그 결과를 TEST로 재선정하지 않는다. Seasonal Naive는 명시한 주기를 목표시각에서 충분히 빼 origin 이하의 실제 원문을 찾는다. 이 과거 reference가 없으면 모든 후보의 해당 origin을 공통 제외한다. Harmonic의 개발용 주기 후보는 승인된 천문조 상수나 수치모델을 뜻하지 않는다.

## 공통 Adapter와 후보 상태

각 Adapter는 `validate_inputs`, `prepare_features`, `fit`, `predict`, `evaluate`, `save_artifact`, `load_artifact`, `benchmark`, `deploy`, `health_check`의 공통 계약을 제공한다. 가용 라이브러리·구현·입력 준비와 실제 실행 성공을 구분한다. 모델별 exact 설정·seed·원천/분할 SHA·라이브러리 버전·라이선스·환경·Epoch/Loss를 산출물에 기록한다.

최초 실제 실행한 예측 Adapter는 **14종**이다: Persistence, Seasonal Naive, Moving Average, Harmonic, Ridge, Random Forest, HistGradientBoosting, XGBoost, LightGBM, LSTM, GRU, TCN, CNN-LSTM, PatchTST. 각각 조위·수온·유동에 fitting/예측·저장·재로드를 수행했다. Ridge alpha 3개를 포함해 업무별 16개 설정, 전체 **48개 후보**를 비교했다. 추가 4종과 기존 3개 비교 기준을 27설정으로 실행하여 현재 가용 예측 계열은 **18종**이다. 최초 실험 지표는 [평가 보고서](44_PREDICTION_MODEL_EVALUATION.md), [JSON](43_MULTIMODEL_PREDICTION_LAB.json), [지평별 CSV](44_PREDICTION_MODEL_METRICS.csv)에 보존한다.

PatchTST는 원저자 commit `204c21efe0b39603ad6e2ca640ef5896646ab1a9`의 supervised Model/backbone/layers/RevIN을 이식했다. 상대 import·출처 주석 외 알고리즘 본문을 유지하며 Apache-2.0과 RevIN MIT 라이선스·원본/이식 SHA를 `app/ml/vendor/patchtst/provenance.json`에 보존한다. 원래 head를 명시한 horizon-major target에 학습시키는 wrapper를 사용한다. 특정 논문 benchmark 성능 재현을 의미하지 않는다.

IsolationForest와 OneClassSVM은 별도 **이상탐지 Adapter 2종**이다. TRAIN 비지도 fitting, VALIDATION score의 고정 99% 분위수, TEST 점수·원문/예측 residual 연결을 실제 실행했다. 원천을 정상이라고 가정하지 않고 독립 정답이 없으므로 Precision/Recall/F1과 센서 고장 원인을 확정하지 않는다. 5,000 TRAIN 행을 넘는 OneClassSVM은 자원 제한으로 명시 차단한다.

| 후속 후보/과업 | 추가로 필요한 입력 또는 구현 |
|---|---|
| ARIMA/SARIMAX | 실제 statsmodels·native-grid·고정계수 Kalman·JSON 재시작 구현/실행. 외생변수·승인 계절성은 미사용. [45](45_PREDICTION_EXTENSION_IMPLEMENTATION.md) 참조 |
| TFT·iTransformer | 실제 TFT PyTorch adaptation·원저자 iTransformer 이식/회귀/학습/재로드. 입력·원본 대비 편차는 [45](45_PREDICTION_EXTENSION_IMPLEMENTATION.md) 참조 |
| GNN·ST-GCN | 관측소/격자 topology·좌표·공간 holdout·센서 유효기간과 전용 graph Adapter |
| ConvLSTM | 고정 공간 격자·유효 mask·다중 시각 tensor와 공간 분할 |
| Physics-guided ML | 확정 물리 단위·기준면·수심/수치모델·경계조건·물리 제약 정의 |
| 수치모델 AI 잔차 보정 | 실제 issued-at·valid-time·모델 판본과 관측의 동시각/동일 기준면 대응 |
| 이상탐지·Drift 성능 평가 | 정상 학습 구간·독립 정답·기준 센서·유효기간·오경보 기준. 미확정 정답으로 정확도를 만들지 않음 |

이 표는 구현 완료 선언이 아니다. 실행 가능한 모델은 실제 artifact와 fitting·예측·독립 TEST 결과가 있어야 완료로 판정한다.

## 실행 환경·의존성·권한

검증 PC는 Windows x64, Python **3.14.2**, PyTorch **2.12.0+cpu**, CUDA 사용 가능 장치 **0개**다. XGBoost **3.4.1**, LightGBM **4.7.0**, statsmodels **0.15.0**, scikit-learn **1.8.0**을 확인했다. [`requirements-prediction-lab.txt`](../ocean-ai-platform/backend/requirements-prediction-lab.txt)에 선택 모델 계층의 재현 버전을 고정한다. CUDA가 없으면 GPU 요청을 거부하며 CPU 실행을 GPU로 표시하지 않는다.

새 `/api/prediction-lab/` namespace는 `PREDICTION_LAB_ENABLED=true`와 development/test/local 환경·loopback 접속에서만 열린다. 각 세션의 별도 capability는 `X-Prediction-Lab-Token`으로 전달하고 운영 Authorization·URL·브라우저 저장소에 보관하지 않는다. 다른 origin 요청은 차단하며 이 capability는 운영 등록·승인·Final QC에 사용할 수 없다.

공식 구현 근거: [scikit-learn Ridge](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.Ridge.html), [HistGradientBoosting](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.HistGradientBoostingRegressor.html), [PyTorch LSTM](https://docs.pytorch.org/docs/stable/generated/torch.nn.LSTM.html), [GRU](https://docs.pytorch.org/docs/stable/generated/torch.nn.GRU.html), [TransformerEncoder](https://docs.pytorch.org/docs/stable/generated/torch.nn.TransformerEncoder.html), [XGBoost](https://xgboost.readthedocs.io/), [LightGBM](https://lightgbm.readthedocs.io/), [원저자 PatchTST](https://github.com/yuqinie98/PatchTST). 패키지 및 원저자별 라이선스와 실제 실행 버전은 artifact metadata를 기준으로 한다.

## API와 실행 순서

아래 prefix는 `/api/prediction-lab`이다. 세부 데이터형은 실제 `/openapi.json`의 RunBody/DeployBody/CompareBody/PredictBody/RollbackBody/AnomalyBody를 따른다.

| 메서드·경로 | 동작 |
|---|---|
| `GET /context?month=2026-07` | 실제 원천·모델 상태/사유·라이선스·장치·상한 |
| `GET /history` | 최근 50개 서버 보존 실행 요약과 무결성·평가·시험 release, 읽기 전용 |
| `POST /sessions` | 24시간 개발 세션과 별도 capability |
| `GET /sessions/{lab}/runs` | 인증된 해당 세션 실행 이력 |
| `POST /sessions/{lab}/runs` | 카탈로그 SHA·고정 기간/분할·후보·지평·device·설정·revision으로 비동기 실행 |
| `GET /sessions/{lab}/runs/{run}` | QUEUED/RUNNING/SUCCEEDED/FAILED, 실제 단계/진행/Epoch/Loss·평가·해시 |
| `POST /sessions/{lab}/runs/{run}/deploy` | run/artifact SHA의 로컬 시험 release, 명시적 Challenger 선택도 구분 |
| `POST /sessions/{lab}/runs/{run}/compare` | 배포/Challenger 재로드로 동결 TEST 재계산, 페이지당 최대 2000행 |
| `POST /sessions/{lab}/runs/{run}/predict` | 기준시각까지의 실제 lag만으로 직접 다중 지평 예측, 미래 실측/오차 null |
| `POST /sessions/{lab}/runs/{run}/rollback` | active release SHA와 보존 release ID 확인 후 로컬 복귀 |
| `POST /sessions/{lab}/runs/{run}/anomaly` | 동결 자료의 IF/OCSVM fitting·calibration·TEST score·residual 근거 |

학습 요청은 `request_key`, `expected_session_revision`, `catalog_sha256`, `choice_id`, `month`, `start`, `train_end`, `validation_end`, `end`, `lookback_steps`, `horizons_minutes`, `model_ids`, `device`, `epochs`, `parameters`를 고정한다. 종료 경계는 exclusive다. 중복 request key는 멱등 재생하며 같은 세션의 병행 작업을 차단한다. 세션당 최대30개 run·동시32개 세션, 작업 큐 최대4개·학습 worker1개, 최대80,000 원천 행·120 lookback·10지평·18모델 계열·30epoch다. stale revision/모델/release·변경 자료는409, 잘못된 입력422, 제한 초과429다.

글로벌 이력은 토큰 없이 요약을 읽지만 세션·토큰/해시·파일 경로·원시 행을 노출하거나 다른 세션의 쓰기를 허용하지 않는다. 운영 승인·배포·Rollback은 기존 MLOps gate가 별도로 관리한다.

## 단계별 실제 완료·미완료

| 단계 | 결과 | 다음 조건 |
|---|---|---|
| 1 기준·ML | Persistence/SeasonalNaive/Ridge/HGB/XGB/LGBM·MovingAverage/Harmonic/RF 실제 실행 | 물리 사실·수용 기준과 TRAIN 기반 Harmonic 개선 |
| 2 딥러닝 | LSTM/GRU/TCN/CNN-LSTM 실제 CPU fitting·독립 TEST·재로드 | 여러 기간·관측소·사건별 성능 검증·충분한 학습 예산 |
| 3 Transformer | PatchTST·TFT·iTransformer 실제 실행 | TFT는 MSE point/sparse decoder adaptation, scalar/dimension 제한. 외부 미래/정적 공변량과 다중 관측소 검증은 추가 필요 |
| 4 시공간 | 입력 요구·차단 사유 명시 | HF 공간장·grid/graph·공간 holdout·GNN/ST-GCN/ConvLSTM 구현 필요 |
| 5 물리 융합 | 입력 요구·차단 사유 명시 | 천문조/수치모델/기상의 issued-at·단위·기준면·유효시각과 잔차 보정 Adapter 필요 |
| 이상탐지 | IF/OCSVM 실제 점수·calibration·TEST·원문/residual 연결 | AE/VAE/TranAD/streaming Drift 미구현. 정답·기준센서·동일 범위 근거가 없으면 평가/Fusion 차단 |
| 운영 MLOps | 기존 승인/등록/serving gate 유지 | 승인 Dataset·수용 기준·배포 권한·운영 실행기 필요, 개발 결과 자동 승격 없음 |

## 총괄 검증 결과

- 실제 HTTP의 세 업무·48후보 학습·시험 배포·TEST 재추론·최대72시간 미래 출력 PASS.
- 독립 에이전트가 전체 Validation/TEST 예측·지표·membership·106개 원문 locator·미래 출력을 재대조했다. 독립 검사1,354,481개 PASS이며 dataset 개수·정확도가 아니다.
- 전체 backend **1204 passed / 1 skipped / 0 failed**, 마지막 이력 변경 관련 **17 passed**(기존14개 중복 포함). 전체 frontend **207 passed / 0 failed**, TypeScript/Vite build PASS, lint0 errors·기존2 warnings.
- 실제 Challenger 배포·비교·Rollback·stale release 거부, lab capability의 운영 쓰기 거부와 운영 Dataset/Model Registry0건 유지 PASS.
- 장기 지평 성능 저하·국소 Harmonic의 큰 오차·물리 사실 미확정은 [44](44_PREDICTION_MODEL_EVALUATION.md)에 기록했다. 모델 실행 성공이 운영 성능 수용을 뜻하지 않는다.

실행 증거는 `D:\AI_Observation\outputs\prediction-lab-20261209`, 원천·독립 검증은 `D:\AI_Observation\outputs\forecast-source-review-20261209`에 보존한다. 모델 계수·개별 원문·capability는 Git에 포함하지 않는다. Windows Computer Use 화면 캡처가 재선택 후에도 두 번 `window capture timed out: timed out waiting on channel`로 실패하여 최종 브라우저 픽셀 대조는 미완료다. API·모델 재추론·프런트엔드 회귀 통과를 화면 캡처 완료로 해석하지 않는다.
