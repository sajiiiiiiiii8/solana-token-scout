import unittest

from bot.errors import ApiError, UserFacingError
from bot.formatters import start_message
from bot.handlers import explain_error
from bot.menu import (
    BACK_LABEL,
    MAIN_BUTTONS,
    PRESET_PERCENTS,
    MenuStore,
    alerts_markup,
    back_markup,
    main_menu_markup,
    pack,
    parse_callback,
    percent_markup,
    result_markup,
    unpack,
)


def _callback_data(markup):
    found = []
    for row in markup.inline_keyboard:
        for button in row:
            found.append(button.callback_data)
    return found


class KeyboardTests(unittest.TestCase):
    def test_main_menu_is_one_button_per_row(self):
        markup = main_menu_markup()
        self.assertEqual(len(markup.inline_keyboard), len(MAIN_BUTTONS))
        for row, (label, data) in zip(markup.inline_keyboard, MAIN_BUTTONS):
            self.assertEqual(len(row), 1)
            self.assertEqual(row[0].text, label)
            self.assertEqual(row[0].callback_data, data)
            self.assertLessEqual(len(data.encode("utf-8")), 64)
            self.assertIsNotNone(parse_callback(data))

    def test_start_message_is_the_menu_prompt(self):
        text = start_message("Solana Token Scout")
        self.assertTrue(text.startswith("<b>🔎 Solana Token Scout</b>\nChoose an option:"))
        self.assertNotIn("Built by Sajad", text)

    def test_result_screens_end_with_back(self):
        mint = "1" * 44
        store = MenuStore()
        key = store.remember(7, pack("t", mint, mint))
        screens = [
            result_markup("trend"),
            result_markup("new"),
            result_markup("price", key, offer_alert=True),
            result_markup("token", key, offer_alert=True),
            result_markup("wallet", key),
            percent_markup(key),
            alerts_markup([("JUP", 4)]),
            back_markup(),
        ]
        for markup in screens:
            rows = markup.inline_keyboard
            self.assertTrue(all(len(row) == 1 for row in rows))
            self.assertEqual(rows[-1][0].text, BACK_LABEL)
            self.assertEqual(rows[-1][0].callback_data, "m:home")
            for data in _callback_data(markup):
                self.assertLessEqual(len(data.encode("utf-8")), 64)
                self.assertNotIn(mint, data)
                self.assertIsNotNone(parse_callback(data))

    def test_token_result_offers_preset_alerts(self):
        markup = percent_markup("ab")
        labels = [row[0].text for row in markup.inline_keyboard[:-1]]
        self.assertEqual(labels, [f"{percent}%" for percent in PRESET_PERCENTS])
        price = result_markup("price", "ab", offer_alert=True)
        texts = [row[0].text for row in price.inline_keyboard]
        self.assertEqual(texts[0], "🔄 Refresh")
        self.assertEqual(texts[1], "🔔 Set alert")
        self.assertEqual(texts[-1], BACK_LABEL)
        wallet = [row[0].text for row in result_markup("wallet", "ab").inline_keyboard]
        self.assertNotIn("🔔 Set alert", wallet)


class RoutingTests(unittest.TestCase):
    def test_routes(self):
        self.assertEqual(parse_callback("m:home").kind, "home")
        self.assertEqual(parse_callback("m:trend").kind, "trend")
        self.assertEqual(parse_callback("m:new").kind, "new")
        self.assertEqual(parse_callback("m:price").kind, "price")
        self.assertEqual(parse_callback("m:token").kind, "token")
        self.assertEqual(parse_callback("m:wallet").kind, "wallet")
        self.assertEqual(parse_callback("m:alerts").kind, "alerts")
        self.assertEqual(parse_callback("m:help").kind, "help")
        self.assertEqual(parse_callback("r:trend").kind, "refresh_trend")
        self.assertEqual(parse_callback("r:new").kind, "refresh_new")
        self.assertEqual(parse_callback("r:price:ab").kind, "refresh_price")
        self.assertEqual(parse_callback("r:token:ab").key, "ab")
        self.assertEqual(parse_callback("r:wallet:ab").kind, "refresh_wallet")
        self.assertEqual(parse_callback("a:new").kind, "alert_new")
        asked = parse_callback("a:ask:ab")
        self.assertEqual(asked.kind, "alert_ask")
        chosen = parse_callback("a:pct:20:ab")
        self.assertEqual((chosen.kind, chosen.percent, chosen.key), ("alert_set", 20, "ab"))
        removed = parse_callback("a:del:15")
        self.assertEqual((removed.kind, removed.watch_id), ("alert_del", 15))
        direction = parse_callback("a:dir:below:ab")
        self.assertEqual((direction.kind, direction.direction), ("alert_dir", "below"))
        self.assertEqual(parse_callback("d:JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN").kind, "pool")
        self.assertEqual(parse_callback("i:JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN").kind, "inspect")
        self.assertEqual(parse_callback("c:ab").kind, "coin")

    def test_rejects_bad_callbacks(self):
        self.assertIsNone(parse_callback(None))
        self.assertIsNone(parse_callback(""))
        self.assertIsNone(parse_callback("m:nope"))
        self.assertIsNone(parse_callback("a:pct:7:ab"))
        self.assertIsNone(parse_callback("a:pct:5"))
        self.assertIsNone(parse_callback("a:del:0"))
        self.assertIsNone(parse_callback("a:ask:" + "g" * 8))
        self.assertIsNone(parse_callback("x" * 65))
        self.assertIsNone(parse_callback("r:price:" + ("a" * 44)))


class StateTests(unittest.TestCase):
    def test_pending_and_keys_stay_inside_the_chat(self):
        store = MenuStore()
        store.set_pending(5, "price", 99)
        self.assertEqual(store.take_pending(5), ("price", 99))
        self.assertIsNone(store.take_pending(5))
        mint = "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"
        key = store.remember(5, pack("t", mint, mint))
        self.assertNotIn(mint, key)
        self.assertEqual(unpack(store.lookup(5, key)), ("t", mint, mint))
        self.assertIsNone(store.lookup(9, key))
        self.assertIsNone(store.lookup(5, "missing"))
        self.assertTrue(store.save(5, key, pack("t", mint, mint)))
        self.assertFalse(store.save(5, "nope", "x"))

    def test_explain_rate_limit(self):
        self.assertEqual(
            explain_error(ApiError(429, "slow down")),
            "Data source is busy, try again in a moment",
        )
        self.assertEqual(explain_error(UserFacingError("Send a Solana mint address.")), "Send a Solana mint address.")
        self.assertNotIn("<", explain_error(UserFacingError("<b>")))


if __name__ == "__main__":
    unittest.main()
