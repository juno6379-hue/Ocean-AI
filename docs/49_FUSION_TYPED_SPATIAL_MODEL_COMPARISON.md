# 49. 다변량·통합·방향·벡터·관측소 그래프 비교

요청·설계 기준일: 2026-12-09. 다변량과 다중 관측소 통합 학습, 방향·벡터·공간 모델을 실제 원천으로 비교하고 입력 차단을 보완하며, 총괄이 최종 검증·문서화·GitHub 반영을 수행한다. 이 문서는 설계·구현·실제 실행·운영 승인을 각각 구분하고 실행 증빙이 확보될 때 결과를 추가한다.

## 최종 결과 — 2026-12-10 KST

**정해진 5개 실제 데이터셋의 660설정 학습·평가와 1,260개 저장 모델의 fresh reload/replay를 완료했다.** 대상은 3개 코드의 수온·염분·유속·유향·유속/유향 벡터이며 다변량/단변량, LOCAL/POOLED, 그래프/NoGraph를 같은 입력·목표 모집단에서 비교했다. 이는 전체 218항목·2,127채널의 학습 완료나 운영 최적 모델 확정을 뜻하지 않는다. 기존 전체 항목·장기 조위 작업은 별도로 계속한다.

실제 분할은 TRAIN 2024년 12개월 1,267 origin, Validation 2025년 12개월 1,314 origin, TEST 2026년 1~6월 624 origin이다. 세 관측소의 공통 모집단과 1/6/24시간 목표를 고정했다. 모델마다 같은 TEST이며 적합/선정에는 TEST를 쓰지 않았다. 다만 기존 개발 실험과 원천·기간이 중복돼 프로젝트 전체에서 처음 보는 blind TEST로 부르지 않는다.

아래는 **세 seed 평균 Validation MAE로 선정한 전체 관측소 Macro 그룹**의 결과다. 표는 TEST 성적으로 재선정한 순위가 아니며 관측소별 선정 결과는 화면/집계 JSON에서 따로 확인한다. RMSE는 고정 seed별·관측소별 RMSE의 동등 가중 평균이다. 서로 다른 항목·자료형의 숫자 크기로 모델의 우열을 비교하지 않는다.

| 대상 | 예측시간 | Validation 선정 그룹 | VAL MAE | TEST Macro RMSE | Persistence 대비 Skill | RMSE 개선폭 7일 블록 95% 구간 |
|---|---:|---|---:|---:|---:|---|
| 수온 | 1h | Ridge · POOLED · 단변량 · α0.1 | 0.167720 | 0.170256 | 0.0206 | [-0.000427, 0.007694] |
| 수온 | 6h | Ridge · LOCAL · 단변량 · α1.0 | 0.425200 | 0.393665 | 0.0951 | [0.013733, 0.070782] |
| 수온 | 24h | TemporalGRU · POOLED · 단변량 | 0.592196 | 0.564110 | 0.0122 | [0.002830, 0.010832] |
| 염분 | 1h | Persistence · LOCAL · 다변량 | 0.513445 | 0.169215 | 0.0000 | [0.000000, 0.000000] |
| 염분 | 6h | iTransformer · LOCAL · 단변량 | 0.737796 | 0.473482 | -0.1415 | [-0.089862, -0.031980] |
| 염분 | 24h | iTransformer · POOLED · 단변량 | 0.918084 | 0.836382 | -0.0334 | [-0.064828, -0.002539] |
| 유속 | 1h | Ridge · LOCAL · 단변량 · α0.1 | 4.600249 | 5.949291 | 0.3208 | [2.480332, 3.242441] |
| 유속 | 6h | iTransformer · LOCAL · 다변량 | 8.143179 | 9.626286 | 0.3957 | [4.854079, 7.671837] |
| 유속 | 24h | TemporalGRU · LOCAL · 단변량 | 8.632575 | 10.195290 | 0.2260 | [2.609391, 3.322888] |
| 유향 | 1h | HistGradientBoosting · POOLED · 다변량 | 16.383933 | 30.451182 | 0.2747 | [9.437397, 13.726939] |
| 유향 | 6h | HistGradientBoosting · LOCAL · 다변량 | 33.741585 | 50.709384 | 0.5561 | [57.222503, 69.771100] |
| 유향 | 24h | LSTM · LOCAL · 다변량 | 40.731315 | 59.713143 | 0.0981 | [4.635906, 8.642491] |
| 유속·유향 벡터 | 1h | Ridge · LOCAL · 단변량 · α10.0 | 5.635639 | 7.159890 | 0.3662 | [3.738449, 4.636161] |
| 유속·유향 벡터 | 6h | Ridge · LOCAL · 단변량 · α10.0 | 11.120444 | 12.522794 | 0.6765 | [22.593961, 29.567911] |
| 유속·유향 벡터 | 24h | TemporalGRU · LOCAL · 단변량 | 12.111979 | 13.667254 | 0.2192 | [3.346994, 4.382252] |

수온 1h의 개선 구간은 0을 포함해 차이가 뚜렷하지 않다. **염분 6h·24h의 선정 iTransformer는 현재 TEST에서 Persistence보다 나빴다.** 이를 숨기거나 TEST를 보고 선정 모델을 바꾸지 않고 운영 추천 보류 근거로 남긴다. 염분 1h Persistence는 기준선과 같은 예측이다. 나머지 11개 선정 그룹은 이 고정 TEST의 점별 구간에서 양의 개선 근거를 보였지만 운영 수용 기준 통과·연중 일반화를 뜻하지 않는다. 유향 24h RMSE 약59.7°처럼 상대 개선과 절대 오차의 업무 적합성도 별도 판단한다.

