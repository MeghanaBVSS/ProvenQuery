import pytest

from querypilot import security
from querypilot.benchmark.queries import QUERIES
from querypilot.config import Env, env
from querypilot.sqlanalysis.validator import validate_select


def test_suite_is_large_varied_and_valid() -> None:
    assert len(QUERIES) >= 50
    assert len({q.key for q in QUERIES}) == len({q.sql for q in QUERIES}) == len(QUERIES)
    assert len({q.category for q in QUERIES}) >= 8
    assert sum(bool(q.trap) for q in QUERIES) >= 10
    for q in QUERIES:
        validate_select(q.sql)


def test_secrets_are_encrypted_at_rest() -> None:
    sealed = security.encrypt("hunter2")
    assert "hunter2" not in str(sealed) and security.decrypt(sealed) == "hunter2"


def test_production_refuses_the_development_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QP_ENVIRONMENT", "production")
    monkeypatch.setenv("QP_SECRET_KEY", "dev-only-secret-change-me")
    env.cache_clear()
    try:
        with pytest.raises(RuntimeError):
            env()
        assert Env().environment == "production"
    finally:
        env.cache_clear()
