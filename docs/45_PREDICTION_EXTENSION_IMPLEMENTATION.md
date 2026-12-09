# 45. ARIMA/SARIMAX·TFT·iTransformer 실제 구현·평가

후속 다관측소·사계절 Ridge/LSTM/iTransformer 장기 학습·지평별 비교는 [46번 보고서](46_SEASONAL_FORECAST_STUDY.md)를 따른다. 기존 실행 수치와 분할은 해당 실행의 기록으로 보존한다.

기준일: 2026-12-09. 신규 **4종 모두 실제 공통 Adapter에 연결**하고 조위·수온·유동 원천으로 학습·Validation 선정·독립 TEST·시험 serving을 검증했다. 기존 14종을 포함해 실행 가능한 예측 계열은 **18종**이다. 이번 추가 비교는 업무별 7계열·9설정, 합계 **27개 후보**다. 이전 48개 실험은 보존하며 같은 실험으로 합쳐 순위를 만들지 않는다.

## 역할과 실제 구현

| 담당 | 소유 구현 | 검증 |
|---|---|---|
| A | `statistical_forecasters.py` | 실제 statsmodels MLE·정확한 TRAIN 격자·고정계수 Kalman·JSON 상태·공식 예측 대조 21시험 |
| B | `tft_forecaster.py`, TFT 출처/라이선스 | VSN·GRN/GLU·LSTM encoder/decoder·shared-value causal attention·구조/학습/누수 29시험 |
| C | `itransformer_forecaster.py`, 원저자 vendor | 원본 출력/gradient 대조·실제 변수 토큰·학습/재로드·설정 검증 21시험 |
| 총괄 | 공통 Adapter·학습 API·UI·실제 원천 실행·문서 | 4종 공통 새 프로세스 재추론, 데이터 누수·회귀·실제 API·교차 검증 |

ARIMA/SARIMAX는 TRAIN lag와 TRAIN target의 동일 시각 값을 서로 대조하여 시계열을 복원한다. 미존재 시각은 NaN 격자로 유지하며 압축하지 않는다. 모든 값은 exclusive `train_end` 이전이어야 한다. component별 실제 statsmodels 최우추정 후 계수를 고정하고 각 예측 origin의 과거 창만 Kalman filtering한다. 이는 전체 역사 prefix 상태가 아닌 **window-initialized 상태**다. 여러 origin은 공통 Kalman gain과 transition matrix power로 직접 예측하며 공식 `filter(...).forecast(...)`와 수치 대조한다. 예측 중 재적합·미래 실측·검증되지 않은 외생변수는 없다.

SARIMAX는 외생변수 없는 계절형이다. 사전 고정 설정 ARIMA `(2,0,1)`, SARIMAX `(1,0,1)×(1,0,0,12)`, maxiter60이다. 12는 **native 관측 단계의 공학적 계절 후보**이며 조석 주기나 일주기로 주장하지 않는다. 계절 상태 수·TRAIN 격자·예측 작업량을 제한하고 초과 시 명시 거절한다. 미수렴은 실제 경고와 함께 보존하고 UI에 표시한다.

TFT는 Google Research 원저자 commit `5b09c22d73a9d35eb6c5d2a99b95677a45053466`과 원논문을 근거로 한 **Apache-2.0 PyTorch adaptation**이다. TensorFlow 원본을 그대로 실행했다는 의미가 아니다. 개별 변수 선택·gate·정적 context enrichment·LSTM·해석 가능한 temporal causal attention을 구현했다. 알려진 미래 입력은 상대 native 시간·관측 단계·선택 지평 간격뿐이며 미래 실측·미승인 기상·절대 달력 입력은 없다. 원논문 대비 **MSE point head**, **sparse selected-horizon token**, 실제 정적 속성 부재의 **zero context** 편차를 artifact에 기록한다. 분위수 예측·원논문 benchmark 재현을 주장하지 않는다.

iTransformer는 원저자 commit `c2426e68ca13f74aaec08045c5c724d8ad328124`의 MIT 코드에서 핵심 클래스를 보존했다. 원본 파일·원본/이식 SHA·필수 클래스 추출·수정 내역을 vendor provenance에 남겼다. PyTorch2.12 입력 gradient 호환을 위해 정규화의 in-place 나눗셈 한 줄을 동일 수식의 out-of-place 연산으로 바꿨고 원본 forward·parameter/input gradient와 대조했다. 변수 축 Attention과 시간축 embedding을 실제 수행한다. D=1이면 token 하나이므로 다변량·공간관계 분석 효과가 없다. 선택한 실제 시간 지평의 출력 슬롯으로 학습하며 연속 native step 출력으로 오인하지 않는다.

## 실제 데이터·분할·환경

