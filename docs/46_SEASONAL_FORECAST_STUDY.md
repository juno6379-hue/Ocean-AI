# 46. 2025년 관측소·계절별 조위 예측 비교

기준일: 2026-12-09. **3개 관측소 × 4계절 대표 월의 실제 조위 원천으로 12개 월내 시간순 분할 실험을 완료했다.** 각 조합의 Ridge 3개 alpha·LSTM·iTransformer와 두 기준선을 합해 84개 설정을 평가했다. 이 중 학습 설정은 60개, 기준선은 24개다. 2026년 7월의 이전 TEST를 재사용하지 않았다.

LSTM·iTransformer 각 12회는 최소 15·최대 300 epoch, Validation plateau와 학습률 감소를 적용했다. 24회 중 **22회는 선언한 Validation patience 조건**, **2회는 300 epoch 상한**에 도달했다. 상한에 도달한 두 모델을 충분 학습·수렴 완료로 표시하지 않는다. 실제 동결 지표는 아래 표와 [전체 JSON](46_SEASONAL_FORECAST_RESULTS.json)에 있다.

사전 고정한 세 학습 계열의 TEST macro RMSE를 설명용으로 비교하면 최저값은 **Ridge 9개 지평、iTransformer 1개 지평**였다. 이는 이번 설정·데이터에서 관찰한 결과이며 신경망의 본질적 우열이나 새 운영 모델 선정을 뜻하지 않는다. 각 지평의 local VALIDATION 정책과 구분해 제시한다.

이번 범위는 같은 관측소·각 월에서 다시 학습한 **repeated local chronological evaluation**이다. 처음 보는 관측소·계절에 대한 일반화, 다른 연도·사건·센서의 성능 또는 운영 승인까지 확정한 연구가 아니다.

## 데이터와 사전 고정 계획

원천은 `GR_OBS_ST / TIDE_LEVEL_VEGA`, 관측소는 인천 `DT_0001`, 울릉도 `DT_0013`, 통영 `DT_0014`다. 2025년 1·4·7·10월을 겨울·봄·여름·가을의 대표 월로 하나씩 선택했다. source/station/item/깊이 grain 코드는 월 사이 정확히 유지했다. 코드 동일성이 물리 센서 교체·유효기간의 연속성을 입증하지 않는다.

보유 원천 **530,146행**은 독립 예측 수·정확도·승인 QC 건수가 아니다. 고정 예측 출발시각 수는 **TRAIN 22,801 / VALIDATION 5,121 / TEST 6,297**이다. TEST는 6,297개 출발시각에 10개 지평을 대응한 62,970개 origin–horizon 쌍이며, 중첩 구간과 여러 모델을 독립 관측 표본처럼 세지 않는다.

- 입력: 원문 1분 격자에서 정확한 10분 간격 행 144개, 마지막은 origin 실측. 최초~최종 입력 시각 차는 **1430분**이다. 1440개의 1분 행을 입력한 실험이 아니며 평균·보간을 하지 않았다.
- 예측 출발시각: 월 시작 native clock에 맞춘 **10분 stride**. 입력 간격·target native cadence와 구분해 성능 확인 전에 동결했다.
- 목표: 1·10·30분, 1·3·6·12·24·48·72시간의 **정확한 원문 시각 행**. 10개 지평은 모든 설정에서 동일 origin을 쓴다.
- 분할: TRAIN `[월1일,19일)`, VALIDATION `[19일,25일)`, TEST `[25일,다음달1일)`. origin과 모든 target이 같은 분할에 속하지 않으면 제외한다.
- 계절 기준선: 각 target에서 24시간 정수배를 빼 origin 이하의 정확한 과거 행을 쓴다. 미래 실측을 재입력하지 않으며, 24시간은 사전 선언된 공학적 주기다.

최초 strict preflight는 origin→72시간 사이 모든 1분 행의 연속성을 요구해 울릉도 1월 TEST를 **8개**만 남겼다. 모델을 학습하거나 성능을 계산하기 전에 **전체 12개 조합을 같은 `EXACT_TARGETS_ONLY` 정책으로 일괄 개정**했고 해당 TEST는 **550개**가 됐다. 과거 입력·모든 실제 목표 행의 정확성은 그대로 유지하며 중간 미래 결측의 여부·건수는 별도 보존한다. 예측에 입력하지 않는 중간 미래 행의 결측으로 대부분의 평가 표본을 배제하는 편향을 줄이기 위한 가용성 변경이다. 원천 값·해역별 성능을 보고 관측소를 바꾸지 않았다. 최초 strict와 revision2의 명세·준비 영수증·원천 SHA는 비공개 저장소에 모두 보존한다.

