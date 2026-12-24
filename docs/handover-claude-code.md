# Claude Code 인수인계 — 2026-12-24

클라우드 작업 공간에서 하던 일을 개발 PC의 Claude Code가 이어받기 위한 문서다. 끝낸 일은 "이어서 할 일"에서 지우고, 모두 끝나면 이 파일도 지운다.

## 현재 상태

- 브랜치 `integrate/resume-20261224`, [PR 7](https://github.com/sun475300-sudo/bosebot/pull/7)(초안). `main`은 바꾸지 않았다.
- 다시 동작하게 한 것: 특허 서류 질문의 답변, 관리자 화면의 FAQ 되돌리기, `python web_server.py` 실행, Docker 이미지, `docker compose up`, `start.sh`, `make`
- 전체 시험은 2751개 통과, 20개 건너뜀, 2개 실패다. 실패 2개는 아래 1번 때문이다. 이것이 풀려야 GitHub 검사가 통과하고 그다음 단계인 Docker 검사도 실행된다.

## 이어서 할 일

위에서부터 중요한 순서다.

1. **FAQ `Q`, `R`, `S`의 근거 고치기(사용자 확인 필요).** 근거로 적은 이름 3개가 `data/legal_references.json`에 없다.

   | FAQ | 지금 적힌 근거 | 확인한 내용 |
   |---|---|---|
   | `Q` | 「관세행정 민원사무 처리규정」 | 이 이름의 규정을 찾지 못했다 |
   | `R` | 「전자통관시스템(UNI-PASS) 운영규정」 | 이 이름의 규정을 찾지 못했다 |
   | `S` | 「관세청과 그 소속기관 직제」 | 실제로 있는 대통령령이다 |
   | `S` | 보세전시장 운영에 관한 고시 제3조(소관) | [고시 원문](https://www.law.go.kr/LSW/flDownload.do?flSeq=163011765)의 제3조 제목은 "특허대상"이다. 시험은 이 오류를 잡지 못한다 |

   - 제안: `Q`와 `R`은 찾지 못한 이름을 지우고 함께 적혀 있는 "운영안내"만 남긴다. `S`는 제3조 근거를 지우고 직제를 `data/legal_references.json`에 추가한다.
   - `Q`와 `S`의 답변에 나오는 "통관국"은 이름이 바뀌었을 수 있다. 2025년 12월에 [이름을 바꾸는 입법예고](https://opinion.lawmaking.go.kr/gcom/ogLmPp/84878)가 있었다. 현재 이름을 확인해서 고친다.
   - 시험을 통과시키려고 이름을 지어내거나 시험을 끄지 않는다.
2. **병합(사용자 확인 필요).** 검사가 모두 통과하면 PR 7을 `main`에 병합한다.
3. **nginx.** 선택 기능인 `docker compose --profile proxy up`을 실행하면 nginx가 계속 다시 시작한다. `deploy/nginx.conf`의 `log_format`이 `server` 안에 있기 때문이다. `server` 밖으로 옮기고, `upstream`의 `127.0.0.1:8080`도 컨테이너에서 챗봇에 닿는 주소인지 확인한다.
4. **`pip install .` 실패.** `pyproject.toml`의 `build-backend`에 없는 이름이 적혀 있다. `setuptools.build_meta`로 바꾸면 패키지가 만들어진다. 그 패키지를 설치해서 실행해 보지는 않았다. `pip install -r requirements.txt`는 정상이다.
5. **벡터 검색.** 이번에는 `sentence-transformers` 없이 시험해서 20개를 건너뛰었다. 남은 일은 [7월 점검 기록](RAG_VERIFICATION_2026-07-11.md#follow-up-items)에 있다.

## 주의할 점

- FAQ의 `id`를 바꾸면 `data/question_variants.json`과 `data/golden_testset.json`도 함께 바꿔야 한다. 7월에 `L`만 바뀌어 새 서버가 답하지 못했다.
- 분류를 추가할 때는 `config/chatbot_config.json`에 넣는다. 관리자 기능은 여기서 읽는다.
- 시험을 돌리면 `data/scheduler.db`가 바뀌고 `reports/`에 파일이 생긴다. 커밋하지 않는다.

## 시험

```powershell
pip install -r requirements.txt ruff anthropic
python -m pytest -q
ruff check src/ web_server.py --select E,F,W --ignore E501
docker compose up -d --build
curl.exe -f http://localhost:8080/api/health
```
