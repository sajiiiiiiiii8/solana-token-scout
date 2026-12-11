import inspect
import unittest
from types import SimpleNamespace

from bot.app import ALLOWED_UPDATES, _advertise, main, profile_needs_update
from bot.config import load_settings


class PollingTests(unittest.TestCase):
    def test_polling_accepts_button_taps(self):
        self.assertEqual(ALLOWED_UPDATES, ["message", "callback_query"])
        source = inspect.getsource(main)
        self.assertIn("allowed_updates=ALLOWED_UPDATES", source)
        self.assertNotIn('allowed_updates=["message"]', source)


class ProfileUpdateTests(unittest.IsolatedAsyncioTestCase):
    def test_name_must_differ(self):
        self.assertFalse(profile_needs_update("Solana Token Scout", "Solana Token Scout"))
        self.assertTrue(profile_needs_update("Old Name", "Solana Token Scout"))
        self.assertFalse(profile_needs_update(None, "Solana Token Scout"))

    async def test_skips_profile_writes_when_name_matches(self):
        bot = _FakeBot("Solana Token Scout")
        settings = load_settings({"BOT_DISPLAY_NAME": "Solana Token Scout"})
        await _advertise(SimpleNamespace(bot=bot), settings)
        self.assertEqual([name for name, _value in bot.calls], ["set_my_commands"])

    async def test_updates_profile_when_name_differs(self):
        bot = _FakeBot("Old Name")
        settings = load_settings({"BOT_DISPLAY_NAME": "Solana Token Scout"})
        await _advertise(SimpleNamespace(bot=bot), settings)
        called = [name for name, _value in bot.calls]
        self.assertEqual(
            called,
            ["set_my_commands", "set_my_name", "set_my_short_description", "set_my_description"],
        )
        self.assertEqual(bot.calls[1][1], "Solana Token Scout")


class _FakeBot:
    def __init__(self, name: str):
        self._name = name
        self.calls: list[tuple[str, object]] = []

    async def get_my_name(self):
        return SimpleNamespace(name=self._name)

    async def set_my_commands(self, menu):
        self.calls.append(("set_my_commands", menu))

    async def set_my_name(self, value):
        self.calls.append(("set_my_name", value))

    async def set_my_short_description(self, value):
        self.calls.append(("set_my_short_description", value))

    async def set_my_description(self, value):
        self.calls.append(("set_my_description", value))