최초 data spec: `c929775d2593f6b9d02729bc8dd5e9b90fb24074c4e5db17461c0b10252a6b00`

최종 data spec: `259e8fbb11dcda533f7125def75206c02488454716ea272b1a9ecb0159413503`

아래 마지막 열은 입력·목표 exact 조건을 확인한 후보 origin에서 최대 target까지 중간 native 행 결측이 있었던 건수다. 이후 계절 기준선이 없는 경우 추가 제외될 수 있어 최종 채택 origin 수와 같은 통계가 아니다. 요청한 입력·목표 행이 없으면 제외하며, 결측을 보간해 행을 생성하지 않는다.

| 관측소 | 월 | 원천 행 | TRAIN origins | VAL origins | TEST origins | 중간 미래 gap origins |
|---|---|---|---|---|---|---|
| 인천 · DT_0001 | 2025-01 | 44640 | 2016 | 432 | 576 | 0 |
| 인천 · DT_0001 | 2025-04 | 43193 | 2014 | 432 | 281 | 875 |
| 인천 · DT_0001 | 2025-07 | 44580 | 1836 | 369 | 576 | 483 |
| 인천 · DT_0001 | 2025-10 | 44637 | 2016 | 432 | 576 | 432 |
| 울릉도 · DT_0013 | 2025-01 | 44631 | 2016 | 432 | 550 | 543 |
| 울릉도 · DT_0013 | 2025-04 | 43199 | 2016 | 432 | 432 | 350 |
| 울릉도 · DT_0013 | 2025-07 | 44640 | 2016 | 432 | 576 | 0 |
| 울릉도 · DT_0013 | 2025-10 | 44637 | 1863 | 432 | 576 | 855 |
| 통영 · DT_0014 | 2025-01 | 44637 | 2016 | 432 | 576 | 443 |
| 통영 · DT_0014 | 2025-04 | 43200 | 2016 | 432 | 432 | 0 |
| 통영 · DT_0014 | 2025-07 | 44394 | 1725 | 432 | 570 | 639 |
| 통영 · DT_0014 | 2025-10 | 43758 | 1251 | 432 | 576 | 407 |

**단위·배율·기준면·시간대·원문 QC 의미와 물리 센서 유효기간은 미승인 상태다.** 모든 오차는 동일 원천 항목의 숫자 단위이며 cm·m 등의 물리 단위로 단정하지 않는다. native clock의 관측 인과성 검증이 수신 시각 기반 온라인 가용성 검증을 대신하지 않는다.

## 학습·선정·TEST 개봉 순서

1. 원천·가용성·12개 조합·분할·입력/target 간격·origin stride·모델 설정·seed·최대 훈련 예산을 동결했다.
2. 모든 12개 조합에서 TRAIN 전용 scaling·계수/역전파 학습과 VALIDATION 추론을 완료했다.
3. 각 조합·seed·예측 지평의 family와 Ridge alpha를 local VALIDATION으로 선정하고 selector를 불변 파일로 저장했다.
4. **모든 훈련과 selector 동결 후에만** 12개 조합의 TEST 추론과 최종 평가를 실행했다. TEST 결과로 모델·epoch·alpha를 다시 선정하지 않았다.

Ridge alpha 후보는 0.1/1/10이다. LSTM과 iTransformer는 각각 하나의 고정 architecture(hidden32, batch128, iTransformer heads4·layer1)를 동일 연구 profile로 학습했다. 탐색 범위가 다르므로 아래 결과로 LSTM의 본질적 열등이나 모든 모델의 최적화 완료를 주장하지 않는다.

신경망은 CPU·seed `20261209` 한 개, 최대300/min15 epoch, Adam lr0.001, validation patience10, ReduceLROnPlateau patience4·factor0.5·min_lr1e-5, min_delta1e-7, gradient norm clip1을 사용했다. **NN checkpoint는 10개 지평 전체를 합친 TRAIN-standardized VALIDATION MSE의 최저 epoch 하나**다. 지평마다 다른 NN checkpoint를 따로 최적화한 실험이 아니다. 각 지평의 family와 Ridge alpha 선정만 별도로 한다.

`min15`는 훈련 종료 판정의 하한이다. 전체 관찰 epoch 중 최소 validation loss가 더 일찍 나왔다면 복원 best epoch는 15 이전일 수 있다. 예를 들어 울릉도 10월 LSTM은 17 epoch를 관찰하고 best7을 복원했다. 실행 epoch와 실제 사용 checkpoint를 혼동하지 않는다.

## 실제 TEST 지평별 비교

