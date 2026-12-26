# 기술 문서

README에서 옮긴 개발자용 설명입니다. 처음이라면 [README](../README.md)부터 읽어 주세요.

## 매칭 정확도

2026-12-26에 벡터 검색을 설치하지 않은 상태로 다시 재면 Top-1 99%, Top-3 100%입니다. 질문 100개짜리 시험지(`data/golden_testset.json`)를 기준으로 한 값이라 실제 질문의 정답률과는 다릅니다.

```bash
python -m pytest tests/e2e/test_faq_matching_accuracy.py -s
```

### 2026-05-10 결과

| 카테고리 | Top-1 | 결과 |
|----------|-------|------|
| CONTACT | 10/10 (100%) | OOOOOOOOOO |
| DISPLAY_USE | 10/10 (100%) | OOOOOOOOOO |
| DOCUMENTS | 10/10 (100%) | OOOOOOOOOO |
| FOOD_TASTING | 10/10 (100%) | OOOOOOOOOO |
| GENERAL | 10/10 (100%) | OOOOOOOOOO |
| IMPORT_EXPORT | 10/10 (100%) | OOOOOOOOOO |
| LICENSE | 10/10 (100%) | OOOOOOOOOO |
| PENALTIES | 10/10 (100%) | OOOOOOOOOO |
| SALES | 10/10 (100%) | OOOOOOOOOO |
| SAMPLE | 10/10 (100%) | OOOOOOOOOO |
| **전체** | **100/100 (100%)** | |

### 정확도 개선 이력

| 버전 | Top-1 | Top-3 | 주요 변경 |
|------|-------|-------|-----------|
| 초기 (Flask 순차 fallback) | ~70% | ~84% | 키워드→TF-IDF→BM25 순차 매칭 |
| Phase 3 (앙상블 도입) | 84% | 91% | 5개 신호 병렬 WeightedSum 융합 |
| Phase 6 (VectorSignal 추가) | 87% | 93% | sentence-transformers 벡터 신호 |
| Precision Fix 1 | 88% | 96% | 키워드 97개·변형 58개 추가, variant hard-lock |
| **Alias 확장 (2026-05-10)** | **100%** | **100%** | `_build_variant_aliases` + 12개 쿼리 등록 |

---

## API 엔드포인트 (FastAPI `/api/v1/`)

| 메서드 | 경로 | 설명 |
|--------|------|------|
| POST | `/api/v1/chat` | 질문 처리 (앙상블 매칭) |
| GET | `/api/v1/health` | 헬스체크 |
| GET | `/api/v1/faq` | FAQ 목록 |
| POST | `/api/v1/feedback` | 피드백 저장 |
| GET | `/api/v1/admin/stats` | 통계 (JWT 필요) |
| GET | `/api/v1/admin/faq` | FAQ 관리 (JWT 필요) |
| GET | `/api/v1/admin/matching/explain` | 앙상블 신호 설명 |

---

## 핵심 기능

| 기능 | 설명 |
|------|------|
| 앙상블 FAQ 매칭 | 5개 신호 병렬 점수 → 가중합 융합  |
| Hard-lock 매칭 | 정확 별칭·변형 ≥0.92 → 앙상블 우회 즉시 응답 |
| Confidence 게이팅 | ≥0.55 직접 답변 · 0.35~0.55 명확화 · <0.35 담당 기관 안내 |
| 한국어 NLP | 형태소 토크나이저 + 동의어 사전 + 오타 교정 |
| 벡터 시맨틱 검색 | sentence-transformers (미설치 시 graceful degrade) |
| 멀티턴 대화 | 세션 기반 확인 질문, 30분 만료 |
| 에스컬레이션 | 5개 규칙 기반 전문 담당자 연결 |
| 구조화 로깅 | structlog + request-id contextvar |
| 카카오톡 연동 | 오픈빌더 스킬 서버 |
| JWT 인증 | 관리자 로그인, 역할 기반 접근 제어 |
| Prometheus 메트릭 | 요청 카운터, 신호별 히스토그램 |

---

## 시스템 아키텍처

```mermaid
flowchart TB
    A["사용자 질문"] --> PRE["전처리\n오타교정 + 동의어 확장"]
    PRE --> CLS["의도 분류기\n(12카테고리)"]
    PRE --> ESC{"에스컬레이션?"}
    CLS --> RET["FAQRetriever\n앙상블 매칭"]

    subgraph SIG["5개 신호 병렬 실행"]
        S1["키워드 0.15"]
        S2["TF-IDF 0.20"]
        S3["BM25 0.25"]
        S4["변형 0.15"]
        S5["벡터 0.25"]
    end

    RET --> SIG
    SIG --> FUS["WeightedSum 융합"]
    FUS --> GATE{"Confidence 게이팅"}

    GATE -->|"≥ 0.55"| ANS["직접 답변"]
    GATE -->|"0.35~0.55"| CLA["명확화 요청"]
    GATE -->|"< 0.35"| LLM["안내 문구\n(담당 기관 연결)"]
    ESC -->|Yes| ESC_ANS["담당자 연결"]

    ANS --> OUT["ChatResponse (Pydantic v2)"]
    CLA --> OUT
    LLM --> OUT
    ESC_ANS --> OUT

    style A fill:#1565C0,color:#fff
    style PRE fill:#00695C,color:#fff
    style RET fill:#E65100,color:#fff
    style SIG fill:#4A148C,color:#fff
    style FUS fill:#6A1B9A,color:#fff
    style GATE fill:#FF6F00,color:#fff
    style ANS fill:#1B5E20,color:#fff
    style OUT fill:#1565C0,color:#fff
```

