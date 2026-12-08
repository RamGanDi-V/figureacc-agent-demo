# ADA 302.2 AR4 (pile height ≤ 13 mm): 텍스트만 vs 텍스트 + Figure 302.2

- 입력 단위: atomic rule r4. 조항 본문에서 Advisory는 모든 조건에서 제외함. 그림 조건에는 p103_f5 (Figure 302.2 Carpet Pile Height)를 붙임.
- 정답: `rules/reference/ADA-Standards__302.2__r4.rule.json`을 `samples/ada_pilot.ifc`에서 실행한 결과. CP-1, CP-2, CT-3는 pass, CP-4는 fail. CP-2는 datum trap임 (pile 10 + backing 3 + pad 3).
- 모델 (OpenRouter): google/gemini-3.8-flash, openai/gpt-6.2-sol, anthropic/claude-sonnet-5.5, qwen/qwen4-35b-a3b. 모두 interactive 모드로 실행함.
- 스크립트: `experiments/ar4_text_vs_figure.py`. 총 비용은 약 $6.7 (파일럿 포함).

## 1. 본 실험 (원래 도구 설명, n=10/셀)

| 모델 | 조건 | 전부 정답 | CP-2 정답 | 요소 정확도 | 위반 P/R/F1 | 거짓 적합 / 거짓 위반 | layers=pile만 | 임계값 13 / 연산자 ≤ | Node F1 / Edge F1 | 실패 |
|---|---|---|---|---|---|---|---|---|---|---|
| Gemini 3.8 Flash | 텍스트 | 10/10 | 10/10 | 1.00 | 1/1/1 | 0 / 0 | 10/10 | 10/10 | 0.89 / 0.57 | 0 |
| Gemini 3.8 Flash | 텍스트+그림 | 10/10 | 10/10 | 1.00 | 1/1/1 | 0 / 0 | 10/10 | 10/10 | 0.89 / 0.57 | 0 |
| GPT-6.2 Sol | 텍스트 | 10/10 | 10/10 | 1.00 | 1/1/1 | 0 / 0 | 10/10 | 10/10 | 0.89 / 0.57 | 0 |
| GPT-6.2 Sol | 텍스트+그림 | 10/10 | 10/10 | 1.00 | 1/1/1 | 0 / 0 | 10/10 | 10/10 | 0.89 / 0.57 | 0 |
| Claude Sonnet 5.5 | 텍스트 | 10/10 | 10/10 | 1.00 | 1/1/1 | 0 / 0 | 10/10 | 10/10 | 0.89 / 0.57 | 0 |
| Claude Sonnet 5.5 | 텍스트+그림 | 10/10 | 10/10 | 1.00 | 1/1/1 | 0 / 0 | 10/10 | 10/10 | 0.89 / 0.57 | 0 |
| Qwen4 35B-A3B | 텍스트 | 10/10 | 10/10 | 1.00 | 1/1/1 | 0 / 0 | 10/10 | 10/10 | 0.89 / 0.57 | 0 |
| Qwen4 35B-A3B | 텍스트+그림 | 9/10 | 9/10 | 1.00* | 1/1/1* | 0 / 0 | 9/10 | 9/10 | 0.89 / 0.57 | 1 |

\* 실패한 1회는 도구 인자 오류로 run이 끝난 경우이며, 정확도 평균에서 빠짐.
CP-2 정답에 대한 Fisher exact 검정은 모든 모델과 전체 합산(텍스트 40/40, 텍스트+그림 39/40)에서 p = 1.0임. 천장 효과로 차이가 없음.

## 2. 진단: 도구 설명에서 carpet 예시를 지운 경우 (n=5/셀)

원래 `measure_layer_thickness` 설명에는 "only the pile of a carpet ('pile') versus pile + backing + pad ('.*')"라는 예시가 있어서, 텍스트만 줘도 datum 힌트가 됨. 그래서 이 예시를 지우고 다시 돌림.

| 모델 | 조건 | CP-2 정답 | 요소 정확도 | 위반 F1 | 거짓 위반 | 사용한 layers |
|---|---|---|---|---|---|---|
| Gemini 3.8 Flash | 텍스트 / +그림 | 5/5 / 5/5 | 1.00 / 1.00 | 1.00 / 1.00 | 0 / 0 | pile |
| GPT-6.2 Sol | 텍스트 / +그림 | 5/5 / 5/5 | 1.00 / 1.00 | 1.00 / 1.00 | 0 / 0 | pile, \bpile\b |
| Claude Sonnet 5.5 | 텍스트 / +그림 | 0/5 / 1/5 | 0.75 / 0.80 | 0.67 / 0.71 | 5 / 4 | pile\|carpet |
| Qwen4 35B-A3B | 텍스트 / +그림 | 2/5 / 4/5 | 0.85 / 0.95 | 0.77 / 0.91 | 3 / 1 | .*, pile\|carpet\|nap, pile |
| 전체 | 텍스트 / +그림 | 12/20 / 15/20 | | | | Fisher p = 0.50 |

오류는 모두 거짓 위반이었고 거짓 적합은 0건임. CP-2 (16 mm)와 CP-1, CT-3 (11 mm)이 backing까지 합산됨.

Sonnet + 그림 run들은 해석문에서 "backing/cushion 제외, pile만"이라고 맞게 썼음. 하지만 regex `pile|carpet`이 재료 이름 "Carpet backing", "Carpet pad"에도 걸려서 실행 결과는 틀림. 즉 그림을 통해 datum은 이해했지만, 그것을 실행 가능한 인자로 옮기는 과정에서 실패한 것임. Qwen 텍스트만 조건의 `.*` 1회는 "clause에 layer 지정이 없어 전체 합산"이라고 명시함. 이는 실제 datum을 오해한 사례임.

## 해석과 한계

- 원래 설정에서는 네 모델 모두 텍스트만으로 CP-2를 맞혔음. 근거로는 "Pile height"라는 단어와 layer 이름 "Pile"이 그대로 일치하는 점, 그리고 도구 설명의 예시가 있음. 그래서 이 설정은 그림의 효과를 측정하지 못함.
- 힌트를 제거하면 GPT와 Gemini는 여전히 사전지식으로 맞혔음. 반면 Sonnet과 Qwen은 틀렸고, 그림을 주면 일부 회복됨 (12/20에서 15/20). 다만 n이 작아서 유의하지 않음.
- 위반 P/R/F1은 정답 위반이 CP-4 하나뿐이라 정보량이 적음. 거짓 위반과 CP-2 정답 여부가 더 직접적인 지표임.
- Node/Edge F1이 0.89/0.57에 머무는 이유는 모든 run이 reference의 `filter_by_attribute(PredefinedType=FLOORING)`를 생략했기 때문임. 대신 `select_by_class`에서 `filter_by_material`로 바로 연결함. 결과에는 영향이 없음.

파일: `main/`, `neutral_desc/`, `pilot/`에 run별 JSON (transcript, graph, 지표)이 있음. 각 폴더에 `results.csv`, `summary.csv`, `tests.csv`도 있음.
