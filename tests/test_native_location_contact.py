from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.max_listener import _coordinates, _send_attach
from app.tg_sender import TelegramSender
from app.topics import TopicStore


def make_sender():
    return SimpleNamespace(
        send=AsyncMock(),
        send_location=AsyncMock(return_value=MagicMock(message_id=7)),
        send_contact=AsyncMock(return_value=MagicMock(message_id=8)),
    )


@pytest.mark.parametrize("attach,expected", [
    ({"lat": 0, "lon": 0}, (0.0, 0.0)),
    ({"latitude": "51.5", "longitude": "-0.1"}, (51.5, -0.1)),
    ({"lat": -90, "lng": 180}, (-90.0, 180.0)),
    ({"lat": 91, "lon": 0}, None),
    ({"lat": 0, "lon": -181}, None),
    ({"lat": "nan", "lon": 0}, None),
    ({"lat": 0, "lon": "inf"}, None),
    ({"lat": False, "lon": 0}, None),
    ({"lat": "invalid", "lon": 0}, None),
    ({"lat": 0}, None),
])
def test_coordinates(attach, expected):
    assert _coordinates(attach) == expected


@pytest.mark.asyncio
async def test_location_with_zero_coordinates_is_native():
    sender = make_sender()
    result = await _send_attach(
        {"_type": "LOCATION", "lat": 0, "lon": 0},
        MagicMock(), sender, "header", thread_id=42,
    )
    assert result is True
    sender.send_location.assert_awaited_once_with(0.0, 0.0, message_thread_id=42)
    sender.send.assert_awaited_once_with(
        "header", message_thread_id=42, reply_to_message_id=7,
    )


@pytest.mark.asyncio
async def test_location_falls_back_to_coordinates():
    sender = make_sender()
    sender.send_location.return_value = None
    await _send_attach(
        {"_type": "LOCATION", "lat": 0, "lon": 1},
        MagicMock(), sender, "header", thread_id=42,
    )
    sender.send.assert_awaited_once_with("header\n📍 0.0, 1.0", message_thread_id=42)


@pytest.mark.asyncio
async def test_invalid_location_is_not_sent_to_telegram():
    sender = make_sender()
    await _send_attach(
        {"_type": "LOCATION", "lat": 0, "lon": 181},
        MagicMock(), sender, "header",
    )
    sender.send_location.assert_not_awaited()
    sender.send.assert_awaited_once_with(
        "header\n<i>[геолокация: координаты недоступны]</i>",
        message_thread_id=None,
    )


@pytest.mark.asyncio
async def test_native_contact_preserves_header_and_topic():
    sender = make_sender()
    await _send_attach(
        {"_type": "CONTACT", "firstName": "Test", "lastName": "User",
         "phoneNumber": "+10000000000"},
        MagicMock(), sender, "header", thread_id=42,
    )
    sender.send_contact.assert_awaited_once_with(
        "+10000000000", "Test User", message_thread_id=42,
    )
    sender.send.assert_awaited_once_with(
        "header", message_thread_id=42, reply_to_message_id=8,
    )


@pytest.mark.asyncio
async def test_contact_without_phone_remains_text():
    sender = make_sender()
    await _send_attach(
        {"_type": "CONTACT", "name": "<Test>"},
        MagicMock(), sender, "header",
    )
    sender.send_contact.assert_not_awaited()
    sender.send.assert_awaited_once_with(
        "header\n👤 &lt;Test&gt;", message_thread_id=None,
    )


@pytest.mark.asyncio
async def test_contact_failure_falls_back_to_text():
    sender = make_sender()
    sender.send_contact.return_value = None
    await _send_attach(
        {"_type": "CONTACT", "name": "Test", "phone": "+10000000000"},
        MagicMock(), sender, "header", thread_id=42,
    )
    sender.send.assert_awaited_once_with(
        "header\n👤 Test — +10000000000", message_thread_id=42,
    )


@pytest.mark.asyncio
async def test_sender_keeps_native_attachments_and_header_in_topic(tmp_path):
    store = TopicStore(str(tmp_path / "topics.json"))
    with patch("app.tg_sender.Bot"):
        sender = TelegramSender("dummy-token", "-100999", store)
    sender._bot = MagicMock()
    sender._bot.send_location = AsyncMock(return_value=MagicMock(message_id=7))
    sender._bot.send_contact = AsyncMock(return_value=MagicMock(message_id=8))
    sender._bot.send_message = AsyncMock()

    await sender.send_location(0.0, 1.0, message_thread_id=42)
    sender._bot.send_location.assert_awaited_once_with(
        chat_id="-100999", latitude=0.0, longitude=1.0, message_thread_id=42,
    )
    await sender.send_contact("+10000000000", "Test", message_thread_id=42)
    sender._bot.send_contact.assert_awaited_once_with(
        chat_id="-100999", phone_number="+10000000000", first_name="Test",
        message_thread_id=42,
    )
    await sender.send("header", message_thread_id=42, reply_to_message_id=8)
    kwargs = sender._bot.send_message.await_args.kwargs
    assert kwargs["message_thread_id"] == 42
    assert kwargs["reply_parameters"].message_id == 8

    await sender.send("ordinary text")
    assert "reply_parameters" not in sender._bot.send_message.await_args.kwargs
