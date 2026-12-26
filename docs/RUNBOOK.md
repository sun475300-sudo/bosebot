# 운영 안내서

서버를 켜고 끄고, 문제가 생겼을 때 되돌리는 방법입니다. 설치와 일상 관리는 [운영 매뉴얼](OPERATIONS.md)에 있습니다.

## 켜고 끄기

```bash
docker compose up -d            # 켜기
docker compose logs -f chatbot  # 로그 보기
docker compose down             # 끄기 (자료는 남음)
```

`docker compose down -v`는 쌓인 대화 기록과 자료까지 지우므로 쓰지 않습니다.

Docker 없이 실행하면 `gunicorn -c deploy/gunicorn_config.py web_server:app`을 씁니다. 로그는 기본으로 `/app/logs`에 쓰므로 다른 폴더라면 `GUNICORN_ACCESS_LOG`와 `GUNICORN_ERROR_LOG`를 지정합니다.

## 상태 확인

```bash
curl http://localhost:8080/api/health
```

`"status": "ok"`이고 `faq_count`가 55이면 정상입니다.

## 되돌리기

- **코드**: `git revert <커밋>`으로 되돌린 뒤 올립니다. 강제 푸시는 하지 않습니다.
- **Docker 이미지**: `bash deploy/rollback.sh`
- **자료**: `bash deploy/restore.sh <백업 파일>`

매일 02:00의 자동 백업은 `data/`의 자료와 DB만 담습니다. `logs/`의 대화 기록까지 남기려면 `bash deploy/backup.sh`를 따로 실행합니다.

## 오래된 대화 기록 정리

90일이 지난 기록을 지우고 파일 크기를 줄입니다. 지운 기록은 되살릴 수 없으므로 먼저 백업합니다.

```bash
python -c "from src.logger_db import ChatLogger; print(ChatLogger().rotate(retention_days=90))"
```

자동으로 실행되지 않습니다. 매월 1일의 `cleanup_old_logs`는 예약 작업 기록만 정리합니다.

## 자주 생기는 문제

| 증상 | 확인할 것 |
|---|---|
| 처음 몇 번의 질문만 느리다 | 벡터 검색을 설치했다면 첫 검색 때 모델을 불러옵니다. 정상입니다. |
| 로그에 `Vector search disabled until restart`가 있다 | 모델을 내려받지 못했습니다. 답변은 계속되지만 벡터 검색은 꺼집니다. 네트워크를 확인하고 다시 시작합니다. |
| AI 답변이 나오지 않는다 | `CHATBOT_LLM_API_KEY`가 필요합니다. `ANTHROPIC_API_KEY`만 넣으면 켜지지 않습니다. |
| 메모리가 부족하다 | `GUNICORN_WORKERS`를 줄입니다. |