Persistence는 마지막 목표값을 복사하므로 UNI/MULTI·LOCAL/POOLED 변형에서 공변량을 학습하지 않는다. 같은 예측의 동점 그룹이 선정될 수 있으며 `MULTIVARIATE` 표기를 다변량 효과로 해석하지 않는다. 수온·염분·속도는 미승인 원문 수치 척도, 유향 오차는 wrapped degree, 벡터 오차는 명시한 수치 X/Y의 Euclidean norm이다.

신뢰도 보강은 3개 고정 학습 seed, 월·계절·관측소·예측시간별 전체 지표, 같은 origin/노드를 함께 재표집한 3/7/14일 블록 2,000회 점별95% 구간, TEST 전 사전등록한16개 직접 대조, 관측소 제외 Ridge15fold·90적합으로 수행했다. TEST의 DJF는 1~2월, MAM은 3~5월, JJA는 6월만 포함하며 SON은 없다. 사계절 TEST나 극한사건별 독립 정답 평가로 확대하지 않는다.

독립 검증자는 660설정의 1,260개 실제 artifact를 새로 로드하고 VAL/TEST 2,520회 예측을 재생했다. 30,227,405개 검사에서 저장 예측과 재생 예측 차이0, scaler 차이0, 지표 최대차2.85e-14였다. 관측소 제외90 Ridge JSON 모델은 별도 계수 연산으로 재생해 차이0이었다. 총괄은 별도 표준수학 연산으로 선정15그룹·345,870개 origin/seed/node 오차를 재산출해105개 수치 비교의 최대차2.49e-14를 확인했다. 같은 adapter의 fresh loader를 검증했으며 모든 신경망 자체를 독립 구현했다는 뜻은 아니다.

원Parquet 30개 파일의 선택된 5,423,391행을 별도 집계 알고리즘으로 확인했다. TRAIN/VAL 51,390 node-hour와 TEST 12,696 node-hour, 총64,086 node-hour×11 feature의 최대차는4.55e-13이었다. 2026-01-01 00시 경계는 2025-12월 파일의 직전 완료 hour를 포함하며 TEST 개봉 후에만 최종 검증했다. 원천 전체 항목이나 전체 legacy 원문까지 이 범위를 확대하지 않는다.

모델별 저장 점수·하이퍼파라미터·실제 Epoch·정지 사유·실행시간, 단/다변량·통합·Graph 직접 대조와 신뢰구간은 아래 공개 집계의 manifest/SHA를 따른다. 신경망 artifact660개 중120개는 MAX300 상한에 도달했고 `sufficiently_trained=false`를 유지했다(수온46·염분20·유속24·유향6·벡터24). 나머지600개 artifact는 비신경망이다. 이 신경망 artifact660개와 전체 후보설정660개는 서로 다른 집계 단위다. 과거 입력8코드 복구는 실제 준비까지이며 새모델 학습 완료로 세지 않는다.

### 다변량·통합·그래프 직접 대조의 해석

사전 고정한 대조의 전체 관측소 Macro·7일 블록 결과를 개선/악화/차이 불명확 순으로 센 요약이다. **Ridge 다변량 대조와 통합 대조는 각각 alpha3×scope 또는 input2×지평3=18개**, GraphMix↔NoGraph는 두 backbone×input2×지평3=12개다. 같은 자료의 반복 대조이므로 아래 개수를 독립 실험 수나 유의확률로 해석하지 않는다. 점별 구간이며 다중비교 오류율 통제는 하지 않았다.

| 대상 | Ridge 다변량 vs 단변량 (개선/악화/불명확) | Ridge POOLED vs LOCAL | GraphMix vs matching NoGraph |
|---|---|---|---|
| 수온 | 0 / 14 / 4 | 12 / 0 / 6 | 0 / 10 / 2 |
| 염분 | 0 / 18 / 0 | 8 / 3 / 7 | 4 / 3 / 5 |
| 유속 | 0 / 18 / 0 | 1 / 11 / 6 | 6 / 0 / 6 |
| 유향 | 6 / 0 / 12 | 5 / 5 / 8 | 4 / 1 / 7 |
| 유속·유향 벡터 | 1 / 8 / 9 | 3 / 6 / 9 | 7 / 0 / 5 |

이 고정 설정에서 염분·유속 Ridge의 다변량 입력은 18대조 모두 악화 구간이었다. 수온의 pooling은 개선 근거가 많았지만 그래프 블록은 악화 근거가 많았다. 유속·벡터의 일부 graph 대조는 개선했다. 따라서 단순히 다변량/공간 모델이 더 복잡하다는 이유로 운영 후보로 올리지 않는다. GraphMix 제거 시 self projection과 파라미터 수도 달라 순수 이웃 연결 효과로 단정하지 않는다. 이 결과를 보고 같은 TEST에서 alpha·입력·모델을 다시 고르지 않는다.

## 역할과 기존 실행 보존

| 담당 | 소유 범위 | 검증 목표 |
|---|---|---|
| 자료 에이전트 A | `fusion_dataset.py`, 준비 CLI·자료 시험 | 정확한 원천/코드/수심의 공통 시각, 방향·속도 결합, 좌표 근거, 준비조건 전수 분류와 실제 패킷 |
| 실행 에이전트 B | `fusion_benchmark.py`, 실행 CLI·실행 시험 | LOCAL/POOLED·단/다변량·여러 seed, TRAIN-only 적합, Validation 선정 동결 후 TEST, 모델·예측·해시·재개 |
| 모델·검증 에이전트 C | `app/ml/fusion/`·모델 시험·교차 검토 | 순환각·벡터 평가, 실제 좌표 그래프와 GNN/STGCN·NoGraph 대조, 저장/재로드·gradient·누출 검증 |
| 총괄 | 불확실성 분석, API/UI, 통합 검증·문서·Git | 실제 입력·예측/지표/신뢰구간 재현, 운영 격리·회귀, 검증된 산출물만 공개 |

