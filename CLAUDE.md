# bonded-exhibition-chatbot 작업 지침

Claude와 Claude Code가 이 저장소를 고칠 때 지키는 규칙입니다.

## 1. 프로젝트 개요

- **목적**: 보세전시장 민원 질문에 답하는 챗봇
- **기술**: Python 3.11 이상. 웹 화면은 Flask(`web_server.py`), 새 API는 FastAPI(`app/`)
- **원본 포크**: `ej087711-sudo/bosebot`. PR은 `sun475300-sudo/bonded-exhibition-chatbot` 안에서만 연다.
- **관련 저장소**: `bonded-exhibition-chatbot-data`는 이전 버전이다. 새 작업은 이 저장소에서 한다.
- 이어서 할 일은 `docs/handover-claude-code.md`를 먼저 읽는다.

## 2. 폴더 구조

```text
bonded-exhibition-chatbot/
├── web_server.py   # 웹 화면과 관리자 화면 서버 (Flask)
├── app/            # 새 API 서버 (FastAPI)
├── src/            # 답변 엔진. 두 서버가 함께 쓴다
├── web/            # 브라우저 화면
├── data/           # FAQ, 법령 자료 (*.db는 실행할 때 생긴다)
├── config/         # 설정
├── templates/      # 답변 문장 틀
├── migrations/     # DB 변경 기록
├── tests/          # 시험
├── scripts/        # 보조 도구. windows/는 더블클릭용
├── deploy/         # 배포 설정
├── docs/           # 문서와 그림
└── archive/        # 지금은 쓰지 않는 기록
```

- 최상위에 파일을 늘리지 않는다. 도구는 `scripts/`, 문서는 `docs/`, 쓰지 않는 기록은 `archive/`에 둔다.
- `config/`, `templates/`, `migrations/`는 코드가 경로로 읽으므로 이름을 바꾸려면 참조도 함께 고친다.

## 3. 안전 규칙

1. **승인 후 변경**: 파일 삭제, 대규모 구조 개편, 외부 모듈 제거 전에는 변경 목록(`Before → After`)을 먼저 제시하고 승인을 받는다.
2. **이력 보존**: `git push -f`, `git reset --hard`처럼 이력을 파괴하는 명령을 실행하거나 제안하지 않는다. 이동과 이름 변경은 `git mv`로 한다. 병합하지 않은 브랜치는 `refs/tags/archive/<브랜치명>` 태그로 백업하고 SHA를 확인한 뒤 지운다.
3. **경로 확인**: 파일을 옮기면 `import`, 상대 경로, 빌드 설정을 함께 고친다.
4. **비밀 정보**: `.env`, API 키, 토큰, 인증서는 커밋하지 않는다. 코드에서 발견하면 환경변수로 옮기고 바로 알린다.
5. **나눠서 처리**: 연결되지 않은 모듈이나 많은 파일을 고칠 때는 분류표를 먼저 보고하고 5~10개씩 적용한다.
6. `archive/outputs/pr-artifacts/*.bundle`에는 이 저장소에 없는 커밋이 있다. 지우지 않는다.

## 4. 코드와 커밋

- `_old`, `_copy`, `_backup`, `test2` 같은 임시 이름을 남기지 않는다.
- 커밋은 의미 단위로 나누고 `<타입>: <변경 요약>`으로 쓴다. 예: `docs: README 실행 가이드 업데이트`
- FAQ의 `id`를 바꾸면 `data/question_variants.json`과 `data/golden_testset.json`도 함께 바꾼다.
- README는 처음 보는 사람도 이해하도록 그림과 함께 쓰고, `README.md`(한국어)와 `README.en.md`(영어)를 같이 고친다.

## 5. 확인 명령

```bash
pip install -r requirements.txt ruff anthropic
python -m pytest -q
ruff check src/ web_server.py --select E,F,W --ignore E501
```