아래 RMSE는 12개 station–season cell의 RMSE를 같은 비중으로 평균한 **macro RMSE**다. 이 TEST 표는 연구 결과 설명용이며 새 운영 Champion 선정표가 아니다. Ridge는 각 cell·지평에서 VALIDATION으로 고른 alpha의 TEST 지표다.

| 지평 | Persistence | SeasonalNaive | Ridge(VAL alpha) | LSTM | iTransformer |
|---|---|---|---|---|---|
| 1분 | 1.04293 | 38.4964 | 0.56832 | 6.84523 | 5.94901 |
| 10분 | 8.3599 | 38.5177 | 1.1938 | 8.63612 | 5.85823 |
| 30분 | 24.5684 | 38.5972 | 2.32789 | 9.0245 | 6.89788 |
| 1시간 | 48.5962 | 38.7208 | 4.07199 | 12.0794 | 8.56842 |
| 3시간 | 133.703 | 38.8394 | 10.4941 | 28.0391 | 13.136 |
| 6시간 | 194.861 | 38.7665 | 13.0338 | 32.7848 | 12.9863 |
| 12시간 | 46.237 | 38.4662 | 13.2631 | 39.5072 | 14.0486 |
| 24시간 | 38.2899 | 38.2899 | 12.4759 | 21.6059 | 14.4396 |
| 48시간 | 73.5887 | 73.5887 | 23.9659 | 36.3226 | 26.3941 |
| 72시간 | 104.878 | 104.878 | 34.846 | 47.287 | 38.7465 |

![실제 TEST macro RMSE와 skill](assets/seasonal-forecast-study-20261209-horizon-metrics.png)

그래프는 실제 집계지표를 Matplotlib으로 그린 산출물이며 UI 스크린샷이 아니다. skill 축은 큰 음수를 포함하기 위해 signed symlog다. cell skill은 `1−RMSE(model,cell)/RMSE(Persistence,cell)`이며 macro skill은 그 cell skill의 평균이다. **macro RMSE 두 값의 비율로 macro skill을 다시 계산하면 같지 않을 수 있다.**

local VALIDATION 정책은 각 조합·지평에서 미리 고른 family를 그대로 TEST에 적용한다. 120개 선택은 LSTM 4개, Persistence 10개, Ridge 68개, SeasonalNaive 2개, iTransformer 36개이며 하나의 전역 운영 모델이 아니다. 아래 정책 지표와 위의 개별 family 지표를 구분한다. 정책이 특정 TEST family보다 나쁠 수 있어도 같은 TEST를 보고 교체하지 않았다.

| 지평 | local VAL 정책 macro MAE | 정책 macro RMSE | 정책 macro skill | 정책 micro RMSE(진단) |
|---|---|---|---|---|
| 1분 | 0.432485 | 0.628048 | 0.210639 | 0.649128 |
| 10분 | 0.953124 | 1.22483 | 0.571521 | 1.30952 |
| 30분 | 1.84635 | 2.32789 | 0.743207 | 2.61179 |
| 1시간 | 3.25303 | 4.07199 | 0.792447 | 4.72734 |
| 3시간 | 8.59318 | 10.4253 | 0.805291 | 12.6551 |
| 6시간 | 10.5911 | 12.9382 | 0.807942 | 14.7243 |
| 12시간 | 11.3226 | 13.8125 | 0.587165 | 15.1986 |
| 24시간 | 11.6171 | 13.8125 | 0.417985 | 15.6197 |
| 48시간 | 22.1927 | 26.4064 | 0.436931 | 30.0562 |
| 72시간 | 33.1103 | 39.1376 | 0.431634 | 45.1781 |

macro는 관측소·계절을 같은 비중으로, micro는 실제 origin/component 예측을 합쳐 계산한다. micro R²는 관측소 간 level 차이를 포함할 수 있어 진단용이다. [cohort CSV](46_SEASONAL_FORECAST_COHORT_METRICS.csv)는 CONFIGURATION 840행·local family 600행·local policy120행, 합계 1560행이다. `row_kind`로 구분하며 서로 중복 집계하지 않는다. [macro/micro CSV](46_SEASONAL_FORECAST_MACRO_METRICS.csv)는 10지평×6개 family/policy×2집계=120행이다.

## 충분 학습·checkpoint 근거

`VALIDATION_PATIENCE`는 사전 plateau 규칙 도달을 뜻하며 전역 최적해 증명이 아니다. `MAX_EPOCHS`는 상한 도달이며 sufficient_training/converged=false다. 인천 4월 LSTM(best297)과 통영 7월 iTransformer(best300)는 후자다. TEST를 보고 선택한 epoch 상한을 연장하지 않았다.