[47번 장기 조위](47_ALL_STATION_LONG_TERM_FORECAST.md)와 [48번 전체 항목 단변량](48_ALL_OBSERVATION_MODEL_SEARCH.md)의 학습 worker·동결 수치 코드를 보존한다. 신규 모델은 기존 `app/ml/*.py`를 변경하지 않고 별도 하위 package에 구현한다. 개발 중 자동 Git writer의 충돌을 방지하기 위해 게시 observer만 인계했으며 학습 프로세스는 계속 실행한다. 인계·재개는 repo 밖 실행 영수증으로 추적한다.

## 입력과 공정 비교

새 단기 트랙의 요청 TRAIN은 `[2023-01-01,2025-01-01)`, Validation은 2025년, TEST는 `[2026-01-01,2026-07-01)`이다. 실제 TRAIN 유효월 최소 12개, Validation 12개월·TEST 6개월을 요구하고 실제 확보 기간·공통 창 수를 따로 기록한다. 이는 47번의 10년 이상·7/14/30일 트랙과 별도다. 짧은 원천을 10년 학습으로 표시하지 않는다.

입력은 완료된 native 시간 빈으로 집계하고 초기 비교는 24시간 Lookback, 정확한 1/6/24h 목표, 6시간 origin 간격을 사용한다. 결측 보간 없이 TRAIN 원문 cadence와 고정 coverage 정책을 적용한다. 최대 공변량 집합에 대한 공통 mask를 고정하여 LOCAL/POOLED, UNIVARIATE/MULTIVARIATE와 그래프 유무가 같은 origin/target/정답에서 비교되게 한다. 미래 이웃 관측값을 입력으로 사용하지 않는다.

패킷은 `x[origin,node,lookback,feature]`, `y[origin,node,horizon,target_component]`와 원문 origin/target, pair ID, source·station·grain·단위/clock 근거·파일/행 계보·좌표 근거를 보존한다. TEST 성능을 보기 전에 원천 SHA·공통 mask 알고리즘·분할·지평을 동결한다. TRAIN/VAL만 먼저 물질화하고 모든 후보 종료·Validation selector SHA 확인 후 TEST를 처음 조회하여 같은 고정 알고리즘으로 membership을 한 번 만든다. TEST 가용성 확인과 TEST 값/성능 사용은 구분한다.

## 자료형과 모델의 의미

- SCALAR: 수온·염분·조위 등 정확한 원천 수치와 기압·풍속·풍향 등의 과거 공변량. 수치 단위·배율이 미승인이면 원문 숫자 척도의 개발 비교로 유지한다.
- CIRCULAR: 방향을 `[sin(theta),cos(theta)]`로 표현한다. 각도 hour mean은 순환 평균을 쓰고 오차는 `[-180,180)` wrapped degree로 계산한다. 방향에 일반 선형 R²를 적용하지 않는다.
- VECTOR: 같은 원천 시각의 속도·방향에 명시한 `[speed*sin(theta),speed*cos(theta)]`를 적용한 조건부 숫자 성분이다. 원천의 degrees 참조 근거와 현재 채널에 대한 해석 가정을 함께 기록한다. 진북/자북·from/to·실제 동/북 성분 승인으로 확대하지 않는다. signed 성분 편향, 평균 오차 norm, 편향 벡터 norm을 구분한다.
- GRAPH: 실제 코드와 대응하는 보유 좌표로 고정 kNN/거리 가중 그래프를 만들고 TemporalGNN/STGCN과 동일 temporal 구조의 NoGraph를 대조한다. 지점 네트워크 예측이며 해수의 수로 연결·해저지형 또는 연속 공간장의 물리 모형으로 해석하지 않는다.

실제 격자/geometry가 없는 자료를 임의의 ConvLSTM 격자로 재배열하지 않는다. 그 범위는 구체적인 원천·구현 차단 사유로 남긴다. 관측소 코드의 단순 개수를 물리적으로 독립된 센서 수로 해석하지 않는다.

## 학습·선정·신뢰도

초기 실행은 사전 고정한 3개 seed `20261209/20261210/20261211`을 사용한다. 신경망은 CPU 1스레드, 최소 30·최대 300 Epoch·Validation patience 20으로 비교하고 실제 epoch/best/정지 이유를 저장한다. 상한 도달은 수렴 미확인이다. 전처리·scaler는 TRAIN만 사용한다. 후보 group의3개 고정seed 평균 **Validation MAE**(scalar 절대오차·circular wrapped-degree 절대오차·vector Euclidean 오차norm)로 선정하며 가장 좋은 TEST seed를 고르지 않는다. 선택을 동결한 뒤 사전에 정한 후보 모두를 TEST에서 평가한다.

`fusion_reliability.py`는 모델과 Persistence를 **같은 origin 블록으로 함께 재표집**하고 블록 안의 모든 관측소와 고정 seed를 유지한다. 주 분석은 7일 native 달력 블록, 민감도 분석은 3/14일, 2,000회·seed 20261209·점별 95% percentile 구간이다. 최소 비어 있지 않은 블록 8개를 요구한다. 공백을 시간순으로 압축하지 않는다. 기본 통계는 동일 관측소 코드 가중 Macro RMSE와 고정 학습 seed의 평균이며, 평균 예측 ensemble의 RMSE와 구분한다. Micro와 관측소별 성능도 함께 제공한다.