이전과 같은 `GR_OBS_ST/DT_0001/TIDE_LEVEL_VEGA`, `GR_OBS_ST/DT_0001/WATER_TEMP`, `GD_OBS_BU/TW_0069/CURRENT_SPEED+CURRENT_DIRECT`를 사용했다. TRAIN `[7/1,7/19)`, VALIDATION `[7/19,7/25)`, TEST `[7/25,8/1)`이며 **lookback24**다. 이전 보고서44의 lookback12와 다른 실행이므로 점수를 그대로 합쳐 순위를 만들지 않는다. 조위·수온 10지평, 5분 관측 유동 9지평에서 최대72시간을 동일 origin·target 집합으로 평가했다. 정확한 membership·분할 제외·SHA는 JSON에 있다.

Ridge alpha0.1/1/10, 신경망 hidden16·3epoch·batch256·4heads·seed20261209를 TEST 확인 전에 고정했다. 실제 CPU 실행이며 GPU 장치는 없다. 전처리·계수는 TRAIN에서만, early stopping·모델 선정은 VALIDATION에서만 수행했다. TEST로 재선정하지 않았다. 라이브러리 추가 없이 기존 pinned statsmodels0.15.0·PyTorch2.12.0+cpu를 사용한다.

단위·배율·기준면·시간대·물리 센서/QC 의미 승인은 이번 실행으로 확정되지 않는다. 아래 오차는 **원문 숫자 단위**다. 유동 X/Y는 명시적 조건부 수치 변환이며 물리 동/북 U/V나 HF 공간장이 아니다. 7월 말 자료로 학습했으므로 7월9일 당시 사용 가능했던 모델로 해석하지 않는다.

## VALIDATION 선정과 독립 TEST

| 업무 | Validation 선정 | Validation MAE | TEST MAE | TEST RMSE | TEST Skill |
|---|---|---:|---:|---:|---:|
| 조위 | Ridge | 32.0764 | 41.7793 | 62.269 | 0.62412 |
| 수온 | ARIMA | 0.127974 | 0.471571 | 0.682686 | -0.346319 |
| 유속·유향 조건부 수치 X/Y | Ridge | 7.66574 | 6.54625 | 9.27906 | 0.324632 |

Skill은 `1−RMSE/동일 TEST Persistence RMSE`이며 음수는 기준선보다 낮은 성능이다. 수온의 ARIMA는 Validation으로 선정되었지만 TEST에서 Persistence보다 나빴다. 이 결과로 같은 TEST의 Champion을 교체하지 않았다. 일부 신규 모델의 실행 성공은 성능 개선 또는 운영 수용을 뜻하지 않는다.

| 업무 | 계열(계열 내 설정도 Validation 선정) | Validation MAE | TEST MAE | TEST RMSE | TEST Skill | MLE 수렴 |
|---|---|---:|---:|---:|---:|---|
| 조위 | Persistence | 132.484 | 108.637 | 165.662 | 0 | 해당 없음 |
| 조위 | SeasonalNaive | 92.4552 | 79.9375 | 97.7833 | 0.409742 | 해당 없음 |
| 조위 | Ridge | 32.0764 | 41.7793 | 62.269 | 0.62412 | 해당 없음 |
| 조위 | ARIMA | 132.484 | 108.637 | 165.662 | 8.74629e-07 | True |
| 조위 | SARIMAX | 922.692 | 668.29 | 1161.76 | -6.01285 | True |
| 조위 | TFT | 87.2726 | 85.344 | 113.045 | 0.317618 | 해당 없음 |
| 조위 | iTransformer | 110.036 | 75.572 | 135.194 | 0.183917 | 해당 없음 |
| 수온 | Persistence | 0.169321 | 0.291935 | 0.507076 | 0 | 해당 없음 |
| 수온 | SeasonalNaive | 0.211859 | 0.39335 | 0.544288 | -0.0733846 | 해당 없음 |
| 수온 | Ridge | 0.218631 | 0.269411 | 0.441905 | 0.128523 | 해당 없음 |
| 수온 | ARIMA | 0.127974 | 0.471571 | 0.682686 | -0.346319 | True |
| 수온 | SARIMAX | 1.49112 | 2.92654 | 7.81539 | -14.4127 | True |
| 수온 | TFT | 0.436286 | 0.741331 | 0.848088 | -0.672507 | 해당 없음 |
| 수온 | iTransformer | 0.241967 | 0.26499 | 0.441215 | 0.129883 | 해당 없음 |
| 유속·유향 조건부 수치 X/Y | Persistence | 14.2229 | 9.61515 | 13.7393 | 0 | 해당 없음 |
| 유속·유향 조건부 수치 X/Y | SeasonalNaive | 12.1901 | 7.63 | 10.5649 | 0.231043 | 해당 없음 |
| 유속·유향 조건부 수치 X/Y | Ridge | 7.66574 | 6.54625 | 9.27906 | 0.324632 | 해당 없음 |
| 유속·유향 조건부 수치 X/Y | ARIMA | 11.9725 | 9.82572 | 13.9047 | -0.0120381 | True |
| 유속·유향 조건부 수치 X/Y | SARIMAX | 11.8709 | 9.78047 | 13.8714 | -0.00961395 | True |
| 유속·유향 조건부 수치 X/Y | TFT | 11.6412 | 9.67548 | 13.0236 | 0.0520916 | 해당 없음 |
| 유속·유향 조건부 수치 X/Y | iTransformer | 12.9712 | 8.41405 | 12.135 | 0.116766 | 해당 없음 |