| 관측소 | 월 | 모델 | 실행 epoch | 복원 best | 정지 이유 | plateau 조건 | 학습·저장·VAL wall초 |
|---|---|---|---|---|---|---|---|
| 인천 | 2025-01 | LSTM | 64 | 54 | VALIDATION_PATIENCE | 예 | 43.0542 |
| 인천 | 2025-01 | iTransformer | 263 | 254 | VALIDATION_PATIENCE | 예 | 26.0643 |
| 인천 | 2025-04 | LSTM | 300 | 297 | MAX_EPOCHS | 아니오 | 185.916 |
| 인천 | 2025-04 | iTransformer | 75 | 65 | VALIDATION_PATIENCE | 예 | 7.97381 |
| 인천 | 2025-07 | LSTM | 129 | 119 | VALIDATION_PATIENCE | 예 | 72.8965 |
| 인천 | 2025-07 | iTransformer | 276 | 266 | VALIDATION_PATIENCE | 예 | 29.6659 |
| 인천 | 2025-10 | LSTM | 34 | 24 | VALIDATION_PATIENCE | 예 | 22.4277 |
| 인천 | 2025-10 | iTransformer | 185 | 177 | VALIDATION_PATIENCE | 예 | 23.1149 |
| 울릉도 | 2025-01 | LSTM | 24 | 14 | VALIDATION_PATIENCE | 예 | 15.4746 |
| 울릉도 | 2025-01 | iTransformer | 31 | 21 | VALIDATION_PATIENCE | 예 | 4.14765 |
| 울릉도 | 2025-04 | LSTM | 40 | 30 | VALIDATION_PATIENCE | 예 | 25.8561 |
| 울릉도 | 2025-04 | iTransformer | 47 | 37 | VALIDATION_PATIENCE | 예 | 7.27257 |
| 울릉도 | 2025-07 | LSTM | 72 | 62 | VALIDATION_PATIENCE | 예 | 46.6017 |
| 울릉도 | 2025-07 | iTransformer | 22 | 12 | VALIDATION_PATIENCE | 예 | 3.06831 |
| 울릉도 | 2025-10 | LSTM | 17 | 7 | VALIDATION_PATIENCE | 예 | 11.2727 |
| 울릉도 | 2025-10 | iTransformer | 27 | 17 | VALIDATION_PATIENCE | 예 | 3.98029 |
| 통영 | 2025-01 | LSTM | 22 | 12 | VALIDATION_PATIENCE | 예 | 14.9498 |
| 통영 | 2025-01 | iTransformer | 214 | 205 | VALIDATION_PATIENCE | 예 | 30.8452 |
| 통영 | 2025-04 | LSTM | 229 | 219 | VALIDATION_PATIENCE | 예 | 162.769 |
| 통영 | 2025-04 | iTransformer | 141 | 131 | VALIDATION_PATIENCE | 예 | 21.1874 |
| 통영 | 2025-07 | LSTM | 67 | 57 | VALIDATION_PATIENCE | 예 | 41.0785 |
| 통영 | 2025-07 | iTransformer | 300 | 300 | MAX_EPOCHS | 아니오 | 45.8459 |
| 통영 | 2025-10 | LSTM | 40 | 30 | VALIDATION_PATIENCE | 예 | 19.3006 |
| 통영 | 2025-10 | iTransformer | 27 | 17 | VALIDATION_PATIENCE | 예 | 4.08436 |

![실제 LSTM 12개 조합의 학습 곡선](assets/seasonal-forecast-study-20261209-training-curves.png)

곡선은 실제 TRAIN/VALIDATION MSE 기록이며 TEST loss가 아니다. 별 표시는 복원한 최소 Validation checkpoint, 붉은 제목은 MAX300 상한이다. JSON에는 두 신경망의 학습 요약·설정·checkpoint SHA와 84개 설정의 학습 메타데이터가 있다. 전체 epoch별 수치 열은 비공개 실행 기록에 보존하고 공개 산출물에는 곡선 PNG만 제공한다.

## 불확실성과 남은 승인

- seed가 1개이므로 seed별 성능 분산·seed 기반 신뢰구간은 `NOT_ESTIMABLE`이다.
- 중첩 지평·동일 관측소·같은 계절을 IID로 취급하지 않았다. paired error의 최소 block은 최대72시간/입력 history 이상으로 선언했지만 각 고정 station–season TEST에서 필요한 4개 완전 block이 부족해 **100개 family-pair/지평 신뢰구간 모두 `NOT_ESTIMABLE`**이다. 임의 CI를 채우거나 유의한 우월성을 주장하지 않는다.
- 한 해의 계절별 한 달·관측소3곳이다. 다른 연도, 계절의 다른 달, 태풍/고조위 사건, 센서 교체, 미관측 관측소의 일반화는 미확정이다.
- source 단위·시간대·QC·센서 연속성 및 운영 수용 기준/담당자 승인은 별도다. Registry·FinalQC·운영 배포는 변경하지 않았다.

