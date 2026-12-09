# 44. 실제 예측 모델 학습·평가·선정 보고서

후속 다관측소·사계절 Ridge/LSTM/iTransformer 장기 학습·지평별 비교는 [46번 보고서](46_SEASONAL_FORECAST_STUDY.md)를 따른다. 기존 실행 수치와 분할은 해당 실행의 기록으로 보존한다.

기준일: 2026-12-09. 실제 2026년 7월 보존 관측자료로 3개 업무에 각각 14개 모델 계열·16개 설정 후보, 총 **48개 후보**를 실행했다. 학습·Validation 선정·독립 TEST·시험 배포·재추론·최대 72시간 미래 출력까지 확인했다. 모든 수치는 **원문 숫자 단위**다. 유속·유향의 X/Y는 명시적 개발 수학 변환이며 물리 동/북 U/V가 아니다.

## 실제 입력과 동결 분할

TRAIN `[7/1,7/19)`, VALIDATION `[7/19,7/25)`, TEST `[7/25,8/1)`의 원문 시각을 사용했다. TRAIN cadence와 전처리만 적합하고 모든 지평에 공통인 기준시각을 고정했다. 선정에는 Validation만 사용했다. 이 실험은 7월 말 자료까지 사용하므로 7월 9일 당시 사용 가능했던 모델로 해석하지 않는다.

| 업무 | 실제 원천·관측소·항목 | TRAIN / VALIDATION / TEST origin | TEST target 쌍 |
|---|---|---:|---:|
| 조위 | `GR_OBS_ST / DT_0001 / TIDE_LEVEL_VEGA` | 20,161 / 4,320 / 1,399 | 13,990 |
| 수온 | `GR_OBS_ST / DT_0001 / WATER_TEMP` | 20,161 / 4,320 / 1,399 | 13,990 |
| 유속·유향 조건부 수치 좌표 | `GD_OBS_BU / TW_0069 / CURRENT_SPEED` | 4,034 / 864 / 1,152 | 10,368 |

조위·수온의 지평은 1·10·30분, 1·3·6·12·24·48·72시간이다. 5분 관측인 유동은 1분 지평을 제외한 9종이다. 각 모델은 같은 origin·target·분모로 비교했다.

## Validation 선정과 독립 TEST

| 업무 | Validation 선정 모델 | TEST MAE | TEST RMSE | Persistence 대비 Skill |
|---|---|---:|---:|---:|
| 조위 | Ridge | 41.5195 | 62.3259 | 0.623161 |
| 수온 | Persistence | 0.290169 | 0.504992 | 0 |
| 유속·유향 조건부 수치 좌표 | HistGradientBoosting | 8.40288 | 11.8494 | 0.137553 |

Skill은 `1 − 모델 RMSE / Persistence RMSE`이며 음수는 기준선보다 큰 오차를 뜻한다. 수온은 Persistence가 선정됐다. TEST에서 다른 모델의 오차가 더 작아도 이미 고정한 선정 결과를 바꾸지 않았다.

![독립 TEST의 지평별 실제 RMSE](assets/prediction-lab-20261209-horizon-rmse.png)

선정 모델·Persistence·24시간 Seasonal Naive의 같은 TEST 지평을 대조했다. 수온에서는 선정 모델과 Persistence가 동일하여 선이 겹친다.

## 모델 계열별 TEST MAE

각 계열의 설정 후보는 Validation으로 선택했으며 아래는 그 후보의 TEST MAE다. 전체 설정·지평별 오차와 시간·메모리는 [CSV](44_PREDICTION_MODEL_METRICS.csv), 정확한 JSON 값·해시·라이선스는 [기계 판독 결과](43_MULTIMODEL_PREDICTION_LAB.json)에 보존한다.

| 모델 계열 | 조위 | 수온 | 유동 조건부 X/Y |
|---|---:|---:|---:|
| Persistence | 108.653 | 0.290169 | 9.61515 |
| SeasonalNaive | 79.8998 | 0.393926 | 7.63 |
| MovingAverage | 109.065 | 0.29287 | 9.42783 |
| Harmonic | 12158.1 | 880.911 | 93022.2 |
| Ridge | 41.5195 | 0.268127 | 6.77439 |
| RandomForest | 55.4285 | 0.419549 | 8.80904 |
| HistGradientBoosting | 50.107 | 0.424981 | 8.40288 |
| XGBoost | 53.2135 | 0.418517 | 8.39597 |
| LightGBM | 49.5702 | 0.413398 | 8.51921 |
| LSTM | 80.3101 | 0.430726 | 8.31016 |
| GRU | 79.9248 | 0.424973 | 7.29127 |
| TCN | 77.0556 | 0.39338 | 7.43167 |
| PatchTST | 75.332 | 0.268585 | 8.59529 |
| CNNLSTM | 77.8559 | 0.437015 | 7.92918 |