전체 27설정·261개 후보/지평 행은 [CSV](45_PREDICTION_EXTENSION_METRICS.csv), 모델별 구조·환경·분할·해시는 [JSON](45_PREDICTION_EXTENSION_RESULTS.json)에 보존한다. 극값·전역 최대시각 진단과 사건별 임계 평가의 구분은 기존44와 같다. 태풍·고조위 정답과 승인 임계가 없어 사건 성능은 미평가다. 3epoch는 실행 검증 예산이며 모델 최적화 완료 근거가 아니다.

## UI·API와 연동

`/forecasting`, `/mlops?workspace=prediction`의 공통 화면에서 신규4종+Persistence/SeasonalNaive/Ridge를 함께 선택한다. 서버 가용성에 따라 체크 활성화하며 파라미터·CPU·Epoch·실제 진행/Loss·Validation 순위·TEST 지평별 오차·원문 비교·시험 배포·Rollback·보존 이력을 제공한다. 원천 변경 시 실행 모델·추가설정·장치·Epoch는 유지하고 자료 기간/분할은 새 원천 기준으로 다시 적용한다. 중단 worker가 있는 이력도 다른 정상 결과와 함께 표시한다.

기존 [43 API](43_MULTIMODEL_PREDICTION_LAB.md#api와-실행-순서)의 endpoint/응답 schema를 유지한다. `model_ids` 허용 계열 상한만14→18로 확대했다. 통계 설정은 order/seasonal_order/trend/maxiter/enforce_stationarity/enforce_invertibility, TFT는 n_heads/dropout/static_dimensions, iTransformer는 n_heads/n_layers/d_ff/dropout/activation과 공통 신경망 훈련 설정을 검증한다. 알 수 없는 키를 무시하지 않고 거절한다. source metadata가 없는 static_dimensions>0 설정은 실행할 수 없다.

## 검증·미완료

- 전체 backend: **1 failed, 1281 passed, 1 skipped, 35 warnings in 457.31s (0:07:37)**. 기존 release 폴더 교체에서 Windows WinError5 한 건이 발생했다. 소스 변경 없이 해당 배포 모듈 전체를 재실행해 **20 passed in 7.71s**를 확인했다. 최초 실패 로그도 보존한다. 전체 frontend: **211 passed**, TypeScript/Vite build PASS, lint0 errors·기존2 warnings.
- 독립 에이전트가 27개 후보의 전체 VAL/TEST 재추론·지표·시간 membership·scaler·원문 locator106개·최대72시간 미래 출력과 통계 모델의 공식 예측을 대조했다. 검사 개수는 정확도나 dataset 개수가 아니다.
- TFT 원저자 adaptation과 iTransformer 원본 대조를 구분한다. 저장 후 새 프로세스 재추론, 신규4종 각각 실제 HTTP 배포·TEST 재추론·미래 출력, 원래 release 복귀·stale 거부와 기존 운영 gate의 격리를 검증했다. 서버 재시작 후 세 업무의 모델·배포·실측 비교·미래 출력이 그대로 유지됐다.
- 운영 Dataset/Model Registry·FinalQC는 변경하지 않는다. 단위/시각/센서 사실·승인 수용 기준·이상 정답·물리/공간 입력이 없는 GNN/ConvLSTM/물리 융합·고도 이상탐지 등은 여전히 미완료다.

실행 증거: `D:/AI_Observation/outputs/prediction-lab-extension-20261209`. 원문 행·모델 계수·세션 capability는 공개 Git에 포함하지 않는다. 브라우저 화면 캡처가 창 재선택 후에도 두 차례 `window capture timed out: timed out waiting on channel`로 실패하여 픽셀 대조는 미완료다. 실제 API·211개 frontend 시험·실제 응답 기반 React DOM 검증과 구분한다.

## 변경 파일

- Backend: `prediction_adapters.py`, `statistical_forecasters.py`, `tft_forecaster.py`, `itransformer_forecaster.py`, vendor/tft·vendor/itransformer, lab service/router.
- UI: `PredictionLabWorkspace.tsx`, `data/predictionLab.ts`.
- 시험: statistical/TFT/iTransformer/shared extension lifecycle와 기존 adapter·frontend 계약/UI 회귀.
- 문서: 43 구조/계약 현행화, 본45 보고서·JSON·CSV, README/current_status.
