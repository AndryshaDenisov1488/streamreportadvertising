"""Synthetic, in-memory checks. No application database or external clients."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateTable

from app.models import (
    AuditLog, BroadcastSession, Logo, MentionAdjustment, SponsorMention, StreamDay,
    StreamDayAssignment, StreamEvent, StreamEventLogo, User, UserRole,
)
from app.services import stats_service, stream_service
from app.schemas.stream import StreamDayIn, StreamEventUpdate

pytest.importorskip("aiosqlite", reason="install requirements-test.txt")
pytestmark = pytest.mark.asyncio
START = datetime(2026, 11, 29, 20, 45, tzinfo=timezone.utc)


@pytest_asyncio.fixture
async def store(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")
    try:
        # Only the test dialect needs a rendering for the audit payload type.
        compiler = engine.sync_engine.dialect.type_compiler_instance
        monkeypatch.setattr(compiler, "visit_JSONB", lambda *_args, **_kwargs: "JSON", raising=False)
        async with engine.begin() as conn:
            for model in (User, StreamEvent, StreamDay, StreamDayAssignment, BroadcastSession,
                          SponsorMention, MentionAdjustment, Logo, StreamEventLogo, AuditLog):
                await conn.execute(CreateTable(model.__table__))
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            actor = User(email="test@example.invalid", password_hash="test", role=UserRole.OPERATOR)
            event = StreamEvent(title="Synthetic", duration_days=2, start_date=date(2026, 11, 29))
            session.add_all([actor, event])
            await session.flush()
            session.add_all([StreamDay(stream_event_id=event.id, day_index=d) for d in (1, 2)])
            await session.commit()
            yield session, actor, event
    finally:
        await engine.dispose()


def broadcast(event, actor, started=START, ended=None):
    return BroadcastSession(stream_event_id=event.id, operator_id=actor.id, day_index=1,
                            started_at=started, ended_at=ended)


@pytest.mark.parametrize("ended", [True, False])
async def test_edit_mention_must_stay_inside_broadcast(store, monkeypatch, ended):
    session, actor, event = store
    stop = START + timedelta(seconds=300)
    monkeypatch.setattr(stream_service, "utc_now", lambda: stop)
    bs = broadcast(event, actor, ended=stop if ended else None)
    session.add(bs)
    await session.flush()
    mention = SponsorMention(broadcast_session_id=bs.id, original_offset_sec=1,
                             adjusted_offset_sec=1, created_at=START + timedelta(seconds=1))
    session.add(mention)
    await session.commit()
    kwargs = dict(actor=actor, mention_id=mention.id)
    for seconds in (-1, 301, 3600):
        with pytest.raises(HTTPException) as exc:
            await stream_service.update_sponsor_mention(session, **kwargs, new_adjusted_sec=seconds)
        assert exc.value.status_code == 400
    assert await session.scalar(select(SponsorMention.adjusted_offset_sec)) == 1
    assert not await session.scalar(select(MentionAdjustment))
    assert not await session.scalar(select(AuditLog))
    for seconds in (0, 300, 300):
        result = await stream_service.update_sponsor_mention(session, **kwargs, new_adjusted_sec=seconds)
        assert result.adjusted_offset_sec == seconds
        assert await session.scalar(select(SponsorMention.adjusted_offset_sec)) == seconds
    assert len((await session.scalars(select(MentionAdjustment))).all()) == 2


async def test_removing_an_assigned_day_fails_before_deletion(store):
    session, actor, event = store
    session.add(StreamDayAssignment(stream_event_id=event.id, operator_id=actor.id, day_index=2))
    await session.commit()
    with pytest.raises(HTTPException) as exc:
        await stream_service._sync_days(session, event.id, 1, None)
    assert exc.value.status_code == 409
    assert len((await session.scalars(select(StreamDay))).all()) == 2
    # A stale assignment must not make all remaining days appear occupied.
    event.duration_days = 1
    assert not await stream_service._load_assignment_pairs(session, [event.id])


async def test_realign_targets_only_selected_session_and_rejects_bad_range(store):
    session, actor, event = store
    past = broadcast(event, actor, ended=START + timedelta(minutes=5))
    current = broadcast(event, actor, started=START + timedelta(minutes=10))
    session.add_all([past, current])
    await session.commit()
    common = dict(actor=actor, stream_id=event.id, day_index=1)
    for sid, when, status in (
        (None, START, 409), (uuid4(), START, 404),
        (past.id, START + timedelta(minutes=6), 400),
    ):
        with pytest.raises(HTTPException) as exc:
            await stream_service.realign_broadcast_actual_start(
                session, **common, actual_started_at=when, broadcast_session_id=sid)
        assert exc.value.status_code == status
    result = await stream_service.realign_broadcast_actual_start(
        session, **common, actual_started_at=START - timedelta(minutes=1), broadcast_session_id=past.id)
    assert result.id == past.id
    assert current.started_at.replace(tzinfo=timezone.utc) == START + timedelta(minutes=10)


async def test_operator_cannot_select_an_older_completed_broadcast_even_by_id(store):
    session, actor, event = store
    older = broadcast(event, actor, ended=START + timedelta(minutes=5))
    newer = broadcast(event, actor, started=START + timedelta(minutes=10), ended=START + timedelta(minutes=20))
    session.add_all([older, newer])
    await session.commit()
    common = dict(actor=actor, stream_id=event.id, day_index=1,
                  actual_started_at=START - timedelta(minutes=1), broadcast_session_id=older.id)
    with pytest.raises(HTTPException) as exc:
        await stream_service.realign_broadcast_actual_start(session, **common)
    assert exc.value.status_code == 403
    actor.role = UserRole.STREAM_MANAGER
    out = await stream_service.realign_broadcast_actual_start(session, **common)
    assert out.id == older.id


async def test_update_publishes_once_and_rejects_stale_day_only_edits(store, monkeypatch):
    from app.api.v1.stream_events import update_stream

    session, actor, event = store
    actor.role = UserRole.STREAM_MANAGER
    monkeypatch.setattr("app.services.ffkm_tournament_sync.ensure_ffkm_link_for_stream_locked", AsyncMock())
    monkeypatch.setattr("app.services.ffkm_stream_push.push_stream_urls_to_ffkm_admin", AsyncMock())
    hub = SimpleNamespace(publish=AsyncMock())
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(ws_hub=hub)))
    initial = await stream_service.get_stream_event_detail(session, event.id)
    with pytest.raises(ValidationError):
        StreamEventUpdate(title="missing version")
    edit = StreamEventUpdate(expected_version=initial.edit_version,
                             days=[StreamDayIn(day_index=2, stream_url="https://example.invalid/day")])
    saved = await update_stream(event.id, edit, request, actor, session)
    assert saved.edit_version != initial.edit_version
    stale = StreamEventUpdate(expected_version=initial.edit_version, title="Stale title")
    with pytest.raises(HTTPException) as exc:
        await update_stream(event.id, stale, request, actor, session)
    assert exc.value.status_code == 409
    current = await stream_service.get_stream_event_detail(session, event.id)
    assert current.title == initial.title
    assert current.days[1].stream_url == "https://example.invalid/day"
    hub.publish.assert_awaited_once_with(event.id, {"type": "stream_updated", "payload": {"stream_id": str(event.id)}})
    shortened = StreamEventUpdate(expected_version=saved.edit_version, duration_days=1)
    updated = await update_stream(event.id, shortened, request, actor, session)
    assert updated.edit_version != saved.edit_version and len(updated.days) == 1


async def test_retry_returns_same_mention_and_does_not_resurrect_a_deletion(store):
    session, actor, event = store
    live = broadcast(event, actor)
    session.add(live)
    await session.commit()
    async def add(key):
        return await stream_service.add_sponsor_mention(
            session, actor=actor, broadcast_session_id=live.id, operation_id=key)
    key = uuid4()
    first = await add(key)
    assert (await add(key)).id == first.id
    assert (await add(uuid4())).id != first.id
    assert len((await session.scalars(select(SponsorMention))).all()) == 2
    await stream_service.delete_sponsor_mention(session, actor=actor, mention_id=first.id)
    with pytest.raises(HTTPException) as exc:
        await add(key)
    assert exc.value.status_code == 409


@pytest.mark.parametrize("totals,met", [((12, 0), False), ((6, 6), True)])
async def test_stats_do_not_offset_missing_mentions_or_split_an_overnight_session(store, totals, met):
    session, actor, event = store
    for count in totals:
        bs = broadcast(event, actor, ended=START + timedelta(hours=1))
        session.add(bs)
        await session.flush()
        for i in range(count):
            session.add(SponsorMention(broadcast_session_id=bs.id, original_offset_sec=i,
                                       adjusted_offset_sec=i, created_at=START + timedelta(minutes=30)))
    await session.commit()
    start, end = stats_service._moscow_range_to_utc(date(2026, 11, 23), date(2026, 11, 29))
    rows = await stats_service._period_totals(session, start, end)
    assert rows[actor.id] == (2, 12, met)
    assert not await stats_service._period_totals(session, end, end + timedelta(days=7))