## 검증과 연결

독립 에이전트: **PASS**, 12개 조합·84개 artifact 전체 VAL/TEST 재추론·지표·선정·학습 checkpoint·시간계보를 대조했다. **532개 원문 위치와 381,108개 검사**가 통과했다. 검사 개수는 데이터 개수·정확도를 의미하지 않는다. 학습·TEST 개봉 순서와 원문 hash를 확인했으며 추가 모델 학습을 수행하지 않았다.

- backend: PASS · passed=1379, skipped=1, warnings=35, duration_seconds=448.04
- backend_study_postchange: PASS · passed=42, warnings=1, duration_seconds=9.81
- frontend: PASS · passed=220, failed=0, skipped=0, duration_seconds=29.238, build=PASS, lint_errors=0, lint_warnings=2

backend 전체 시험 뒤 API 비교의 NPZ 중복 해제 제거·shape/finite guard를 보강했고 해당 연구 서비스 42개를 별도로 재검증했다. 전체 1379개와 부분 재검증 42개를 합산하지 않는다. 소스코드 SHA는 **최종 감사 시점에 관찰한 파일**의 해시이며 전체 실행 코드가 실행 전에 서명·동결되었다는 attestation이 아니다. 데이터·모델 설정·학습 규칙의 사전 동결과 구분한다.

전용 연구 화면은 `/forecasting?workspace=seasonal&study=study-d72a4f5b0f952af84e8a`다. `/forecasting` 기본 화면과 `/mlops?workspace=prediction`에는 전용 화면으로 이동하는 링크가 있다. `GET /api/prediction-lab/studies`, `GET /api/prediction-lab/studies/{study_id}`는 개발 loopback에서 공개된 상태·집계만 읽는다. `POST /api/prediction-lab/sessions/{lab_id}/studies/{study_id}/compare`는 memory-only 연구 capability와 최신 report SHA가 일치해야 허용한다. 원문 대비 시계열은 이 로컬 UI에서만 제공하며 이번 Git 산출물에는 넣지 않는다. 브라우저에서 학습·계획 등록·운영 승인을 실행하는 endpoint는 없다.

서버 재시작 후 120개 cohort–horizon API 셀과 629,700개 숫자 값의 저장 행렬 동치를 확인했다. 실제 응답을 사용한 React DOM 검증은 120개 평가 셀과 대표 3개 비교 사례를 확인했다. 이번 검증은 strict 계약·DOM·export 대조이며 **브라우저 픽셀 검증은 수행하지 않았다.** 위 Matplotlib 그림을 UI 화면 검증 증거로 제시하지 않는다.

데이터: [`forecast_study_data.py`](../ocean-ai-platform/backend/app/services/forecast_study_data.py). 연구 순서·상태/API: [`forecast_study.py`](../ocean-ai-platform/backend/app/services/forecast_study.py), [`routes_prediction_lab.py`](../ocean-ai-platform/backend/app/api/routes_prediction_lab.py). 선정·평가: [`forecast_study_evaluation.py`](../ocean-ai-platform/backend/app/services/forecast_study_evaluation.py). NN profile: [`prediction_adapters.py`](../ocean-ai-platform/backend/app/ml/prediction_adapters.py). 계절 연구는 기존 수동 실험실의 기본30 epoch 제한과 구분한 로컬 실행이다.

이 담당 산출물은 본 문서·공개 JSON·CSV 두 개·Matplotlib PNG 두 개다. 생성기는 완료된 status/report/selector envelope·내부 SHA·독립 receipt를 검증한 뒤 허용된 집계 필드만 내보낸다. 원문 행·절대 저장소 경로·NPZ·모델 계수/weights·capability·private stack trace는 공개하지 않는다. 실제 원천/cache/artifact와 전체 실행 notes는 서버 비공개 연구 저장소에 남긴다.

Study: `study-d72a4f5b0f952af84e8a`

Plan SHA: `d72a4f5b0f952af84e8adf0a30e770bf081834f3afe1fcb8f019465ed657168c`

Report record SHA: `7e5b5c90ed1ccd06755016727ca02c279fb9a47edb16ca54eee1381d7f41d600`

Selector record SHA: `4740ce75eb4cff5b5ed1651a9ac75d382eb846fb2aedc943b5e60b03fb116d32`