시간 의존을 고려한 블록 재표집은 [scores 공식 구현 설명](https://scores.readthedocs.io/en/stable/tutorials/Block_Bootstrapping.html)과 [Gilleland의 예보 비교 연구](https://doi.org/10.1175/JTECH-D-20-0069.1)를 참고했다. 3/7/14일 선택은 이 실험의 고정 공학 정책이며 의존 구조 전체를 보장하는 정답값이 아니다. 현재 구간·고정 모델에 조건부인 **점별 신뢰구간**이고 다중 비교 전체의 오류율 통제나 예측의 정답 확률을 주장하지 않는다. 후보 전체의 구간은 탐색적 비교이며 이를 사용해 같은 TEST에서 모델을 재선정하지 않는다.

모델별·관측소별·목표 월/계절별·예측시간별 MAE/RMSE/Bias/Skill과 seed 간 변동을 제공한다. 원형각·벡터의 지표 정의를 분리한다. 세 seed의 표준편차는 관측된 학습 변동이며 전체 seed 모집단의 잘 보정된 불확실성 구간으로 확대하지 않는다. TEST 1~6월이 연중·극한사건·미관측 관측소 성능 전체를 대표한다고 표시하지 않는다.

## 입력 차단 보완 원칙

자료층은 기존 차단을 원천 탐색/연결 미완료, 기간·유효월 부족, 관측항목 의미·변환 근거 부족, 지원 자료형, 공통 origin 부족으로 구분한다. 현대 Parquet이 존재하는데 장기 조위 reader에 연결되지 않은 코드를 전역 자료 부재로 분류하지 않는다. 단변량 10년을 만족하는 코드와 기상 결합까지 만족하는 코드를 분리하고, 별도 프로토콜의 준비 완료를 이전 동결 실험의 완료로 소급 변경하지 않는다. 데이터를 생성하거나 기간을 늘려 부족 조건을 통과시키지 않는다.

## 실제 실행·검증 결과

기계 판독 기준은 [실행 집계](49_FUSION_MODEL_PROGRESS.json)이며 CSV 파일·행 수·SHA는 그 manifest를 따른다. 독립 검증이 끝나지 않은 TEST 점수는 게시하지 않는다. 원문 행·가중치·개인 환경·capability는 Git에 포함하지 않는다.

### 실제 입력과 보완

새 주 비교는 `GD_OBS_BU`의 정확한 코드 `TW_0075/TW_0089/TW_0090`을 사용한다. 수온·염분·유속의 세 SCALAR, 유향 CIRCULAR, 속도×방향 VECTOR의 **5개 실제 데이터셋**이다. 7개 native 항목에서 scalar5·각도 sin/cos4·동시 유속/유향 벡터2를 구성한11개 공통 입력 feature를 사용하며 각 TRAIN **1,267 origin**, Validation **1,314 origin**이다. 요청 TRAIN은 2023~2024년이지만 공동 자료의 실제 유효 TRAIN월은 **2024년 12개월**이다. 2023년을 실제 학습 자료로 세지 않는다. 목표별 입력 순서를 바꾸되 같은 native pair population을 사용한다. 초기3코드 조합은 2024년1월 공동 coverage 실패로 학습 전에 차단했고 이력을 보존했다.

| 입력조건 재대조 범위 | 개수 | 해석 |
|---|---:|---|
| 기존 10년 다변량 입력 준비 | 17 | 이전 동결 장기 실험을 계속하며 새 결과와 혼합하지 않음 |
| 10년 이상 조위 단독 입력 복구 | 8 | 별도 단일 노드 TRAIN/VAL 준비; 새 TEST·모델 학습 전 |
| 현대 수치 조위 보유·10년 기간 증명 미충족 | 32 | 짧은 자료를 10년으로 확대하지 않음 |
| 수치 조위 보유·legacy bridge 검토 필요 | 7 | 코드/센서/단위/기준면 연결 확인 필요 |
| 다른 관측항목만 현대 목록에서 발견 | 44 | 해당 항목의 별도 비교 가능성을 검토; 조위로 대체하지 않음 |
| 현재 정산한 현대 목록과 동일 코드 없음 | 217 | 조사한 manifest 목록 범위의 부재이며 전체 원천 부재 주장이 아님 |

합계325개 entity다. 새217과 이전 `SOURCE_NOT_FOUND`217은 **다른 집합**이다. 이전217 중204개는 현재도 동일 코드가 없고6개는 수치 조위·7개는 타 항목이 발견됐다. 기존 coverage46 중32개는 현대 조위,13개는 현대 목록에 없고1개는 타 항목이다. 원래 gate 상태는 소급 수정하지 않았다. 넓은 후보 설계168그룹(다변량 메타데이터 후보91·단변량만23·3노드 미달54)은 **준비/학습 결과가 아니다**.

복구8코드는 `DT_0006/DT_0010/DT_0019/DT_0025/DT_0027/DT_0034/DT_0035/DT_0067`이다. 실제 학습 정답월129~155개월, TRAIN합계28,303·VAL1,685 origin이며 168h 입력·7/14/30일 목표를 준비했다. 연간112개 cache와 전체 창·정답·membership을 독립 검증했고2017년 경계를 넘는8개 trailing float값을 제외했다. 이는 기존17노드 기상 결합 실험의 통과나 새8모델의 학습 완료가 아니다.

### 실제 모델 구성과 학습·선정 미사용 노드 대조

주 비교는 Persistence·Ridge(alpha0.1/1/10)·HistGradientBoosting·LSTM·GRU·iTransformer·TemporalGRU(NoGraph)·TemporalCNN_NoGraph·TemporalGNN·STGCN의 **10계열,44그룹×3seed=132설정/항목**, 총660설정이다. LOCAL은3개의 독립 artifact, POOLED는1개의 artifact를 적합하여 전체 성공시 총1,260개 저장 모델이다. 그래프 계열의 LOCAL은 적용 대상이 아니며 실패/생략으로 숨기지 않고 `not_applicable`에 남긴다.

새 TemporalGNN/STGCN은 PyTorch로 별도 작성한 공학 변형이다. STGCN은 원저자의 Chebyshev STGCN을 그대로 수치 재현했다는 주장이 아니며 temporal-graph-temporal 두 블록과1차 거리 message mixing을 사용한다. matching NoGraph를 통해 같은 temporal backbone에 GraphMix 블록을 포함한 모델 차이를 대조한다. GraphMix에는 이웃 메시지뿐 아니라 self-linear projection도 있으므로 블록 전체를 제거한 대조군은 총 파라미터 수가 다르다. 순수 spatial-edge만의 인과효과나 완전히 capacity를 맞춘 대조로 해석하지 않는다. [원 논문](https://www.ijcai.org/proceedings/2018/0505.pdf), [원저자 구현과 BSD-2-Clause](https://github.com/VeritasYin/STGCN_IJCAI-18), PyTorch BSD-3-Clause를 출처에 기록했고 원저자 소스를 복사하지 않았다. ConvLSTM은 검증된 정규 격자 입력이 없어 차단 상태다.

POOLED LSTM/GRU/iTransformer는 관측소 sample을 합쳐 적합한다. 이 자체가 관측소 간 공간 attention/message passing은 아니며 실제 노드 축 공간 결합은 TemporalGNN/STGCN이 수행한다. 방향 단변량은 한 원각도의sin/cos2성분이고 iTransformer의 두 feature token을 독립된 두 원관측항목으로 세지 않는다.

실제 재현 환경은 **Python3.14.2 / NumPy2.4.6 / scikit-learn1.8.0 / PyTorch2.12.0 / DuckDB1.5.6**·CPU1스레드/후보다. 환경·25개 소스 파일의 SHA를 fit 전 동결했다. 공통 protocol·개별 alpha·seed·신경망 실제 Epoch/best/정지 이유/시간은 모델 영수증에 저장하며300상한 도달을 수렴 완료로 바꾸지 않는다.

추가 **15 leave-one-station-out fold·90 Ridge 적합**을 주 TEST 개봉 전에 마쳤다. 매 fold에서 한 코드의 TRAIN/VAL은 적합·스케일링·모델 선정에 전달하지 않고 나머지2코드의 TRAIN과VAL만 쓴다. UNI/MULTI×alpha3을 나머지 관측소 VAL로 지평별 선정한다. TEST에서는 제외 관측소의 과거 입력만 받아 예측한다. 이는 Ridge의 unseen-from-fit/selection 성능이며 그래프의 unseen-node 일반화 성능으로 해석하지 않는다. 결정론적 Ridge에 가짜3seed 변동을 만들지 않는다. 15fold는3개 코드의 반복분할이며15개의 독립 관측소가 아니다. 공통 모집단은 전체 노드·공변량의 가용성 mask를 그대로 유지하므로 완전히 알려지지 않은 지리 위치나 새 자료 구축 절차의 외삽 성능으로 확대하지 않는다.

### 통합·독립 검증

- 원천 준비: 5개 TRAIN/VAL의 입력·정답·seasonal·시각·좌표를10,546,155개 검사로 검증했다. 초기 Parquet4파일·원문756행 표본 검사에 이어, 실제 TRAIN/VAL의 **원Parquet24개303,340,415B·전체69,583,956행 중 해당3코드/7항목4,348,554행**을 독립 재집계했다. 원문 clock 중복·finite cadence·시간 coverage·scalar/circular·동일시각 속도/방향 결합을 별도 구현하여 **51,390개 node-hour×11feature=565,440값** 전수 일치, 최대 절대차4.547e-13을 확인했다. 원24파일을 전후 freshSHA로 검증했으며 frozen producer SQL/helper를 재사용하지 않았다. 새2026 TEST파일·경계 이후 숫자 변환은0이다. 이 전수 검증은 해당3코드·7항목의 TRAIN/VAL 범위이며 전체218항목이나 legacy200GB 전체를 검증했다는 의미는 아니다.
- 장기 입력 복구: 7,284,673개 검사로112개 연간 cache SHA·실제 전체 창·기간·분할·정답을 확인했다. 과거 전체 약200GB 원문을 다시 해시한 검사는 아니며 기존 receipt+현재 stat와 cache freshSHA 범위다.
- 관측소 holdout pretest: 별도 NumPy centered normal-equation으로90모델 계수·TRAIN scaler·VAL 지표·선정85,212개 검사를 재산출, 최대 계수차3.056e-11이었다.
- 실제 Validation HTTP: 5항목×3노드×3지평45scope에서1,081,257개 검사로 고정 NPZ의 실측/예측·전체 지표를 독립 arithmetic과 대조했다. 염분 LSTM12설정/24artifact의 fresh reload·TRAIN-only scaler·실제 checkpoint objective도152,574개 검사를 통과했다.
- 전체 기존 회귀: backend **1,836passed /1skipped**, frontend **247passed**, build PASS. 후속 신규 verifier/holdout/publication 시험은 별도 최종 집계한다. lint는 신규 경고0·기존 경고2다.

실제 React DOM/SVG Validation QA는5profile·20개 compare POST·586,734검사를 통과했다. 필터/seed 변경·낡은 곡선 제거·2SVG 좌표·방향/벡터 투영·10개 CSV/JSON export와325코드 다운로드를 원 응답과 대조했다. TEST 미개봉 상태에서는 대기 상태를 정확히 표시했다.

실제 TEST·fresh replay·신뢰구간·관측소 holdout의 최종 결과는 문서 앞쪽 최종 결과와 검증 manifest를 따른다. 실제 픽셀 screenshot과 React DOM/SVG 수치 검증은 구분한다.


변경 소스·SHA·전체/추가 시험·비공개 증빙의 SHA는 [구현·검증 manifest](49_FUSION_IMPLEMENTATION_MANIFEST.json)에 기록한다. 백엔드 전체1,836건과 신규 fusion138건은 중복 시험이 있어 합산하지 않는다. [관측소별 입력조건 재대조 JSON](49_FUSION_INPUT_READINESS.json)은 원문 관측 행을 포함하지 않는다. Python 선택 모델 계층의 재현 설치는 [기존 고정 의존성](../ocean-ai-platform/backend/requirements-prediction-lab.txt)을 사용하고 개별 실행 환경 SHA와 대조한다.


모델 지표 CSV는 각 **실제 저장 후보·seed·관측소·예측시간**의 전체 TEST 지표다. `candidate_elapsed_seconds`는 적합·저장·fresh load·추론·Validation 평가를 포함한 후보 walltime이며 Epoch 학습시간이 아니다. `fit_call_seconds_sum`은 저장된 노드별 fit 시간의 합, `epoch_training_wall_seconds_sum`은 해당 기록이 모든 노드에 실제로 존재할 때만 합산하고 없으면 비운다. `unit/error_definition/bias_definition/metric_semantics_version`를 함께 읽는다. SCALAR는 미승인 원문 수치, CIRCULAR bias는 wrapped error의 circular mean, VECTOR generic signed bias는null이고`component_bias_json`은 숫자 X/Y 오차 평균이다. 혼합 자료형의 RMSE 숫자 자체로 서로 다른 항목을 순위화하지 않는다.


### 기존 실험과 TEST 자료 중복 감사

[이전 TEST 노출 감사](49_FUSION_PRIOR_TEST_EXPOSURE.json)는 이전48번 실험의 완료 report metadata와 새5manifest를 대조한다. `GD_OBS_BU/TW_0075/CURRENT_SPEED`의 같은 원천·코드·grain·2026년1~6월 기간은 이미 이전 scalar 개발 TEST에 사용됐다. 일부 기압 등 과거 입력 항목도 기존 개별 실험에서 같은 기간을 평가했다. 이 감사는 source/code/item/grain/기간 일치를 확인한 metadata 조사이며 새 TEST 값을 먼저 열거나 동일 eligible pair·집계값을 미리 산출하지 않았다.

각 새 모델의 TRAIN-only 적합, Validation-only 선정과 새 캠페인의 TEST 개봉 gate는 그대로 유지한다. **프로젝트 전체에서 한 번도 보지 않은 blind TEST라는 주장은 하지 않는다.** 같은 기간의 기존 개발 실험 결과가 있어 최종 성능·신뢰구간은 개발 비교의 조건부 증거로 해석한다. 새 시간대의 별도 prospective 평가·연중 검증은 남은 검증 요구다. 이전 worker가 계속 실행하므로 이 metadata 감사 시점 이후의 추가 중복도 최종 시점에 갱신한다. 화면은 `시간 분리 TEST`로 표시한다.


### 사전 고정한 직접 대조

Persistence 대비 개선과 다변량/통합/그래프 모델의 직접 차이를 구분한다. [TEST 전 대조 계획](49_FUSION_DIRECT_CONTRAST_PLAN.json)의 원본 byteSHA는 `7bea504edf53ffc4f2fdc3665288dd6fd99db97e93f65ca2935b17a9e4d729e9`이며5개 캠페인의 TEST·selector 미생성을 확인한 뒤 봉인했다. 각 항목의16대조는 Ridge alpha0.1/1/10의 LOCAL/POOLED 내 MULTI↔UNI6개, UNI/MULTI 내 POOLED↔LOCAL6개, 두 graph↔matching NoGraph의 UNI/MULTI4개다. 기준 그룹·후보 그룹·seed3개·원 캠페인/환경/데이터셋/SHA를 고정했고 TEST 결과로 대조를 골라 바꾸지 않는다.

각 대조에서 동일 origin 블록·전체 노드·고정seed를 함께 재표집해 기준RMSE−후보RMSE 및 `1−후보RMSE/기준RMSE`를 계산한다. 이 Skill의 기준은 해당 대조군이며 Persistence 고정이 아니다. 3노드+Macro×3지평×3블록민감도×16대조=**576행/항목,2,880행/5항목**이다. 7일 주 분석·3/14일 민감도·2,000회 점별95% 정책은 주 신뢰도와 같다. 통계 함수 자체는 동결 `paired_confidence`를 명시적으로 재사용하고, 별도 달력 bin/행렬/quantile oracle 및 direct-origin oracle가 독립 수치를 검증한다. GraphMix 전체 제거에 따른 capacity 차이는 그대로 남긴다.

화면의 `입력·통합·그래프 모델의 직접 비교`에서 목적·노드/Macro·1/6/24h·7/3/14일을 선택하고 기준 모델·후보 모델·RMSE·Skill·차이95% 구간·조건부 해석을 확인한다. 계산 전에는 대기이며0점으로 표시하지 않는다. GET `/api/prediction-lab/fusion/campaigns/{id}/contrasts`는 조회만 수행하고 report/selector/원예측/계획/source/result SHA가 달라지면 거부한다. 최종 직접 대조 CSV는 모델 재생 검증과 별도 CI/직접대조 독립 영수증이 모두 결합된 경우만 게시한다.

### 실행 연결

```mermaid
flowchart LR
  P[Parquet · DuckDB · 원천 계약 근거] --> D[typed 공통 시간·노드·feature 패킷]
  D --> TV[TRAIN·Validation 동결]
  TV --> M[LOCAL·POOLED · 단/다변량 · Graph/NoGraph]
  M --> S[고정3seed 평균 Validation 선정]
  S --> G[selector SHA · TEST release gate]
  G --> T[같은 고정 TEST 평가]
  T --> V[모든 artifact fresh replay · 독립 수치검증]
  T --> C[paired block CI · 사전16대조]
  C --> V
  V --> U[개발 API · 실측/예측/잔차 · CSV/JSON]
  V --> R[검증된 집계만 docs·GitHub 게시]
```

실제 승인·ModelRegistry·Champion/Challenger 운영 배포는 기존 운영 경로에서 별도 처리한다. 이 개발 실험은 운영 등록이나 원천 물리 승인을 쓰지 않는다. 추가 공간 격자/좌표계·물리 sensor 유효기간·원천 승인·새 prospective/연중 TEST, 넓은168개 메타데이터 후보의 실제 준비/학습, 복구8코드의 새모델 학습은 완료 결과에 포함하지 않는다.


직접 대조를 연결한 최종 관련 회귀는 **153passed**, 프런트엔드 전체는 **251passed**, 새 fusion UI는12passed이며 build PASS·신규 lint경고0이다. 최초138/247 시험과 중복이 있으므로 합산하지 않는다. 실제5캠페인의 TEST/selector가 모두 닫힌 상태에서 대조 계획·코드·sourceSHA·노출감사를 GitHub에 사전 등록하고, 학습 모델·기간·선정 기준은 변경하지 않았다.


사전 외부등록은 GitHub `main` 커밋 `553c47b968dd772c82e36799ad9ac5d239222297`에 포함되었다. 원격SHA 확인 직후에도5캠페인의selector가 모두 없고TEST=false임을 별도영수증으로 기록했다. 원천 전수 재집계·실제최종평가는 사전등록 이후 수치 코드·기간·후보·선정 정책을 변경하지 않고 수행한다.


공통24시간 창은24개 완료된 시간 평균 bin의 입력 계약이다. 모델마다 유효 receptive field가 같다거나 모든 과거 step을 동일하게 이용한다는 뜻은 아니다. STGCN/TemporalCNN_NoGraph는 kernel3·dilation1인 causal temporal층4개로 마지막 출력의 유효범위가9개 시간 step이며 초기15step은 마지막 출력에 영향을 주지 않는다. TemporalGRU/GNN은24step 전체를 순회한다. 이 아키텍처 차이는 실제 hyperparameter/layer 기록과 함께 해석한다.

공개 모델 지표는 TEST 점수와 함께 같은 노드·지평의 실제 Validation MAE/RMSE·표본 수도 보존한다. 진행JSON의 `groups.validation`은3seed 평균 선정점수·노드/지평별 score·seed변동을 포함한다. 모델선정의 주 기준은 Validation MAE이고 신뢰구간 주 통계인 TEST Macro RMSE와 구분한다.


시간 집계의 원형 feature는 원 native각도의 `mean(sin(theta)),mean(cos(theta))`다. 입력에는 resultant길이R도 보존되며 항상 길이1인 벡터는 아니다. 방향은atan2로 읽고 R<1e-8인 미정의 hour는 공통 mask에서 제외한다. 방향 적합 정답과 예측은 Adapter에서 정규화하여 wrapped-angle 기준으로 평가한다. 이 두 파생성분을 독립된 두 원관측항목으로 세지 않는다.

공통 TRAIN은1267 origin×3node=3801개의 origin-node쌍, Validation은1314×3=3942쌍이다. LOCAL artifact는 각1267/1314쌍을 사용하고 독립3개를 적합한다. POOLED는3node를 함께 사용한다. 원래 pooled LSTM/GRU/iTransformer의 batch128은 flatten된 node-window128개이고 신규TemporalGRU/CNN/GNN/STGCN의 batch128은 origin128개×3node,즉 node-window384개다(마지막 batch는부분배치). Epoch는각전체자료1pass지만optimizer step수와유효batch가다르므로같은독립표본 batch/budget으로해석하지않는다. 이 수치는 독립 표본수나 원 minute행수와 구분하며 CSV의 `fit_nodes_per_artifact/fit_origin_node_pairs_per_artifact`에 보존한다. 모든 실제 target-time cell이TRAIN/VAL 각각12개월에분포하는것도확인했다. 병렬 실행 환경의 walltime은 기록된 실행시간이며 독점CPU의 공정한 속도 benchmark로 해석하지 않는다.


실제 Windows Chrome 픽셀 확인도 computer-use로 다시 시도했다. 대상창을 재선택한 재시도를 포함해2회 모두 `window capture timed out: timed out waiting on channel`로 실패하여 화면 캡처·픽셀 배치 대조는 미완료다. 브라우저 UI입력은 수행하지 않았고 이 제한을 실제 HTTP·ReactDOM·SVG좌표 검증과 구분해 남긴다.


제어기 상태조회1회가 Windows `PermissionError(Errno13)`로중단되어실패영수증을보존한후복구했다. 모델worker/수치코드/계획/환경/선정은유지하고private제어기의PermissionError읽기만최대2초boundedretry로보완했다. 독점readlock회복·영구거부한도·다른오류즉시실패·기존guard AST동일6시험을통과했으며동일5계획/workerbirth를확인했다. 이사건은오케스트레이션읽기1회복구이며모델학습실패와분리한다. 관련 SHA는최종검증 manifest에남긴다.


실제5174서빙검사에서Workspace는최신helper를import하지만`src/data/fusionModels.ts`의기본URL은이전변환cache를반환하고새query URL은최신source를반환하는불일치를발견했다. 소스기반DOM시험만으로는이를보장하지못했다. Windows개발환경의watch를polling500ms로보완하고설정갱신후실제기본/import URL의export일치를확인했다. 임시TS모듈의A→B내용변경을같은URL에서0.25초내반영하는회귀probe를수행·제거했고5174proxy와8010의5개datasetID/manifestSHA도일치했다. watch설정은 [Vite 공식 server.watch 옵션](https://vite.dev/config/server-options#server-watch)을따르며이번환경에서관측한서빙cache문제로한정한다. 별도독립24검사에서6개실제서빙모듈의inline sourcemap.sourcesContent가현재TS파일전체와일치함도확인했다. 실제Chrome픽셀capture제한은이검사와별개로유지한다.


### 최종 시점의 노출·관측소 제외 평가 보완

[후속 metadata 감사](49_FUSION_POSTRELEASE_EXPOSURE_CHECKPOINT.json)는 2026-12-09 15:14 UTC에 기존 scalar TEST 완료43건을 확인했다. 사전등록 당시24건 대비19건이 추가됐고 새5데이터셋 의존성과의 정확한 source/code/item/grain/기간 연결은10→25건이었다. 기존 사전등록 감사는 원문 그대로 보존했다. 후속19건을 최초 선정 이전 노출로 소급하지 않으며 각 완료시각을 남긴다. 이 조사는 관측값·Parquet/NPZ·모델을 읽거나 적합하지 않은 metadata 범위다. 계속 실행 중인 이전 큐에 따라 이후 중복은 더 늘 수 있다.

[별도 관측소 제외 결과](49_FUSION_STATION_HOLDOUT_RESULTS.json)의15fold·90 Ridge에서45개 노드/지평별 선정을 TEST 전에 동결했다. 41/45선정은 단변량,30/45는 alpha10이다. 제외한 관측소의 TRAIN/VAL을 적합·선정에 사용하지 않고 자신의 과거 입력을 추론 시 사용했다. 6h의 관측소별 Skill 평균은 유속23.99%·유향27.86%·벡터37.33%였지만 염분은1/6/24h 모두 음수(-24.86/-29.49/-11.93%)였고 유향24h·벡터24h도 음수였다. 이 Skill은 각 제외 노드의 Persistence 대비 Skill을 동등 평균한 통계이며 앞 표의 Macro RMSE 비율과 통계 정의를 구분한다. 세 실제 코드의 반복 분할이며 새로운 지리 위치의 그래프 모델 검증이나15독립 관측소 평가가 아니다. 학습 in-sample 오차는 저장돼 있지 않아 사후에 만들어 넣지 않았다.


### 최종 API·화면·게시 회귀

5개 항목의 실제45개 HTTP 비교 범위에서1,117,512개 검사로33,000개 층화 지표행·7,920개 신뢰구간 cell·2,880개 직접 대조 cell을 확인했다. 실제 원문 값 대신 임의 점수나 mock 모델 결과를 게시하지 않았다. 공개 모델 지표는5,940행이며15개 관측소 제외fold·90 Ridge의 별도 결과도 봉인한 selector와 결합해 게시했다. 집계 파일 목록·행 수·SHA는 [실행 manifest](49_FUSION_MODEL_PROGRESS.json), 선정된15개 전체 Macro 그룹은 [선정 결과 JSON](49_FUSION_VALIDATION_SELECTED_RESULTS.json)을 따른다.

최종 프런트엔드 전체 **262/262 PASS**, TypeScript/Vite build PASS, lint 오류0·기존 경고2다. 기존 backend 전체는1,836PASS/1skip이고 후속 fusion 관련161PASS·게시/observer 관련69PASS·세션/API 관련80PASS를 별도 수행했다. 이 시험 집합은 중복되므로 합산하지 않는다. 크기가 큰 frontend bundle 경고는 남아 있다.

최종 화면 QA에서 비교용 세션의 기존 32개 한도에 걸려 429가 발생했다. 소유 근거가 없는 기존 32세션과 161파일은 byte-identical로 보존하고, 활성 한도를 기본64·최대128로 제한해 구성했다. 빈 세션은 해당 capability와 revision으로만 종료하며 학습·배포 자료가 있으면 거부한다. 계절·장기·전체항목·융합의 비교 전용 화면은 자신의 세션을 재사용하고 unmount 시 종료한다. 늦은 생성 응답과 StrictMode도 검증했다. 학습·배포 실험을 소유한 화면의 세션은 임의 종료하지 않는다. 실제 새 세션 생성·종료, 인증·CAS, 수명24시간, 모델 삭제0을 확인했다.

이 비교는 검증된 최종 GOOD QC 모집단이나 물리적으로 승인된 센서 자료라는 주장을 하지 않는다. 원천의 finite/cadence/coverage·계보·자료형 변환을 검증한 원문 수치 기반 개발 실험이다. 원문 QC 의미·판본/시행기간과 최종 승인·센서 유효기간·물리 단위/기준면·시간대가 확정되면 승인된 모집단으로 별도 동결해 운영 수용을 평가해야 한다.


최종 실제 React DOM/SVG 검증은 **848,347개 검사·35개 TEST 비교 POST·25개 CSV/JSON/신뢰도/층화/직접 대조 다운로드**를 통과했다. 관측소·예측시간·seed·벡터4투영 변경, 이전 곡선 제거, 실측/예측·잔차 좌표, 신뢰도·대조 제어를 실제8010 응답과 대조했다. 비교 세션5개도 실제 종료해 반환했다. 5174의 실제서빙8모듈 전체 inline sourcemap과 현재 소스·proxy5dataset을30검사로 확인했다. 이 증거는 실제Chrome 픽셀 캡처를 대체한 것으로 표현하지 않으며 픽셀 배치 대조는 도구 capture timeout으로 미완료다.


융합 workspace는 실제 동결 캠페인의 진행·선정·실측/예측·신뢰도 **조회/비교 화면**이다. 신규 typed/graph 실험 시작·재개는 제공한 개발 CLI를 사용한다. 원클릭 운영 재학습·모델 Registry 승인/배포·Rollback을 새 융합 화면에서 구현했다고 표시하지 않는다. 기존 단일 채널 예측 실험실의 학습/시험 배포 기능은 유지하고 회귀시험했다.


최종 공개 artifact 감사는 **5,085,718개 검사 PASS**다. CSV7파일의 SHA·전 행 수치/지표 정의·Validation 선정·실제 실행시간/fit분모,5holdout·15선정,325코드 준비상태,사전등록 byteSHA와 후속 노출 metadata를 독립 대조했다. 공개 JSON/CSV에는 원문 관측행·가중치·계수·capability·개인 절대경로가 없음을 확인했다. 검사 수는 검증 assertion 수이며 독립 관측 표본 수가 아니다.


Git byte 대조에서 후속 노출 checkpoint JSON의 줄바꿈만 LF로 정규화했다. 보충 독립176검사에서 private 원문 보존·공개 JSON 값 완전 동치·다른 공개13파일/소스56파일 SHA 불변을 확인했다. 최초 artifact 감사와 LF 보충 영수증의 SHA를 모두 구현 manifest에 결합했다.
