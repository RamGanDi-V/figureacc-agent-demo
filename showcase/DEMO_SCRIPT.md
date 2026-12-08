# 데모 클릭 순서 (진척 미팅용, 약 10분)

LLM 호출 없이 돌아감. 저장된 파일럿 run의 rule graph를 샘플 IFC에서 다시 실행함.

## 준비

```powershell
cd C:\Users\go82gov\figureacc-agent-demo
python -m figacc.web
```

브라우저에서 http://127.0.0.1:8000 을 열면 Demo 탭 왼쪽 맨 위에 **★ Showcase: pilot results** 카드가 있음.

## 1. 604.5.1 AR3: 그림이 판정을 뒤집는 사례 (약 3분)

1. 드롭다운에서 `604.5.1 AR3`를 고르고 **1 Load case**를 누름. 샘플(ada_grabbars.ifc), 조항 텍스트, Figure 604.5.1이 채워짐.
   - 말할 것: "텍스트는 'far end of the grab bar'만 말하고, 어디까지 재는지는 그림의 치수선에만 있음."
2. **2 Reference**를 누름. 사람이 만든 정답 그래프가 돌아가고 GB-2, GB-4, GB-5가 FAIL로 나옴. 함정은 GB-2와 GB-4임.
3. **3 Text only run**을 누름. GPT가 텍스트만 보고 만든 그래프임. `measure_offset point = farthest_point`로 바 물리적 끝까지 재서 GB-2와 GB-4가 pass로 나옴 (거짓 적합).
4. **4 Text + figure run**을 누름. 같은 모델이 그림을 보고 `farthest_support`(플랜지 중심)를 골라서 정답과 같아짐.
   - 그래프에서 해당 노드를 클릭하면 근거(provenance)가 figure로 표시됨.
   - 카드의 표에서 빨간 칸이 정답과 다른 판정임.
5. 결과 한 줄: 텍스트 0/24, 텍스트+그림 12/24 (p = 0.0001). GPT와 Gemini는 그림을 읽고, Sonnet과 Qwen은 읽지 못함.

## 2. 307.4 AR3: 그림이 "leading edge" datum을 정해주는 사례 (약 2분)

1. `307.4 AR3`을 고르고 **1 Load case**를 누름 (ada_headroom_stairs.ifc).
2. **3 Text only run**: Sonnet이 "leading edge"를 바닥 쪽 모서리로 읽어 `datum = bottom`을 고름. GR-3과 GR-4가 pass로 나옴.
3. **4 Text + figure run**: 그림의 27 in 치수선이 상단 레일에서 끝나므로 `datum = top`을 고르고 정답과 같아짐.
4. 결과 한 줄: 18/24에서 24/24 (p = 0.022). 604.5.1과 반대로 여기서는 Sonnet과 Qwen이 그림 덕을 봄.

## 3. 304.3.2: 천장 효과 사례 (약 1분)

1. `304.3.2`를 고르고 **1 Load case**, 이어서 **3 Text only run**을 누름 (ada_turning.ifc).
2. 텍스트만으로도 T자 다각형을 직접 만들고(`construct_shape`) 회전까지 탐색해서(`place_shape`) 다섯 방 모두 정답임.
3. 말할 것: "텍스트와 사전지식이 이미 정해주는 정보는 그림이 더해주는 게 없음. 302.2, 302.3, 404.2.4.1도 같은 패턴임."

## 4. 전체 결과 (약 2분)

1. 아무 사례에서나 **5 All runs**를 누르면 Experiments 탭에서 그 파일럿의 전체 run이 열림.
2. 보여줄 곳:
   - "Accuracy by condition": 모델별, 조건별 정확도.
   - "What the figure changed": 텍스트에서 텍스트+그림으로 바뀐 인자와 그림에서 나온 근거 문장.
   - "Rule by condition": 규칙별 정답 run 수.
3. Experiments 탭 "Past experiments"의 ★ 항목 세 개 (604.5.1, 307.4, 천장 사례 모음)를 각각 열 수 있음.

## 5. Visual check: 도구 없이 그림과 도면을 비교하는 별도 모드 (약 2분)

LLM이 측정 도구 없이, 조항 그림과 IFC에서 그린 평면·단면·입면 도면을 직접 비교해서 판정하는 모드임. 저장된 run을 보여주며, 지금 LLM을 호출하지 않음.

1. Showcase 카드에서 사례를 고르고 **6 Visual check**를 누름. Visual check 탭으로 넘어가 GPT의 텍스트+그림 run이 열림.
   - 왼쪽: 판정 대상 요소가 미리 선택되어 있음.
   - 오른쪽: 조항 그림, 모델이 요청한 도면(순서대로, 클릭하면 확대), 요소별 판정과 근거, 정답 그래프와 비교한 결과.
2. 왼쪽 아래 "Past visual runs"의 ★ 항목으로 다른 run을 열 수 있음. 사례마다 GPT와 Gemini의 텍스트+그림, 텍스트만 run이 있음 (1회씩).
3. 저장된 결과 (정답 그래프와 일치한 요소 수):

| 사례 | GPT 텍스트+그림 | GPT 텍스트만 | Gemini 텍스트+그림 | Gemini 텍스트만 |
|---|---|---|---|---|
| 604.5.1 AR3 (5개) | 4/5 | 5/5 | 12단계 안에 판정 못 냄 | 12단계 안에 판정 못 냄 |
| 307.4 AR3 (4개) | 1/4 | 1/4 | 4/4 | 4/4 |
| 304.3.2 (5개) | 5/5 | 5/5 | 12단계 안에 판정 못 냄 | 12단계 안에 판정 못 냄 |

4. 말할 것:
   - 도면을 읽어서 판정하는 방식은 가능하지만 아직 불안정함. 같은 조항에서 모델에 따라 결과가 크게 갈림.
   - GPT는 604.5.1 AR3에서 먼 끝 위치 대신 길이(1065)를, 307.4 AR3에서 레일 높이 대신 헤드룸(2030)을 판정함. 즉 여러 요구사항 중 맡은 것을 놓침. 도구 조합 방식에서는 이런 오류가 없었음.
   - 각 조건 1회씩이라 그림 효과를 말할 수는 없음. 도구 조합 방식과 비교하는 후속 연구용으로 준비해 둔 모드임.
5. 라이브로 보여주려면 Visual check 탭에서 **Run visual check**를 누르면 됨 (Demo 탭에서 고른 모델, 1회 수십 초, 비용 발생).

## 핵심 메시지

- 그림은 텍스트가 이름 붙이지 않은 datum(측정점)을 담고 있을 때만 결과를 바꿈.
  - 604.5.1: 플랜지 중심
  - 307.4: 상단 레일
- 텍스트로 이미 정해지는 정보만 담은 그림은 효과가 없음 (천장 효과).
  - 302.2, 302.3, 304.3.2, 404.2.4.1
- 그림을 읽는 능력은 모델마다 다름. 같은 그림이어도 어떤 모델에는 도움이 되고 어떤 모델에는 안 됨.

## 다시 만들기

파일럿 run이 바뀌면 `python experiments/build_showcase.py`를 실행함. `showcase/`와 그림 파일이 다시 생성됨.
Visual check run은 `python experiments/build_visual_showcase.py`로 다시 만듦. LLM을 호출하므로 비용이 듦.
