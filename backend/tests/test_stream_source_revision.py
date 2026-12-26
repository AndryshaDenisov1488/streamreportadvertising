import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

from app.services import ffkm_stream_push as push


def test_snapshot_is_ordered_before_network_and_preserves_clear(monkeypatch):
    calls = []
    event = SimpleNamespace(id=uuid4(), ffkm_admin_tournament_id=37, days=[])
    revisions = iter((109, 110))

    class Snapshot:
        @asynccontextmanager
        async def begin(self):
            calls.append("begin")
            yield
            calls.append("commit")

        async def execute(self, query):
            sql = str(query)
            if "pg_advisory_xact_lock" in sql:
                calls.append("lock")
                return None
            if "txid_current()" in sql:
                calls.append("revision")
                return SimpleNamespace(scalar_one=lambda: next(revisions))
            calls.append("read")
            assert "JOIN" in sql
            return SimpleNamespace(unique=lambda: SimpleNamespace(scalar_one_or_none=lambda: event))

    @asynccontextmanager
    async def session(**kwargs):
        assert kwargs["expire_on_commit"] is False
        yield Snapshot()

    monkeypatch.setattr(push, "AsyncSession", session)
    caller = SimpleNamespace(bind=object())
    first, second = [asyncio.run(push.build_ffkm_stream_webhook_body(caller, event.id)) for _ in range(2)]
    assert calls == ["begin", "lock", "revision", "read", "commit"] * 2
    assert first["payload"]["source_revision"] == "109"
    assert second["payload"]["source_revision"] == "110"
    assert second["payload"]["online_stream_url"] is None
    assert second["payload"]["online_stream_schedule"] == []
    assert first["idempotency_key"] != second["idempotency_key"]
