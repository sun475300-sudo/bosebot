"""임베딩 모델의 지연 로드와 로드 실패 처리 테스트. 모델은 가짜로 바꿔 실행한다."""

import pytest

import src.vector_search as vector_search
from src.chatbot import BondedExhibitionChatbot
from src.vector_search import VectorSearchEngine

np = pytest.importorskip("numpy")

FAQ = [
    {"id": "A", "question": "반입 방법", "answer": "신고합니다.", "keywords": ["반입"]},
    {"id": "B", "question": "판매 가능", "answer": "면허가 필요합니다.", "keywords": ["판매"]},
]


class FakeModel:
    """'판매'가 들어 있는지만 구분하는 2차원 임베딩."""

    loads = 0

    def __init__(self, name):
        FakeModel.loads += 1

    def encode(self, texts, **kwargs):
        if isinstance(texts, str):
            return self._vector(texts)
        return np.array([self._vector(t) for t in texts])

    @staticmethod
    def _vector(text):
        return np.array([0.0, 1.0]) if "판매" in text else np.array([1.0, 0.0])


@pytest.fixture
def use_model(monkeypatch):
    def _use(factory):
        FakeModel.loads = 0
        monkeypatch.setattr(vector_search, "np", np)
        monkeypatch.setattr(vector_search, "HAS_EMBEDDINGS", True)
        monkeypatch.setattr(vector_search, "SentenceTransformer", factory)

    return _use


def test_model_loads_once_on_first_search(use_model):
    use_model(FakeModel)
    engine = VectorSearchEngine(FAQ)
    assert FakeModel.loads == 0

    assert engine.find_best_match("판매", top_k=1)[0]["item"]["id"] == "B"
    engine.find_best_match("반입")
    assert FakeModel.loads == 1


def test_empty_faq_never_loads_model(use_model):
    use_model(FakeModel)
    assert VectorSearchEngine([]).find_best_match("판매") == []
    assert FakeModel.loads == 0


def test_chatbot_keeps_answering_when_model_cannot_load(use_model):
    def unavailable(name):
        raise OSError("model download failed")

    use_model(unavailable)
    chatbot = BondedExhibitionChatbot()
    assert chatbot.vector_search_enabled is True

    assert chatbot.process_query("오늘 날씨 어때?")
    assert chatbot.vector_search_enabled is False
