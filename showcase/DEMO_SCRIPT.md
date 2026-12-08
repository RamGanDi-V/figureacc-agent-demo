# 데모 클릭 순서 (진척 미팅용, 약 8분)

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
2. **2 Reference**를 누름. 사람이 만든 정답 그래프가 돌아가고 GB-2, GB-3, GB-4가 FAIL로 나옴. 함정은 GB-2와 GB-4임.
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

## 핵심 메시지

- 그림은 텍스트가 이름 붙이지 않은 datum(측정점)을 담고 있을 때만 결과를 바꿈.
  - 604.5.1: 플랜지 중심
  - 307.4: 상단 레일
- 텍스트로 이미 정해지는 정보만 담은 그림은 효과가 없음 (천장 효과).
  - 302.2, 302.3, 304.3.2, 404.2.4.1
- 그림을 읽는 능력은 모델마다 다름. 같은 그림이어도 어떤 모델에는 도움이 되고 어떤 모델에는 안 됨.

## 다시 만들기

파일럿 run이 바뀌면 `python experiments/build_showcase.py`를 실행함. `showcase/`와 그림 파일이 다시 생성됨.
