"""Tests for app/tg_handler.py — topic-based reply routing."""

from unittest.mock import AsyncMock, MagicMock

from telegram.error import RetryAfter

from app.tg_handler import (
    ALLOWED_USER_KEY,
    MAX_CLIENT_KEY,
    SUPERGROUP_KEY,
    TOPIC_STORE_KEY,
    _cmd_sync,
    _on_topic_message,
    build_tg_app,
    sync_missing_topics,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_topic_store(mapping: dict | None = None):
    """A TopicStore stand-in: chat_for_topic(thread_id) → max_chat_id."""
    mapping = mapping or {10: 42}
    store = MagicMock()
    store.chat_for_topic = MagicMock(side_effect=lambda tid: mapping.get(tid))
    return store


def _make_update(text="Hello", thread_id=10, is_topic_message=True, user_id=100):
    update = MagicMock()
    update.message = MagicMock()
    update.message.text = text
    update.message.message_thread_id = thread_id
    update.message.is_topic_message = is_topic_message
    update.message.reply_text = AsyncMock()
    update.message.set_reaction = AsyncMock()
    update.effective_user = MagicMock()
    update.effective_user.id = user_id
    return update


def _make_context(max_client=None, topic_store=None, allowed_user_id=None):
    ctx = MagicMock()
    bot_data = {ALLOWED_USER_KEY: allowed_user_id}
    if max_client is not None:
        bot_data[MAX_CLIENT_KEY] = max_client
    if topic_store is not None:
        bot_data[TOPIC_STORE_KEY] = topic_store
    ctx.bot_data = bot_data
    return ctx


# ---------------------------------------------------------------------------
# _on_topic_message
# ---------------------------------------------------------------------------

class TestOnTopicMessage:
    async def test_routes_topic_text_to_max(self):
        max_client = MagicMock()
        max_client.send_message = AsyncMock(return_value={"ok": True})

        update = _make_update("Hello", thread_id=10)
        ctx = _make_context(max_client=max_client, topic_store=_make_topic_store({10: 42}))

        await _on_topic_message(update, ctx)

        max_client.send_message.assert_called_once_with(42, "Hello", elements=[])

    async def test_reacts_on_success(self):
        max_client = MagicMock()
        max_client.send_message = AsyncMock(return_value={"ok": True})

        update = _make_update()
        ctx = _make_context(max_client=max_client, topic_store=_make_topic_store())

        await _on_topic_message(update, ctx)

        update.message.set_reaction.assert_called_once()

    async def test_ignores_general_topic(self):
        max_client = MagicMock()
        max_client.send_message = AsyncMock()

        update = _make_update(thread_id=None, is_topic_message=False)
        ctx = _make_context(max_client=max_client, topic_store=_make_topic_store())

        await _on_topic_message(update, ctx)

        max_client.send_message.assert_not_called()

    async def test_ignores_unknown_topic(self):
        max_client = MagicMock()
        max_client.send_message = AsyncMock()

        update = _make_update(thread_id=999)
        ctx = _make_context(max_client=max_client, topic_store=_make_topic_store({10: 42}))

        await _on_topic_message(update, ctx)

        max_client.send_message.assert_not_called()

    async def test_ignores_empty_text(self):
        max_client = MagicMock()
        max_client.send_message = AsyncMock()

        update = _make_update(text=None)
        ctx = _make_context(max_client=max_client, topic_store=_make_topic_store())

        await _on_topic_message(update, ctx)

        max_client.send_message.assert_not_called()

    async def test_respects_allowed_user_id(self):
        max_client = MagicMock()
        max_client.send_message = AsyncMock()

        update = _make_update(user_id=555)
        ctx = _make_context(max_client=max_client, topic_store=_make_topic_store(),
                            allowed_user_id=100)

        await _on_topic_message(update, ctx)

        max_client.send_message.assert_not_called()

    async def test_allows_matching_user_id(self):
        max_client = MagicMock()
        max_client.send_message = AsyncMock(return_value={"ok": True})

        update = _make_update(user_id=100)
        ctx = _make_context(max_client=max_client, topic_store=_make_topic_store(),
                            allowed_user_id=100)

        await _on_topic_message(update, ctx)

        max_client.send_message.assert_called_once()

    async def test_warns_when_max_client_missing(self):
        update = _make_update()
        ctx = _make_context(topic_store=_make_topic_store())

        await _on_topic_message(update, ctx)

        update.message.reply_text.assert_called_once()
        assert "⚠️" in update.message.reply_text.call_args[0][0]

    async def test_warns_on_send_failure(self):
        max_client = MagicMock()
        max_client.send_message = AsyncMock(return_value=None)

        update = _make_update()
        ctx = _make_context(max_client=max_client, topic_store=_make_topic_store())

        await _on_topic_message(update, ctx)

        update.message.reply_text.assert_called_once()
        assert "⚠️" in update.message.reply_text.call_args[0][0]

    async def test_warns_on_exception(self):
        max_client = MagicMock()
        max_client.send_message = AsyncMock(side_effect=RuntimeError("boom"))

        update = _make_update()
        ctx = _make_context(max_client=max_client, topic_store=_make_topic_store())

        await _on_topic_message(update, ctx)

        update.message.reply_text.assert_called_once()
        assert "⚠️" in update.message.reply_text.call_args[0][0]


# ---------------------------------------------------------------------------
# build_tg_app
# ---------------------------------------------------------------------------

class TestBuildTgApp:
    def test_wires_bot_data(self):
        max_client = MagicMock()
        topic_store = _make_topic_store()

        app = build_tg_app("123456:AAABBBCCC", max_client, "-100123456",
                            topic_store, allowed_user_id=777)

        assert app.bot_data[MAX_CLIENT_KEY] is max_client
        assert app.bot_data[TOPIC_STORE_KEY] is topic_store
        assert app.bot_data[ALLOWED_USER_KEY] == 777

    def test_allowed_user_id_none_when_unset(self):
        app = build_tg_app("123456:AAABBBCCC", MagicMock(), "-100123456",
                            _make_topic_store())

        assert app.bot_data[ALLOWED_USER_KEY] is None

    def test_registers_message_handler(self):
        app = build_tg_app("123456:AAABBBCCC", MagicMock(), "-100123456",
                            _make_topic_store())

        assert app.handlers[0]


# ---------------------------------------------------------------------------
# sync_missing_topics & /sync
# ---------------------------------------------------------------------------

class TestSyncMissingTopics:
    async def test_creates_missing_and_skips_existing_and_self_chat(self):
        bot = MagicMock()
        t1 = MagicMock(message_thread_id=101)
        t2 = MagicMock(message_thread_id=102)
        bot.create_forum_topic = AsyncMock(side_effect=[t1, t2])
        sent_msg = MagicMock(message_id=500)
        bot.send_message = AsyncMock(return_value=sent_msg)
        bot.pin_chat_message = AsyncMock()

        resolver = MagicMock()
        resolver.my_id = 1
        resolver.chats_raw = {
            0: {"id": 0, "type": "DIALOG", "participants": {1: {}}},
            10: {"id": 10, "type": "DIALOG", "participants": {1: {}, 2: {}}},
            20: {"id": 20, "type": "DIALOG", "participants": {1: {}, 3: {}}},
            -30: {"id": -30, "type": "CHAT", "title": "My Group", "participants": {1: {}, 2: {}}},
        }
        resolver.is_dm = MagicMock(side_effect=lambda cid: cid in (0, 10, 20))
        resolver.resolve_user = AsyncMock(return_value="Alice")
        resolver.chat_name = MagicMock(side_effect=lambda cid: "My Group" if cid == -30 else str(cid))
        resolver.contacts_raw = {}

        max_client = MagicMock()
        max_client.resolver = resolver
        max_client.chat_ids = []
        max_client.fetch_contacts = AsyncMock(return_value={})

        store = MagicMock()
        store.get_topic = MagicMock(side_effect=lambda cid: 55 if cid == 10 else None)
        store.set_topic = MagicMock()

        stats = await sync_missing_topics(bot, -100123, max_client, store, delay_sec=0)

        assert stats == {"created": 2, "skipped": 1, "failed": 0}
        assert bot.create_forum_topic.call_count == 2
        store.set_topic.assert_any_call(20, 101, "Alice")
        store.set_topic.assert_any_call(-30, 102, "My Group")

    async def test_retries_on_retry_after(self):
        bot = MagicMock()
        t1 = MagicMock(message_thread_id=201)
        bot.create_forum_topic = AsyncMock(side_effect=[RetryAfter(0), t1])
        bot.send_message = AsyncMock(return_value=MagicMock(message_id=600))
        bot.pin_chat_message = AsyncMock()

        resolver = MagicMock()
        resolver.my_id = 1
        resolver.chats_raw = {-50: {"id": -50, "type": "CHAT", "title": "Retry Group", "participants": {}}}
        resolver.is_dm = MagicMock(return_value=False)
        resolver.chat_name = MagicMock(return_value="Retry Group")

        max_client = MagicMock()
        max_client.resolver = resolver
        max_client.chat_ids = []

        store = MagicMock()
        store.get_topic = MagicMock(return_value=None)
        store.set_topic = MagicMock()

        stats = await sync_missing_topics(bot, -100123, max_client, store, delay_sec=0)
        assert stats == {"created": 1, "skipped": 0, "failed": 0}
        assert bot.create_forum_topic.call_count == 2

    async def test_cmd_sync_replies_when_disconnected(self):
        update = _make_update("/sync", thread_id=None, is_topic_message=False)
        ctx = _make_context(max_client=None, topic_store=_make_topic_store())
        ctx.bot_data[SUPERGROUP_KEY] = -100123

        await _cmd_sync(update, ctx)
        update.message.reply_text.assert_called_once()
        assert "⚠️" in update.message.reply_text.call_args[0][0]
