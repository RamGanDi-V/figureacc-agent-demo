# ADA 604.5.1 측벽 grab bar: 텍스트만 vs 텍스트 + Figure 604.5.1

## 설정

- 프로토콜은 이전 실험과 같음. 규칙마다 4개 모델 × 2조건 × 6회씩 돌림. 비용은 약 $11.6.
- 샘플은 `samples/ada_grabbars.ifc`.
- datum은 그림대로 플랜지(고정점) 중심으로 잡았고, 이는 사용자가 확인함.
- 도구 선택지는 `measure_length(between=overall|supports)`와 `measure_offset(point=nearest_point|farthest_point|centre|nearest_support|farthest_support)`임.
- 함정은 세 가지임. 바 외곽으로 재면 판정이 뒤집힘.
  - AR1: GB-2
  - AR2: GB-3
  - AR3: GB-2, GB-4
- 정답 판정 기준:
  - AR1은 `between=supports`일 때 정답.
  - AR2는 `point=nearest_support`일 때 정답.
  - AR3은 `point=farthest_support`일 때 정답.

## AR1: 길이 ≥ 1065

| 모델 | 텍스트: 전부 정답 / 함정 / datum 정답 | +그림: 전부 정답 / 함정 / datum 정답 | Fisher p |
|---|---|---|---|
| Gemini 3.8 Flash | 4/6 / 4/6 / 4/6 | 5/6 / 5/6 / 5/6 | 1.0 |
| GPT-6.2 Sol | 0/6 / 0/6 / 0/6 (overall) | **6/6 / 6/6 / 6/6** | **0.002** |
| Claude Sonnet 5.5 | 0/6 (overall) | 0/6 (overall) | 1.0 |
| Qwen4 35B-A3B | 0/6 (4회 도구 인자 오류) | 0/6 (2회 오류) | 1.0 |
| 전체 | 4/24 | 11/24 | 0.06 |

## AR2: 뒷벽에서 가까운 끝 ≤ 305

| 모델 | 텍스트 | +그림 | Fisher p |
|---|---|---|---|
| Gemini 3.8 Flash | 0/6 (nearest_point, 또는 다른 도구) | 4/6 | 0.06 |
| GPT-6.2 Sol | 0/6 (nearest_point) | **6/6** | **0.002** |
| Claude Sonnet 5.5 | 0/6 (nearest_point) | 0/6 (nearest_point) | 1.0 |
| Qwen4 35B-A3B | 0/6 (`measure_distance` near_face) | 0/6 | 1.0 |
| 전체 | 0/24 | 10/24 | **0.0006** |

## AR3: 뒷벽에서 먼 끝 ≥ 1370

| 모델 | 텍스트 | +그림 | Fisher p |
|---|---|---|---|
| Gemini 3.8 Flash | 0/6 (farthest_point) | **6/6** | **0.002** |
| GPT-6.2 Sol | 0/6 (farthest_point) | **6/6** | **0.002** |
| Claude Sonnet 5.5 | 0/6 | 0/6 | 1.0 |
| Qwen4 35B-A3B | 0/6 (2회 오류) | 0/6 (2회 오류) | 1.0 |
| 전체 | 0/24 | 12/24 | **0.0001** |

## 오류 유형과 기타 지표

- 오류는 모두 거짓 적합이었고, 거짓 위반은 0건임. 바 외곽까지 재면 실제보다 길고 멀게 나와서 위반을 놓침.
- 위반 Precision은 항상 1.0이었음. Recall은 datum을 틀린 run에서 0.33~0.5로 떨어짐.
- 요소 정확도 범위:
  - 텍스트만 줬을 때 0.6~0.8.
  - 그림을 보고 datum을 맞힌 run은 1.0.
- 그래프 구조 지표 (Node F1 / Edge F1):
  - Node F1은 0.92~1.0. 그래프 구조는 거의 맞았음.
  - Edge F1은 0.73~1.0.
  - 틀린 것은 datum 인자 하나였음.
- 대상 식별: 뒷벽 grab bar RB-1을 판정에 넣은 run은 없었음.
- Qwen의 실패 원인은 도구 인자 오류였음. `check_values`의 operator를 `"\">=\""`처럼 따옴표를 붙인 채 보냄. 같은 오류가 AR1 6회, AR2 1회, AR3 4회 나옴.

## 해석

- 처음으로 그림 효과가 분명하게 나왔음. 텍스트만 주면 네 모델 모두 "바의 끝"을 물리적 외곽 끝(nearest_point, farthest_point, overall)으로 읽었음. AR2와 AR3에서는 텍스트만 준 run 48회 중 한 번도 맞지 않았음.
- 사전지식으로는 플랜지 중심이라는 datum을 채우지 못한다는 뜻임. 302.2, 302.3과 다른 점이 여기임.
- 그림을 쓰는 정도는 모델마다 크게 달랐음.
  - GPT와 Gemini는 보조선이 플랜지 중심에 떨어지는 것을 읽음. 예: "centerline of the nearest grab bar mounting support/flange".
  - Sonnet은 그림을 받고도 "full length of the bar", "far end of the bar"로 읽어서 개선이 0이었음.
- 그림이 기여하는 정보 유형은 측정점(datum)임. 302.2의 pile 두께도 같은 유형인데, 이번에는 이름이나 어휘로 정답을 추론할 단서가 없었음. 그 결과 그림의 기여가 그대로 드러남.

## 파일

`main_r1/`, `main_r2/`, `main_r3/` 폴더에 run별 JSON, `results.csv`, `summary.csv`, `tests.csv`가 있음.
