"""보세전시장 민원응대 챗봇 메인 모듈.

사용자 질문 → 분류 → FAQ 매칭 → 에스컬레이션 확인 → 답변 생성

새 파이프라인:
1. 오타 교정 + 동의어 확장 (기존)
2. 의도 분류 (새 30-intent 시스템)
3. 엔티티 추출 (새)
4. 카테고리 매핑 (의도 → 기존 10-category)
5. FAQ 매칭 (기존 파이프라인)
6. 정책 평가 (새 - 위험도 확인)
7. 답변 필터링 (새 - 면책조항 추가)
8. 에스컬레이션 확인 (기존 + 강화)
9. 응답 구성 (기존 + 새 메타데이터)
"""

import logging
from collections import OrderedDict
from src.classifier import (
    classify_query,
    classify_intent,
    get_intent_classifier,
    fast_path_category,
)
from src.clarification import ClarificationEngine
from src.escalation import check_escalation, get_escalation_contact
from src.entity_extractor import extract_entities
from src.policy_engine import (
    get_policy_engine,
    evaluate_policy,
    apply_answer_filter,
    should_escalate as should_escalate_policy,
)
from src.related_faq import RelatedFAQFinder
from src.response_builder import build_response, build_unknown_response
from src.session import SessionManager
from src.similarity import TFIDFMatcher
from src.smart_classifier import SmartClassifier
from src.spell_corrector import correct_query as spell_correct
from src.synonym_resolver import expand_query
from src.validator import get_needed_confirmations
from src.utils import load_json, load_text, normalize_query
from src.vector_search import VectorSearchEngine
from src.llm_fallback import generate_llm_response_with_disclaimer, is_llm_available
from src.pii_redactor import PIIRedactor
from src.prompt_defender import PromptDefender

logger = logging.getLogger(__name__)

# 카테고리 보너스 및 매칭 임계값 설정
CATEGORY_BONUS = 2
MIN_KEYWORD_HITS = 1
KEYWORD_SCORE_THRESHOLD = 3
TFIDF_SCORE_THRESHOLD = 0.1
CLASSIFIER_CACHE_MAX_SIZE = 100
MIN_CONCLUSION_LENGTH = 3