---

## 앙상블 신호 가중치

| 신호 | 가중치 | 설명 |
|------|--------|------|
| BM25 | 0.25 | 용어 빈도 기반 랭킹 |
| 벡터 | 0.25 | 의미론적 임베딩 유사도 |
| TF-IDF | 0.20 | 역문서 빈도 유사도 |
| 변형 | 0.15 | 변형 질문 직접 매칭 |
| 키워드 | 0.15 | 키워드 토큰 오버랩 |

가중치는 `config/matching.yaml`에서 조정 가능합니다.

---

## FAQ 매칭 품질 개선 방법

매칭이 부정확할 때 다음 순서로 점검하세요.

### A. `data/faq.json` — 키워드 보강

```json
{
  "id": "AR",
  "keywords": ["운영인", "운영자", "운영 요건", "참가 자격"]
}
```

### B. `data/question_variants.json` — 변형 질문 추가

```json
{
  "faq_id": "AR",
  "variants": ["보세전시장 운영인이 되려면?", "운영인 요건이 뭐야?"]
}
```

### C. `config/matching.yaml` — 앙상블 가중치 조정

```yaml
weights:
  keyword: 0.15
  tfidf: 0.20
  bm25: 0.25
  variant: 0.15
  vector: 0.25
thresholds:
  high: 0.55
  medium: 0.35
```

---

## 배포

자세한 절차는 [배포 가이드](DEPLOY_GUIDE.md)와 [운영 안내서](RUNBOOK.md)에 있습니다.

### gunicorn + nginx (프로덕션)

```bash
pip install gunicorn uvicorn[standard]
gunicorn app.main:app -w 2 -k uvicorn.workers.UvicornWorker --bind 0.0.0.0:8001
```

### systemd 서비스 등록

```bash
sudo tee /etc/systemd/system/bonded-chatbot.service << 'EOF'
[Unit]
Description=Bonded Exhibition Chatbot (FastAPI)
After=network.target

[Service]
WorkingDirectory=/opt/bonded-chatbot
ExecStart=/opt/bonded-chatbot/.venv/bin/gunicorn app.main:app \
  -w 2 -k uvicorn.workers.UvicornWorker --bind 0.0.0.0:8001
Restart=always
RestartSec=5
Environment=JWT_SECRET=your-secret-here
Environment=LOG_LEVEL=INFO

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload && sudo systemctl enable --now bonded-chatbot
```

### 배포 체크리스트

- [ ] `JWT_SECRET` 랜덤 64자로 교체
- [ ] `DEBUG=false` 확인
- [ ] 방화벽 8001 포트 오픈 (또는 nginx 80/443 경유)
- [ ] `logs/` 디렉터리 쓰기 권한 확인
- [ ] `pip install -r requirements.txt` 완료

---

## 핵심 법적 근거

| 법령 | 조문 | 내용 |
|------|------|------|
| 관세법 | 제190조 | 보세전시장 정의 |
| 관세법 | 제161조 | 견본품 반출 (세관장 허가) |
| 관세법 | 제269조 | 밀수출입죄 |
| 관세법 | 제183조 | 보세창고 |
| 관세법 시행령 | 제101조 | 판매용품의 면허전 사용금지 |
| 관세법 시행령 | 제102조 | 직매된 전시용품의 통관전 반출금지 |
| 관세법 | 제226조 | 세관장확인 |
| 관세청 고시 | 제2026-15호 | 보세전시장 운영에 관한 고시 |

---

## 기술 스택

| 분야 | 기술 |
|------|------|
| Backend (신규) | Python 3.11, FastAPI, uvicorn, Pydantic v2, structlog |
| Backend (레거시) | Flask, gunicorn |
| 앙상블 매칭 | BM25, TF-IDF, 벡터(sentence-transformers), 변형, 키워드 |
| NLP | 형태소 토크나이저, 동의어 사전, 레벤슈타인 거리 교정 |
| DB | aiosqlite (비동기 SQLite) |
| 인증 | JWT (HS256) |
| 배포 | Docker, docker-compose, nginx |
| CI/CD | GitHub Actions |
| 모니터링 | Prometheus, Grafana, Slack 알림 |
| 테스트 | pytest (단위/통합/E2E) |