## 최대·최소 관측값의 오차

각 후보·지평·성분에서 고정 TEST의 실제 최솟값/최댓값이 발생한 첫 목표행을 찾고 그 행의 `예측 − 실제`를 계산해 JSON과 CSV의 `error_at_minimum_actual_components`, `error_at_maximum_actual_components`에 추가했다. 모델을 재학습하거나 TEST를 보고 선정 결과를 바꾸지 않았다. 이는 전체 창의 관측 극값 오차이며, 사건별 고조·저조 시각 정답 대조와 별도다.

## 성능 해석과 미완료 항목

- 수온의 긴 지평에서 R²가 음수이며 유동의 72시간 Skill도 음수다. 짧은 CPU 개발 실험의 결과이며 운영 성능 수용을 충족했다는 근거가 아니다.
- Harmonic 후보는 12개 과거 관측의 국소 주기 회귀를 긴 지평으로 외삽하여 큰 오차를 보였다. 해당 설정을 신뢰할 수 있는 천문조 기준선으로 간주하지 않는다. 원래의 큰 오차를 보존하고 선정하지 않았다. TRAIN 기간의 조화상수 적합·천문조 근거·충분한 관측 길이에 대한 추가 개발이 필요하다.
- 고조/저조 사건별 시각·위험 임계 초과 검출률은 사건 정의·실제 정답/임계 계약이 없어 미평가다. 현재 global maximum 시각 차이는 별도의 설명용 진단이다. 태풍·고조위 등 사건별 성능 수용과 Rolling-origin 검토는 후속 과제다.
- CPU 프로세스 RSS는 모델 실행 직후 측정값이며 모델만의 peak 메모리가 아니다. CUDA 장치가 없어 GPU 성능/메모리를 측정하지 않았다.
- IsolationForest는 세 업무, OneClassSVM은 유동의 4,034 TRAIN origin에서 실제 fitting·저장·재로드·TEST 점수를 확인했다. 조위·수온의 OneClassSVM은 5,000 TRAIN 행 자원 제한으로 차단했다. 독립 이상 정답이 없어 Precision·Recall·F1과 센서 고장 확률은 미평가다.
- Rule·물리 센서·단위·offset·가용시각·점검·RAG가 같은 관측에 연결되지 않아 이 원문 실험의 Evidence Fusion score를 만들지 않았다. 기존 Fusion·승인 gate를 유지한다.
- ARIMA/SARIMAX·TFT·iTransformer와 공간장/물리 융합·고도 이상탐지 중 미구현 후보는 모델 카탈로그의 구체적인 구현·입력 부족 사유를 따른다. 운영 승인은 별도이며 운영 Dataset/Model Registry는 변경하지 않았다.

## 실행·검증 증거

실제 HTTP에서 세 업무 각각 시험 배포 모델을 재로드하여 TEST 예측을 재계산했고, 미래 실측이 없는 목표는 actual/error를 null로 유지했다. 유동은 Challenger 시험 배포·실제 비교·이전 release 복귀와 오래된 release 거부를 확인했다. 서버 재시작 후 기존 세션·artifact·배포·이력의 검증을 재확인한다.

독립 에이전트는 48개 후보의 전체 Validation/TEST 예측·지표와 106개 원문 행 locator를 직접 대조했다. 개발용 실행은 실제 운영 DB·승인·Registry·Final QC 쓰기 0건이다. [구조·역할·프로토콜](43_MULTIMODEL_PREDICTION_LAB.md)을 함께 확인한다.

로컬 실행 증거: `D:/AI_Observation/outputs/prediction-lab-20261209`; 독립 검증: `D:/AI_Observation/outputs/forecast-source-review-20261209/actual-independent-verification.json`. capability 원문·모델 계수·원문 행은 공개 Git 산출물에서 제외한다.