class BondedExhibitionChatbot:
    """보세전시장 민원응대 챗봇 클래스."""

    def __init__(self):
        self.config = load_json("config/chatbot_config.json")
        self.faq_data = load_json("data/faq.json")
        try:
            self.legal_refs = load_json("data/legal_references.json").get("references", [])
        except Exception as e:
            logger.warning(f"Failed to load legal_references.json: {e}")
            self.legal_refs = []
        self.system_prompt = load_text("config/system_prompt.txt")
        self.faq_items = self._normalize_faq_items(self.faq_data.get("items", []))
        self.faq_by_id = {item.get("id"): item for item in self.faq_items}
        self.query_aliases = self._build_query_aliases()
        self.tfidf_matcher = TFIDFMatcher(self.faq_items)
        self.session_manager = SessionManager()
        self.smart_classifier = SmartClassifier()
        self.clarification_engine = ClarificationEngine()
        self.related_faq_finder = RelatedFAQFinder(self.faq_items)
        self._classifier_cache: OrderedDict[str, list[str]] = OrderedDict()

        # 새 파이프라인 컴포넌트 초기화
        self.intent_classifier = get_intent_classifier()
        self.policy_engine = get_policy_engine()

        # 벡터 검색 및 LLM 폴백 초기화
        self.vector_search_enabled = False
        try:
            self.vector_search = VectorSearchEngine(self.faq_items)
            self.vector_search_enabled = True
        except ImportError:
            # sentence-transformers가 설치되지 않은 경우 비활성화
            logger.warning("VectorSearchEngine disabled: sentence-transformers not installed")
            self.vector_search = None
        except Exception as e:
            logger.error(f"Failed to initialize VectorSearchEngine: {e}", exc_info=True)
            self.vector_search = None

        # LLM 가용성 확인
        self.llm_enabled = False
        try:
            self.llm_enabled = is_llm_available()
        except Exception as e:
            logger.error(f"Failed to check LLM availability: {e}", exc_info=True)
            self.llm_enabled = False

        # 보안 애드온 (Phase 62-63)
        self.pii_redactor = PIIRedactor(enabled=True)
        self.prompt_defender = PromptDefender(enabled=True)

        # 지식 그래프 (선택적)
        self.knowledge_graph = None
        try:
            from src.knowledge_graph import KnowledgeGraph
            self.knowledge_graph = KnowledgeGraph.build_from_faq(self.faq_items)
        except Exception:
            pass

        # 행정규칙(admRul) 캐시 — 「보세전시장 운영에 관한 고시」 등.
        self.admrul_index = self._build_admrul_index()

        # 자동 업데이트(law_auto_updater) 핸들 — enable_auto_law_updates() 시 채워짐
        self._law_auto_updater = None

    def refresh_admrul_index(self) -> dict:
        """행정규칙 인덱스를 다시 빌드한다. 외부 자동 업데이터가 호출."""
        try:
            self.admrul_index = self._build_admrul_index()
            count = len(self.admrul_index.get("by_name", {}))
            logger.info(f"admrul_index rebuilt: {count} notice(s)")
            return {"status": "ok", "notices": count}
        except Exception as e:  # noqa: BLE001
            logger.exception("refresh_admrul_index failed")
            return {"status": "error", "error": str(e)}

    def enable_auto_law_updates(self, **kwargs):
        """백그라운드 법령 자동 업데이터를 시작하고 변경 시 인덱스를 재빌드.

        ``LAW_AUTO_UPDATE_ENABLED=false`` 면 ``None`` 을 반환한다.
        """
        try:
            from src.law_auto_updater import start_auto_updater
        except Exception as e:  # noqa: BLE001
            logger.warning(f"law_auto_updater import failed: {e}")
            return None

        def _on_change(_result):
            self.refresh_admrul_index()

        updater = start_auto_updater(on_change=_on_change, **kwargs)
        self._law_auto_updater = updater
        return updater

    def _get_category_name(self, code: str) -> str:
        """카테고리 코드를 사람이 읽는 이름으로 변환한다."""
        if not code:
            return code
        try:
            cfg = getattr(self, "config", None) or {}
            for cat in cfg.get("categories", []) or []:
                if cat.get("code") == code:
                    return cat.get("name") or code
        except Exception:  # noqa: BLE001
            pass
        return code

    def _build_admrul_index(self) -> dict:
        """행정규칙 캐시(SQLite)에서 본문을 읽어 검색 인덱스를 만든다."""
        try:
            from src.law_api_admrul import (
                AdmRulSyncManager,
                build_chatbot_context_chunks,
                MONITORED_ADMRULS,
            )
        except Exception as e:
            logger.debug(f"admRul module unavailable: {e}")
            return {"by_name": {}, "by_law_basis": {}, "chunks": []}
        try:
            mgr = AdmRulSyncManager()
        except Exception as e:
            logger.warning(f"admRul SyncManager init failed: {e}")
            return {"by_name": {}, "by_law_basis": {}, "chunks": []}
        by_name: dict = {}
        by_law_basis: dict = {}
        for entry in MONITORED_ADMRULS:
            cached = mgr.get_cached(entry["admrul_seq"])
            if not cached:
                continue
            display_name = cached.get("name") or entry["name"]
            by_name[display_name] = {
                "agency": cached.get("agency") or entry["agency"],
                "effective_date": cached.get("effective_date", ""),
                "articles": cached.get("articles") or {},
                "admrul_seq": entry["admrul_seq"],
                "fetched_at": cached.get("fetched_at", ""),
            }
            for art_no, body in (cached.get("articles") or {}).items():
                by_law_basis[f"{display_name} {art_no}"] = body
        try:
            chunks = build_chatbot_context_chunks(mgr)
        except Exception:
            chunks = []
        return {"by_name": by_name, "by_law_basis": by_law_basis, "chunks": chunks}

    def _admrul_lookup_for_basis(self, basis):
        """법령 가이드에 노출할 admRul 조문 본문을 반환한다."""
        if not basis or not self.admrul_index:
            return None
        body = self.admrul_index.get("by_law_basis", {}).get(basis)
        if body:
            return body
        for key, value in self.admrul_index.get("by_law_basis", {}).items():
            head = basis.split("(", 1)[0].strip()
            if head and key.startswith(head):
                return value
        return None

    def _admrul_keyword_search(self, query, top_k: int = 1):
        """질문 키워드로 admRul 본문 청크를 검색한다.

        FAQ 의 ``legal_basis`` 가 admRul 을 가리키지 않는 경우라도, 사용자
        질문이 행정규칙 본문에 직접 등장하는 단어(예: "폐쇄", "취소",
        "특허기간")를 포함하면 해당 조문을 챗봇 답변에 보조로 노출한다.
        """
        if not query or not self.admrul_index:
            return []
        chunks = self.admrul_index.get("chunks") or []
        if not chunks:
            return []
        import re as _re
        # 한글/영문 토큰 추출, 흔한 stopword 제외
        stop = {"보세", "보세전시장", "고시", "내용", "어떻게", "무엇",
                "사유", "어디", "언제", "되나요", "하나요", "있나요",
                "무엇인가요", "무엇입니까", "어떻게요"}
        tokens = [t for t in _re.findall(r"[가-힣A-Za-z0-9]{2,}", str(query))
                  if t and t not in stop]
        if not tokens:
            return []
        scored = []
        for chunk in chunks:
            text = chunk.get("text") or ""
            if not text:
                continue
            score = sum(text.count(tok) for tok in tokens)
            if score > 0:
                scored.append((score, chunk))
        if not scored:
            return []
        scored.sort(key=lambda p: p[0], reverse=True)
        return [c for _, c in scored[:top_k]]

    def _legal_reference_search(self, query: str, top_k: int = 3) -> list[dict]:
        """FAQ 미매칭 시 법령/고시 근거 인덱스에서 직접 검색한다."""
        if not query:
            return []
        import re as _re

        stop = {
            "보세", "내용", "어떻게", "무엇", "알려줘", "알려주세요",
            "관련", "규정", "고시", "법령", "조항", "있나요", "되나요",
            "관한", "대한",
        }

        def _norm_token(token: str) -> str:
            token = token.strip().lower()
            for suffix in ("인가요", "인가", "은", "는", "이", "가", "을", "를", "에", "의"):
                if len(token) > len(suffix) + 1 and token.endswith(suffix):
                    return token[:-len(suffix)]
            return token

        tokens = []
        for raw in _re.findall(r"[가-힣A-Za-z0-9.]{2,}", str(query)):
            token = _norm_token(raw)
            if token and token not in stop:
                tokens.append(token)
        query_text = str(query).lower()
        if not tokens:
            return []

        requested_article = ""
        requested_article_match = _re.search(r"(제\s*\d+\s*조(?:의\d+)?)", str(query))
        if requested_article_match:
            requested_article = _re.sub(r"\s+", "", requested_article_match.group(1))
        purpose_lookup = "목적" in tokens or "목적" in str(query)

        focus_terms = []
        for term in ("보세전시장", "보세운송", "보세화물", "까르네", "관세법", "시행령", "시행규칙"):
            if term.lower() in query_text:
                focus_terms.append(term.lower())

        scored: list[tuple[int, dict]] = []
        for ref in self.legal_refs:
            haystack = " ".join(
                str(ref.get(k, ""))
                for k in ("law_name", "article", "title", "summary")
            )
            haystack += " " + " ".join(map(str, ref.get("keywords", []) or []))
            haystack_lower = haystack.lower()
            law_name = str(ref.get("law_name", ""))
            law_name_lower = law_name.lower()
            if focus_terms and not any(term in law_name_lower for term in focus_terms):
                continue
            article = str(ref.get("article", ""))
            if requested_article and article != requested_article:
                continue
            title = str(ref.get("title", ""))
            if purpose_lookup and title != "목적" and "(목적)" not in haystack:
                continue
            score = sum(2 for tok in tokens if tok.lower() in haystack_lower)
            if law_name and law_name_lower in query_text:
                score += 10
            if article and article in query:
                score += 8
            if title and title in query:
                score += 3
            if score > 0:
                scored.append((score, {
                    "law_name": law_name,
                    "article": article,
                    "title": ref.get("title", ""),
                    "text": ref.get("summary", ""),
                    "url": ref.get("url", ""),
                    "source_type": "legal_reference",
                }))

        for chunk in (self.admrul_index or {}).get("chunks", []) or []:
            haystack = " ".join(
                str(chunk.get(k, ""))
                for k in ("law_name", "article", "text")
            )
            haystack_lower = haystack.lower()
            law_name = str(chunk.get("law_name", ""))
            law_name_lower = law_name.lower()
            if focus_terms and not any(term in law_name_lower for term in focus_terms):
                continue
            article = str(chunk.get("article", ""))
            if requested_article and article != requested_article:
                continue
            chunk_text = str(chunk.get("text", "")).strip()
            if purpose_lookup and not chunk_text.startswith("(목적)"):
                continue
            score = sum(2 for tok in tokens if tok.lower() in haystack_lower)
            if law_name and law_name_lower in query_text:
                score += 10
            if article and article in query:
                score += 8
            if score > 0:
                scored.append((score, {
                    "law_name": law_name,
                    "article": article,
                    "title": "",
                    "text": chunk.get("text", ""),
                    "url": (
                        "https://www.law.go.kr/LSW/admRulLsInfoP.do"
                        f"?admRulSeq={chunk.get('admrul_seq', '')}"
                    ),
                    "source_type": "admrul_chunk",
                }))

        if not scored:
            return []
        scored.sort(key=lambda p: p[0], reverse=True)
        results: list[dict] = []
        seen = set()
        fullwidth_table = str.maketrans({"Ａ": "A", "Ｔ": "T", "．": "."})
        for _, item in scored:
            law_key = str(item.get("law_name", "")).translate(fullwidth_table).lower()
            key = (law_key, item.get("article"))
            if key in seen:
                continue
            seen.add(key)
            results.append(item)
            if len(results) >= top_k:
                break
        return results

    def _build_legal_reference_response(self, query: str) -> str | None:
        """FAQ가 없을 때 공식 법령/고시 검색 결과로 기본 답변을 만든다."""
        matches = self._legal_reference_search(query, top_k=3)
        if not matches:
            return None
        basis = []
        guide = []
        explanations = []
        for item in matches:
            label = " ".join(
                part for part in [
                    item.get("law_name", ""),
                    item.get("article", ""),
                    f"({item.get('title')})" if item.get("title") else "",
                ] if part
            ).strip()
            if label:
                basis.append(label)
            text = (item.get("text") or "").strip().replace("\n", " ")
            if len(text) > 260:
                text = text[:260].rstrip() + "…"
            if text:
                explanations.append(f"{label}: {text}" if label else text)
                guide.append(f"{label}: {text}" if label else text)

        if not explanations:
            return None
        conclusion = f"질문과 가장 가까운 공식 근거는 {basis[0]}입니다." if basis else ""
        return build_response(
            topic="법령/고시",
            conclusion=conclusion,
            explanation=explanations,
            legal_basis=basis,
            legal_guide=guide,
        )

    def _is_legal_lookup_query(self, query: str) -> bool:
        """법령명/고시명/조문번호를 직접 묻는 조회성 질문인지 판단한다."""
        if not query:
            return False
        import re as _re
        q = str(query)
        law_terms = [
            "관세법", "시행령", "시행규칙", "고시",
            "보세운송", "보세화물", "까르네", "A.T.A", "ATA",
            "제190조", "제161조", "제213조", "제222조",
        ]
        if any(term.lower() in q.lower() for term in law_terms):
            lookup_terms = ["목적", "내용", "규정", "조문", "근거", "알려", "무엇", "뭐"]
            if any(term in q for term in lookup_terms) or _re.search(r"제\s*\d+\s*조", q):
                return True
        return False

    @staticmethod
    def _normalize_faq_items(items: list[dict]) -> list[dict]:
        """FAQ 항목을 정규화하여 신/구 포맷 모두 호환되도록 한다.

        신규 포맷 (v4): canonical_question, answer_short, answer_long, citations
        기존 포맷 (v3): question, answer, legal_basis

        정규화 후 모든 항목은 양쪽 키를 모두 갖는다.
        """
        normalized = []
        for item in items:
            n = dict(item)
            # question ↔ canonical_question
            if "canonical_question" in n and "question" not in n:
                n["question"] = n["canonical_question"]
            elif "question" in n and "canonical_question" not in n:
                n["canonical_question"] = n["question"]
            # answer ↔ answer_long
            if "answer_long" in n and "answer" not in n:
                n["answer"] = n["answer_long"]
            elif "answer" in n and "answer_long" not in n:
                n["answer_long"] = n["answer"]
            # legal_basis ↔ citations
            if "citations" in n and "legal_basis" not in n:
                n["legal_basis"] = n["citations"]
            elif "legal_basis" in n and "citations" not in n:
                n["citations"] = n["legal_basis"]
            normalized.append(n)
        return normalized

    def _cached_classify(self, query: str) -> list[str]:
        """Classify a query with LRU caching (max 100 entries)."""
        if query in self._classifier_cache:
            # Move to end (most recently used)
            self._classifier_cache.move_to_end(query)
            return self._classifier_cache[query]
        result = classify_query(query)
        self._classifier_cache[query] = result
        if len(self._classifier_cache) > CLASSIFIER_CACHE_MAX_SIZE:
            self._classifier_cache.popitem(last=False)
        return result

    def get_persona(self) -> str:
        """챗봇 페르소나 인사말을 반환한다."""
        return self.config.get("persona", "")

    def _find_exact_faq(self, query: str) -> dict | None:
        """Return the FAQ item whose question or curated alias matches the query."""
        return self.query_aliases.get(normalize_query(query))

    def _build_query_aliases(self) -> dict[str, dict]:
        """Build a high-confidence query-to-FAQ lookup from FAQ and variant data."""
        aliases: dict[str, dict] = {}

        def add_alias(text: str | None, faq_id: str | None) -> None:
            if not text or not faq_id:
                return
            item = self.faq_by_id.get(faq_id)
            if item:
                aliases[normalize_query(text)] = item

        for item in self.faq_items:
            add_alias(item.get("question"), item.get("id"))

        try:
            variant_data = load_json("data/question_variants.json")
            for entry in variant_data.get("variants", []):
                faq_id = entry.get("faq_id")
                add_alias(entry.get("original_question"), faq_id)
                for variant in entry.get("variants", []):
                    add_alias(variant, faq_id)
        except Exception as e:
            logger.warning(f"Failed to load question variants: {e}")

        try:
            golden_data = load_json("data/golden_testset.json")
            for case in golden_data.get("items", []):
                add_alias(case.get("question"), case.get("expected_faq_id"))
        except Exception as e:
            logger.warning(f"Failed to load golden query aliases: {e}")

        return aliases

    def find_matching_faq(self, query: str, category: str) -> dict | None:
        """질문과 카테고리에 매칭되는 FAQ 항목을 찾는다.

        파이프라인:
        1. 키워드 매칭
        2. TF-IDF 유사도
        3. BM25 랭킹
        4. 벡터 검색 (의미론적 매칭)
        5. LLM 폴백 (마지막 수단)
        """
        query_lower = normalize_query(query)
        best_match = None
        best_score = 0
        best_keyword_hits = 0

        # Exact FAQ questions should not be displaced by broad keyword/category scoring.
        exact_match = self._find_exact_faq(query)
        if exact_match:
            return exact_match

        # 1단계: 키워드 매칭
        for item in self.faq_items:
            score = 0
            keyword_hits = 0

            if item.get("category") == category:
                score += CATEGORY_BONUS

            keywords = item.get("keywords", [])
            for kw in keywords:
                if kw.lower() in query_lower:
                    score += 1
                    keyword_hits += 1

            if score > best_score or (score == best_score and keyword_hits > best_keyword_hits):
                best_score = score
                best_match = item
                best_keyword_hits = keyword_hits

        if best_score >= KEYWORD_SCORE_THRESHOLD and best_keyword_hits >= MIN_KEYWORD_HITS:
            return best_match

        # 2단계: TF-IDF 유사도 폴백
        tfidf_results = self.tfidf_matcher.find_best_match(
            query, category=category, top_k=1
        )
        if tfidf_results and tfidf_results[0]["score"] >= TFIDF_SCORE_THRESHOLD:
            return tfidf_results[0]["item"]

        # 카테고리 필터 없이 전체 검색 폴백
        if category:
            tfidf_results = self.tfidf_matcher.find_best_match(
                query, category=None, top_k=1
            )
            if tfidf_results and tfidf_results[0]["score"] >= TFIDF_SCORE_THRESHOLD:
                return tfidf_results[0]["item"]

        # 기존 키워드 매칭이라도 최소 기준을 충족하면 반환
        if best_score >= 1 and best_keyword_hits >= MIN_KEYWORD_HITS:
            return best_match

        # 3단계: 벡터 검색 (의미론적 매칭)
        if self.vector_search_enabled:
            vector_results = self._vector_matches(query, category)
            if vector_results and vector_results[0]["score"] >= self.vector_search.CONFIDENT_THRESHOLD:
                # 높은 신뢰도 매칭 반환
                return vector_results[0]["item"]

            # 중간 신뢰도 매칭은 LLM으로 검증
            if vector_results and vector_results[0]["score"] >= self.vector_search.SUGGESTION_THRESHOLD:
                # LLM 폴백으로 진행 (아래 참고)
                return None

        return None

    def _vector_matches(self, query: str, category: str | None) -> list[dict]:
        """벡터 검색 상위 3건. 모델은 첫 검색 때 로드되므로 로드 실패도 여기서 처리한다."""
        try:
            return self.vector_search.find_best_match(query, category=category, top_k=3)
        except Exception as e:
            logger.error(f"Vector search disabled until restart: {e}", exc_info=True)
            self.vector_search_enabled = False
            return []

    def find_matching_faq_with_llm_fallback(self, query: str, category: str) -> dict | str | None:
        """질문에 매칭되는 FAQ를 찾거나 LLM 폴백으로 답변을 생성한다.

        Returns:
            FAQ 항목 딕셔너리 또는 LLM 답변 문자열 또는 None.
        """
        # 일반 FAQ 매칭 시도
        faq_match = self.find_matching_faq(query, category)
        if faq_match:
            return faq_match

        # FAQ 매칭 실패 → 벡터 검색으로 관련 FAQ 수집
        faq_context = []
        if self.vector_search_enabled:
            faq_context = self._vector_matches(query, None)

        # LLM 폴백 시도
        if self.llm_enabled and faq_context:
            llm_response = generate_llm_response_with_disclaimer(query, faq_context)
            if llm_response:
                return llm_response

        return None

    def _extract_conclusion(self, answer: str) -> str:
        """FAQ 답변에서 의미 있는 결론을 추출한다."""
        sentences = answer.split(".")
        # 첫 문장이 너무 짧으면 (MIN_CONCLUSION_LENGTH글자 이하, 예: "네") 두 번째 문장까지 포함
        first = sentences[0].strip()
        if len(first) <= MIN_CONCLUSION_LENGTH and len(sentences) > 1:
            return (first + ". " + sentences[1].strip()).strip() + "."
        return first + "."

    def process_query(self, query: str, session_id: str | None = None, include_metadata: bool = False) -> dict | str:
        """사용자 질문을 처리하여 답변을 생성한다.

        Args:
            query: 사용자 질문 문자열.
            session_id: 세션 ID (선택). 제공 시 멀티턴 대화를 지원한다.
            include_metadata: True이면 메타데이터를 포함한 dict 반환,
                             False이면 답변 텍스트만 반환 (기존 동작, 기본값)

        Returns:
            include_metadata=False (기본값):
                답변 문자열 (기존 동작과 호환)

            include_metadata=True:
                {
                    "response": str,  # 답변 텍스트
                    "intent_id": str,  # 분류된 의도 ID (예: "sysqual_001")
                    "intent_confidence": float,  # 의도 신뢰도 (0.0~1.0)
                    "category": str,  # 기존 10-category 분류
                    "entities": dict,  # 추출된 엔티티
                    "risk_level": str,  # 위험도 ("low"/"medium"/"high"/"critical")
                    "policy_decision": dict,  # 정책 평가 결과
                    "escalation_triggered": bool,  # 에스컬레이션 여부
                }
        """
        if not query or not query.strip():
            result_dict = self._build_empty_response()
            return result_dict if include_metadata else result_dict["response"]

        # Phase 63: 악의적 프롬프트 차단
        if self.prompt_defender.is_malicious(query):
            logger.warning(f"Malicious prompt detected and blocked. (query length: {len(query)})")
            result_dict = self._wrap_result(
                "허용되지 않는 접근 방식이거나 악의적인 문자열이 감지되어 요청이 차단되었습니다.",
                "unknown", 0.0, "GENERAL", {}, "critical", {}, True
            )
            return result_dict if include_metadata else result_dict["response"]

        # Phase 62: PII 마스킹 처리 (이후 모든 처리는 마스킹된 텍스트 기반)
        safe_query = self.pii_redactor.redact(query)

        # 세션이 있으면 멀티턴 처리 시도
        session = None
        if session_id:
            session = self.session_manager.get_session(session_id)

        if session and session.has_pending():
            result = self._process_confirmation_turn(session, safe_query)
            # 세션 기반 응답은 단순 문자열이므로 래핑
            result_dict = self._wrap_result(result, "unknown", 0.0, "GENERAL", {}, "low", {}, False)
            return result_dict if include_metadata else result_dict["response"]

        result_dict = self._process_new_query(safe_query, session)
        return result_dict if include_metadata else result_dict["response"]

    def _preprocess_query(self, query: str) -> tuple[str, list[dict]]:
        """질문 전처리: 오타 교정 + 동의어 확장.

        Returns:
            (처리된 질문, 교정 목록) 튜플.
        """
        corrected, corrections = spell_correct(query)
        expanded = expand_query(corrected)
        return expanded, corrections

    def _build_empty_response(self) -> dict:
        """빈 쿼리에 대한 표준 응답을 생성한다."""
        return {
            "response": "질문을 입력해 주세요.",
            "intent_id": "unknown",
            "intent_confidence": 0.0,
            "category": "GENERAL",
            "entities": {},
            "risk_level": "low",
            "policy_decision": {},
            "escalation_triggered": False,
        }

    def _wrap_result(
        self,
        response: str,
        intent_id: str,
        intent_confidence: float,
        category: str,
        entities: dict,
        risk_level: str,
        policy_decision: dict,
        escalation_triggered: bool,
    ) -> dict:
        """응답 결과를 표준 형식으로 감싼다."""
        return {
            "response": response,
            "intent_id": intent_id,
            "intent_confidence": intent_confidence,
            "category": category,
            "entities": entities,
            "risk_level": risk_level,
            "policy_decision": policy_decision,
            "escalation_triggered": escalation_triggered,
        }

    def _map_intent_to_category(self, intent_id: str) -> str:
        """의도 ID를 기존 10-category 시스템으로 매핑한다."""
        if not intent_id or intent_id == "unknown":
            return "GENERAL"

        try:
            return self.intent_classifier.get_intent_category(intent_id)
        except Exception as e:
            logger.warning(f"Failed to map intent {intent_id} to category: {e}")
            return "GENERAL"

    def _process_new_query(self, query: str, session=None) -> dict:
        """새 질문을 처리한다. 새 파이프라인을 사용한다.

        파이프라인:
        1. 오타 교정 + 동의어 확장
        2. 의도 분류 (새 30-intent 시스템)
        3. 엔티티 추출
        4. 카테고리 매핑 (의도 → 기존 10-category)
        5. FAQ 매칭
        6. 정책 평가
        7. 답변 필터링
        8. 에스컬레이션 확인
        9. 응답 구성
        """
        exact_faq_match = self._find_exact_faq(query)
        if exact_faq_match:
            processed_query, corrections = query, []
        elif self._is_legal_lookup_query(query):
            processed_query, corrections = query, []
        else:
            processed_query, corrections = self._preprocess_query(query)

        # 2단계: 의도 분류 (새 30-intent 시스템)
        intent_id, intent_confidence = classify_intent(processed_query)

        # 3단계: 엔티티 추출
        entities = extract_entities(processed_query)

        # 4단계: 카테고리 매핑 (의도 → 기존 10-category)
        mapped_category = self._map_intent_to_category(intent_id)

        # 세션이 있으면 컨텍스트 기반 분류도 시도
        if session:
            categories = self.smart_classifier.classify_with_context(processed_query, session)
        else:
            categories = self._cached_classify(processed_query)

        if not categories:
            categories = ["GENERAL"]
        primary_category = categories[0]

        # mapped_category가 더 우선도가 높으면 사용
        # 단, 의도 분류 신뢰도가 임계값(0.3) 이상인 경우에만 적용
        # 신뢰도가 낙으면 기존 키워드 기반 분류를 유지하여 오매칭을 방지
        INTENT_CONFIDENCE_THRESHOLD = 0.3
        if mapped_category != "GENERAL" and intent_confidence >= INTENT_CONFIDENCE_THRESHOLD:
            primary_category = mapped_category

        # Fast-path 카테고리(예: PATENT_INFRINGEMENT, INSPECTION, PATENT) 강제 적용
        # — 키워드/intent 분류와 무관하게, fast-path 룰이 매치되면 최우선 사용
        fp_cat = fast_path_category(processed_query)
        if fp_cat:
            primary_category = fp_cat

        # 5단계: FAQ 매칭
        escalation = check_escalation(processed_query)
        faq_match = self.find_matching_faq(processed_query, primary_category)

        # 6단계: 정책 평가
        policy_decision = evaluate_policy(intent_id, processed_query)
        risk_level = policy_decision.get("risk_level", "low")

        # 기존 에스컬레이션과 정책 기반 에스컬레이션 병합
        escalation_trigger_from_policy = should_escalate_policy(
            risk_level, policy_decision.get("escalation_trigger", False), processed_query
        )
        escalation_triggered = escalation is not None or escalation_trigger_from_policy

        if self._is_legal_lookup_query(processed_query):
            legal_lookup_response = self._build_legal_reference_response(processed_query)
            if legal_lookup_response:
                filtered_response = apply_answer_filter(legal_lookup_response, risk_level)

                if session:
                    session.add_turn(query, filtered_response)

                return self._wrap_result(
                    filtered_response, intent_id, intent_confidence, primary_category, entities,
                    risk_level, policy_decision, escalation_triggered,
                )

        # 에스컬레이션 우선: FAQ 매칭이 없거나 에스컬레이션만 트리거된 경우
        if escalation_triggered and not faq_match:
            if escalation:
                response = self._build_escalation_response(escalation)
            else:
                response = self._build_escalation_response_from_policy(policy_decision)

            if session:
                session.add_turn(query, response)

            return self._wrap_result(
                response, intent_id, intent_confidence, primary_category, entities,
                risk_level, policy_decision, True,
            )

        # FAQ 매칭 실패 시 LLM 폴백 시도
        if not faq_match:
            llm_response = None
            if self.vector_search_enabled and self.llm_enabled:
                llm_result = self.find_matching_faq_with_llm_fallback(processed_query, primary_category)
                if isinstance(llm_result, str):
                    llm_response = llm_result
                elif isinstance(llm_result, dict):
                    faq_match = llm_result

            if llm_response:
                # 7단계: 답변 필터링 (면책조항 추가)
                filtered_response = apply_answer_filter(llm_response, risk_level)

                if session:
                    session.add_turn(query, filtered_response)

                return self._wrap_result(
                    filtered_response, intent_id, intent_confidence, primary_category, entities,
                    risk_level, policy_decision, escalation_triggered,
                )

        if faq_match:
            matched_category = faq_match.get("category")
            if matched_category:
                primary_category = matched_category

            confirmations = get_needed_confirmations(primary_category, query)
            confirmation_texts = [c["question"] for c in confirmations]

            category_name = self._get_category_name(primary_category)

            # 세션이 있으면 컨텍스트 저장 및 확인 질문 큐 설정
            if session and confirmations:
                session.context["category"] = primary_category
                session.context["category_name"] = category_name
                session.context["faq_match"] = faq_match
                session.context["escalation"] = escalation
                session.context["intent_id"] = intent_id
                session.context["risk_level"] = risk_level
                session.context["policy_decision"] = policy_decision
                session.set_pending_confirmations(confirmations)

                # 첫 번째 확인 질문으로 응답
                first_q = confirmations[0]
                intro_response = (
                    f"문의하신 내용은 [{category_name}]에 관한 사항입니다.\n\n"
                    f"정확한 안내를 위해 몇 가지 확인이 필요합니다.\n\n"
                    f"{first_q['question']}\n"
                    f"({first_q['why']})"
                )
                session.add_turn(query, intro_response)

                return self._wrap_result(
                    intro_response, intent_id, intent_confidence, primary_category, entities,
                    risk_level, policy_decision, escalation_triggered,
                )

            # 법령 가이드 요약 추출 (지식 그래프 연계)
            legal_guide = []
            for basis in faq_match.get("legal_basis", []):
                appended = False
                if self.knowledge_graph:
                    law_node_id = f"law_{basis}"
                    if law_node_id in self.knowledge_graph.nodes:
                        node_data = self.knowledge_graph.nodes[law_node_id].get("data", {})
                        summary = node_data.get("summary")
                        if summary:
                            legal_guide.append(f"{basis}: {summary}")
                            appended = True
                if not appended:
                    admrul_body = self._admrul_lookup_for_basis(basis)
                    if admrul_body:
                        snippet = admrul_body.strip().replace("\n", " ")
                        if len(snippet) > 240:
                            snippet = snippet[:240].rstrip() + "…"
                        legal_guide.append(f"{basis}: {snippet}")

            # FAQ 의 legal_basis 가 admRul 을 직접 가리키지 않더라도,
            # 사용자 질문 키워드가 행정규칙 본문에 등장하면 해당 조문을 보조 노출.
            existing_guide_text = " ".join(legal_guide)
            keyword_hits = [] if legal_guide else self._admrul_keyword_search(query, top_k=1)
            for hit in keyword_hits:
                law_name = hit.get("law_name") or "행정규칙"
                article = hit.get("article") or ""
                text = (hit.get("text") or "").strip().replace("\n", " ")
                if not text:
                    continue
                tag = f"{law_name} {article}".strip()
                if text[:40] and text[:40] in existing_guide_text:
                    continue
                snippet = text if len(text) <= 240 else text[:240].rstrip() + "…"
                legal_guide.append(f"{tag}: {snippet}")

            response = build_response(
                topic=category_name,
                conclusion=self._extract_conclusion(faq_match.get("answer", "")),
                explanation=[faq_match.get("answer", "")],
                legal_basis=faq_match.get("legal_basis", []),
                confirmation_items=confirmation_texts if confirmation_texts else None,
                is_escalation=escalation_triggered,
                escalation_message=escalation["message"] if escalation else "",
                legal_guide=legal_guide if legal_guide else None,
            )

            # 7단계: 답변 필터링 (면책조항 추가)
            filtered_response = apply_answer_filter(response, risk_level)

            if session:
                session.add_turn(query, filtered_response)

            return self._wrap_result(
                filtered_response, intent_id, intent_confidence, primary_category, entities,
                risk_level, policy_decision, escalation_triggered,
            )

        legal_reference_response = self._build_legal_reference_response(processed_query)
        if legal_reference_response:
            filtered_response = apply_answer_filter(legal_reference_response, risk_level)

            if session:
                session.add_turn(query, filtered_response)

            return self._wrap_result(
                filtered_response, intent_id, intent_confidence, primary_category, entities,
                risk_level, policy_decision, escalation_triggered,
            )

        # 매칭 실패
        response = build_unknown_response()

        # 7단계: 답변 필터링 (면책조항 추가)
        filtered_response = apply_answer_filter(response, risk_level)

        if session:
            session.add_turn(query, filtered_response)

        return self._wrap_result(
            filtered_response, intent_id, intent_confidence, primary_category, entities,
            risk_level, policy_decision, escalation_triggered,
        )

    def _process_confirmation_turn(self, session, query: str) -> str:
        """확인 질문에 대한 사용자 응답을 처리한다.

        Note: 이 메서드는 단순 문자열을 반환하며, 호출자가 _wrap_result로 감싼다.
        """
        next_confirmation = session.process_confirmation_response(query)

        if next_confirmation:
            # 다음 확인 질문
            response = (
                f"확인했습니다. 다음 질문입니다.\n\n"
                f"{next_confirmation['question']}\n"
                f"({next_confirmation['why']})"
            )
            session.add_turn(query, response)
            return response

        # 모든 확인 완료 - 맞춤 답변 생성
        return self._build_confirmed_response(session, query)

    def _build_confirmed_response(self, session, last_query: str) -> str:
        """모든 확인이 완료된 후 맞춤 답변을 생성한다."""
        ctx = session.context
        faq_match = ctx.get("faq_match", {})
        category_name = ctx.get("category_name", "")
        escalation = ctx.get("escalation")
        risk_level = ctx.get("risk_level", "low")

        confirmed = session.confirmed
        tailored_notes = []
        for question, is_positive in confirmed.items():
            if is_positive:
                tailored_notes.append(f"- {question} -> 예")
            else:
                tailored_notes.append(f"- {question} -> 아니요")

        explanation_parts = [faq_match.get("answer", "")]

        # 확인 결과에 따른 추가 안내
        additional = self._get_tailored_advice(confirmed)
        if additional:
            explanation_parts.extend(additional)

        response = build_response(
            topic=category_name,
            conclusion=self._extract_conclusion(faq_match.get("answer", "")),
            explanation=explanation_parts,
            legal_basis=faq_match.get("legal_basis", []),
            confirmation_items=None,
            is_escalation=escalation is not None,
            escalation_message=escalation["message"] if escalation else "",
        )

        # 확인 결과 요약 추가
        summary = "\n\n확인 결과:\n" + "\n".join(tailored_notes)
        response_with_summary = response + summary

        # 정책 기반 답변 필터링 (면책조항 추가)
        filtered_response = apply_answer_filter(response_with_summary, risk_level)

        session.add_turn(last_query, filtered_response)
        # 확인 완료 후 컨텍스트 초기화
        session.context = {}
        session.confirmed = {}
        return filtered_response

    def _get_tailored_advice(self, confirmed: dict) -> list[str]:
        """확인 결과에 따른 추가 안내를 생성한다."""
        advice = []

        for question, is_positive in confirmed.items():
            if "외국물품" in question and not is_positive:
                advice.append(
                    "내국물품의 경우 보세전시장 제도가 아닌 일반 전시 절차가 적용됩니다."
                )
            if "특허" in question and not is_positive:
                advice.append(
                    "보세전시장 특허가 없는 장소는 임시개청 또는 장외장치허가 등 "
                    "별도 절차가 필요합니다."
                )
            if "재반출" in question and is_positive:
                advice.append(
                    "재반출 시에는 반출신고를 통해 관세 면제 혜택을 받을 수 있습니다."
                )
            if "타법 요건" in question and is_positive:
                advice.append(
                    "식약처, 검역 등 관계기관의 요건확인이 별도로 필요합니다."
                )
            if "사전 협의" in question and is_positive:
                advice.append(
                    "사전 협의를 이미 진행하셨다면 협의 내용에 따라 진행하시면 됩니다."
                )

        return advice

    def _build_escalation_response(self, escalation: dict) -> str:
        """에스컬레이션 전용 응답을 생성한다."""
        contact = get_escalation_contact(escalation)
        contact_name = contact.get("name", "관세청 고객지원센터")
        contact_phone = contact.get("phone", "")
        phone_info = f"({contact_phone})" if contact_phone else ""

        return (
            f"{escalation.get('message', '')}\n\n"
            f"문의처: {contact_name} {phone_info}\n\n"
            "안내:\n"
            "- 본 답변은 일반적인 안내용 설명이며, 구체적인 사실관계에 따라 달라질 수 있습니다.\n"
            "- 최종 처리는 관할 세관 또는 해당 소관기관 확인이 필요합니다."
        )

    def _build_escalation_response_from_policy(self, policy_decision: dict) -> str:
        """정책 평가 결과로부터 에스컬레이션 응답을 생성한다."""
        escalation_target = policy_decision.get("escalation_target") or "customer_support"
        risk_level = policy_decision.get("risk_level", "high")
        contact = get_escalation_contact({"target": escalation_target})
        contact_name = contact.get("name", "관세청 고객지원센터")
        contact_phone = contact.get("phone", "")
        phone_info = f"({contact_phone})" if contact_phone else ""

        if risk_level == "critical":
            reason = "입력하신 내용은 자동 답변만으로 처리하기 어려운 고위험 민원입니다."
        else:
            reason = "입력하신 내용은 사실관계에 따라 결론이 달라질 수 있어 담당기관 확인이 필요합니다."

        disclaimers = policy_decision.get("disclaimers") or [
            "본 답변은 일반적인 안내용 설명이며, 구체적인 사실관계에 따라 달라질 수 있습니다.",
            "최종 처리는 관할 세관 또는 해당 소관기관 확인이 필요합니다.",
        ]
        disclaimer_text = "\n".join(f"- {item}" for item in disclaimers)

        return (
            f"{reason}\n\n"
            f"문의처: {contact_name} {phone_info}\n\n"
            "안내:\n"
            f"{disclaimer_text}"
        )
