"""ChatLogger.rotate 보존 기간 정리 테스트."""

from datetime import datetime, timedelta

import pytest

from src.logger_db import ChatLogger


@pytest.fixture
def chat_logger(tmp_path):
    logger = ChatLogger(db_path=str(tmp_path / "chat_logs.db"))
    yield logger
    logger.close()


def _log_at(logger, query, days_ago):
    logger.log_query(query)
    stamp = (datetime.now() - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")
    conn = logger._get_conn()
    conn.execute("UPDATE chat_logs SET timestamp = ? WHERE query = ?", (stamp, query))
    conn.commit()


def test_rotate_deletes_only_expired_rows(chat_logger):
    _log_at(chat_logger, "오래된 질문", 91)
    _log_at(chat_logger, "최근 질문", 89)

    assert chat_logger.rotate(retention_days=90)["deleted"] == 1
    assert [r["query"] for r in chat_logger.get_recent_logs()] == ["최근 질문"]


def test_rotate_shrinks_file(chat_logger):
    for i in range(300):
        _log_at(chat_logger, f"{i}" + "가" * 500, 100)

    result = chat_logger.rotate()
    assert result["deleted"] == 300
    assert result["after_size_bytes"] < result["before_size_bytes"]


def test_rotate_rejects_period_that_would_delete_everything(chat_logger):
    chat_logger.log_query("질문")
    with pytest.raises(ValueError):
        chat_logger.rotate(retention_days=0)
    assert len(chat_logger.get_recent_logs()) == 1
