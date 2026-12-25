# Claude Code 인수인계 — 2026-12-25

클라우드 작업 공간에서 하던 일을 개발 PC의 Claude Code가 이어받기 위한 문서다. 끝낸 일은 "이어서 할 일"에서 지우고, 모두 끝나면 이 파일도 지운다.

## 현재 상태

- 브랜치 `integrate/resume-20261224`, [PR 7](https://github.com/sun475300-sudo/bosebot/pull/7)(초안). `main`은 바꾸지 않았다.
- 24일 목록에 있던 FAQ 근거, nginx, `pip install .`, 벡터 검색을 모두 끝냈다. `.env`의 `JWT_SECRET`이 적용되지 않던 문제도 고쳤다.
- 전체 시험은 2757개 통과, 20개 건너뜀이다. 건너뛴 시험은 벡터 검색을 설치하면 실행되고, 설치한 상태의 시험도 통과했다.

## 이어서 할 일

1. **병합(사용자 확인 필요).** PR 7을 `main`에 병합한다.
2. **공개 서버에 올리기 전에 `.env`의 `JWT_SECRET`과 `ADMIN_USERS`를 채운다.** 비워 두면 개발용 기본값으로 실행된다. 형식은 `.env.example`에 있고, 값은 사용자가 직접 넣는다.
3. **FAQ `R`의 전화 운영시간 확인.** 답변에는 평일 09:00~18:00로 적혀 있지만 UNI-PASS 공식 안내에는 18시로 적은 곳과 19시로 적은 곳이 있다. 1544-1285에 확인한 뒤 고친다. 번호는 맞다.
4. **담당 부서 이름 다시 확인.** FAQ `Q`, `R`, `S`의 근거는 [관세청과 그 소속기관 직제 시행규칙](https://www.law.go.kr/법령/관세청과그소속기관직제시행규칙)의 2026년 11월 30일 시행본에서 확인했다. 이 규칙의 개정안이 12월 17일까지 입법예고됐으므로, 시행되면 제3조의3과 제4조가 그대로인지 본다.

## 주의할 점

- FAQ의 `id`를 바꾸면 `data/question_variants.json`과 `data/golden_testset.json`도 함께 바꿔야 한다. 7월에 `L`만 바뀌어 새 서버가 답하지 못했다.
- 분류를 추가할 때는 `config/chatbot_config.json`에 넣는다. 관리자 기능은 여기서 읽는다.
- 예전에 Docker로 실행한 적이 있으면 `chatbot-data` 볼륨에 남은 옛 FAQ가 계속 쓰인다. 이미지를 새로 만들어도 바뀌지 않는다.
- 시험을 돌리면 `data/scheduler.db`가 바뀌고 `reports/`에 파일이 생긴다. 커밋하지 않는다.

## 시험

```powershell
pip install -r requirements.txt ruff anthropic
python -m pytest -q
ruff check src/ web_server.py --select E,F,W --ignore E501
docker compose --profile proxy up -d --build
curl.exe -f http://localhost/api/health
```
