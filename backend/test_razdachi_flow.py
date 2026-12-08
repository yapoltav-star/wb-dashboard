"""Replay Telegram updates through the real handler, without external services."""
import copy
import json
import unittest
from unittest.mock import patch

import razdachi_bot as bot


class TelegramHarness(unittest.TestCase):
    def setUp(self):
        self.saved = None
        self.calls = []
        self.messages = {}
        self.mid = 0
        self.store = bot.Store(persist=True)
        for target, value in (
            ("_STORE", self.store), ("_token", lambda: "test"),
            ("_remote_load", lambda: copy.deepcopy(self.saved)),
            ("_remote_save", self.save), ("_tg", self.telegram),
        ):
            p = patch.object(bot, target, value)
            p.start()
            self.addCleanup(p.stop)
        self.text(1, "/start")
        self.text(1, "Ярослав")
        self.text(2, "/start")
        self.text(2, "Маша")

    def save(self, payload):
        self.saved = json.loads(payload)

    def telegram(self, token, method, payload=None, **kwargs):
        payload = copy.deepcopy(payload or {})
        self.calls.append((method, payload))
        if method in ("sendMessage", "editMessageText"):
            if method == "sendMessage":
                self.mid += 1
                payload["message_id"] = self.mid
            self.messages[(payload["chat_id"], payload["message_id"])] = payload
        return {"ok": True, "result": {"message_id": payload.get("message_id")}}

    def update(self, update):
        self.calls.clear()
        bot.handle_webhook(update)
        return self.calls

    def text(self, chat, text):
        return self.update({"message": {"chat": {"id": chat, "type": "private"},
                                        "message_id": 1000, "text": text}})

    def press(self, chat, label):
        for (cid, mid), message in reversed(list(self.messages.items())):
            if cid != chat:
                continue
            for row in message.get("reply_markup", {}).get("inline_keyboard", []):
                for button in row:
                    if button["text"] == label:
                        return self.callback(chat, button["callback_data"], mid)
        self.fail(f"No visible button {label!r} for chat {chat}")

    def callback(self, chat, data, mid=1000):
        return self.update({"callback_query": {"id": "cb", "from": {"id": chat},
            "data": data, "message": {"chat": {"id": chat, "type": "private"},
                                      "message_id": mid}}})

    def create(self, channel="Через конкурента", plan="12"):
        self.text(1, "/new")
        for text in ("Часы & тест", "2219327613"):
            self.text(1, text)
        self.press(1, channel)
        self.text(1, "1421308560" if channel == "Через конкурента" else "часы женские")
        self.text(1, plan)
        self.press(1, "Поставить")
        self.assertEqual(len(self.store.tasks), 1)
        self.assertEqual(set(self.store.tasks[0]["messages"]), {"1", "2"})

    def delivered_text(self):
        return "\n".join(p.get("text", "") for m, p in self.calls
                         if m in ("sendMessage", "editMessageText", "answerCallbackQuery"))


class TelegramFlowTest(TelegramHarness):
    def test_complete_flow_and_all_edit_fields(self):
        for channel in ("Через конкурента", "По ключу"):
            with self.subTest(channel=channel):
                self.store.tasks.clear()
                self.store.save()
                self.create(channel)
                self.press(2, "Я раздала")
                self.press(2, "2")
                self.assertEqual(bot.total_qty(self.store.tasks[0]), 2)
                self.text(1, "Кто раздал")
                self.assertIn("Маша — 2", self.delivered_text())
                self.text(1, "Команда")
                self.assertIn("Ярослав — ставит", self.delivered_text())
                for label, value, field in (("Название", "Другие часы", "title"),
                        ("Артикул", "12345678", "nm"), ("План", "15", "plan")):
                    self.press(1, "Изменить")
                    self.press(1, label)
                    self.text(1, value)
                    self.assertEqual(str(self.store.tasks[0][field]), value)
                self.press(1, "Изменить")
                self.press(1, "Канал")
                self.press(1, "По ключу")
                self.text(1, "новый ключ")
                self.assertEqual(self.store.tasks[0]["query"], "новый ключ")
                self.press(2, "Я раздала")
                self.press(2, "Другое число")
                self.text(2, "9")
                self.assertEqual(bot.total_qty(self.store.tasks[0]), 11)
                self.press(2, "Мои")
                self.press(2, "0")
                self.assertEqual(bot.total_qty(self.store.tasks[0]), 0)
                self.press(2, "Я раздала")
                self.press(2, "1")
                self.press(1, "Закрыть")
                self.assertEqual(self.store.tasks[0]["status"], "closed")
                self.text(2, "Доска")
                self.assertIn("Доска пустая", self.delivered_text())
                self.text(1, "Закрытые")
                self.press(1, bot.clip(bot.board_line(self.store.tasks[0]), 64))
                self.assertIn("Другие часы", self.delivered_text())
                self.press(1, "Вернуть в работу")
                self.assertEqual(self.store.tasks[0]["status"], "open")

    def test_full_plan_can_be_corrected_after_manual_reopen(self):
        self.create(plan="1")
        self.press(2, "Я раздала")
        self.press(2, "1")
        self.text(2, "/start")
        self.assertEqual(self.store.tasks[0]["status"], "closed")
        self.press(1, "Вернуть в работу")
        self.text(2, "Доска")
        self.press(2, bot.clip(bot.board_line(self.store.tasks[0]), 64))
        card = next(p for m, p in self.calls if m == "sendMessage")
        labels = [b["text"] for row in card["reply_markup"]["inline_keyboard"] for b in row]
        self.assertIn("Мои", labels)
        self.press(2, "Мои")
        self.press(2, "0")
        self.assertEqual(bot.total_qty(self.store.tasks[0]), 0)

    def test_invalid_manual_quantity_gets_a_text_reply(self):
        self.create()
        self.press(2, "Я раздала")
        self.press(2, "Другое число")
        for qty in ("0", "13"):
            self.text(2, qty)
            self.assertTrue(any(m == "sendMessage" for m, p in self.calls), qty)
            self.assertEqual(bot.total_qty(self.store.tasks[0]), 0)

    def test_closed_task_cannot_be_edited_by_pending_input(self):
        self.create()
        self.press(1, "Изменить")
        self.press(1, "Название")
        self.press(1, "Закрыть")
        self.text(1, "Недопустимое изменение")
        self.assertEqual(self.store.tasks[0]["title"], "Часы & тест")
        self.assertIn("закрыта", self.delivered_text())

    def test_cancel_delete_keep_and_name(self):
        self.text(1, "/new")
        self.text(1, "/cancel")
        self.assertEqual(self.store.sessions[1]["step"], "")
        self.create()
        self.press(1, "Удалить")
        self.press(1, "Оставить")
        self.assertEqual(len(self.store.tasks), 1)
        self.press(1, "Удалить")
        self.press(1, "Удалить")
        self.assertEqual(self.store.tasks, [])
        self.text(2, "Имя")
        self.text(2, "Мария")
        self.assertEqual(self.store.user(2)["name"], "Мария")
        self.text(1, "/help")
        self.assertIn("/new", self.delivered_text())

    def test_manual_correction_and_closed_stale_buttons(self):
        self.create()
        self.press(2, "Мои")
        self.press(2, "Другое число")
        self.text(2, "13")
        self.assertIn("Больше не записываю", self.delivered_text())
        self.text(2, "10")
        self.assertEqual(bot.total_qty(self.store.tasks[0]), 10)
        task_id = self.store.tasks[0]["id"]
        self.press(1, "Закрыть")
        for data in (f"addmore:{task_id}", f"minemore:{task_id}",
                     f"ed:t:{task_id}", f"add:{task_id}:1", f"set:{task_id}:0"):
            self.callback(1, data)
            self.assertIn("закрыта", self.delivered_text())
            self.assertEqual(bot.total_qty(self.store.tasks[0]), 10)

    def test_marker_cannot_edit_close_reopen_or_delete(self):
        self.create()
        task_id = self.store.tasks[0]["id"]
        before = copy.deepcopy(self.store.tasks)
        for data in (f"edit:{task_id}", f"ed:p:{task_id}", f"close:{task_id}",
                     f"back:{task_id}", f"del:{task_id}", f"delok:{task_id}"):
            self.callback(2, data)
            self.assertEqual(self.store.tasks, before)
            self.assertTrue(self.delivered_text())

    def test_confirmation_cancel_and_duplicate_post(self):
        self.create()
        self.callback(1, "post")
        self.assertEqual(len(self.store.tasks), 1)
        self.text(1, "/new")
        self.text(1, "Отменяемая")
        self.text(1, "12345678")
        self.press(1, "По ключу")
        self.text(1, "часы")
        self.text(1, "3")
        self.press(1, "Отмена")
        self.assertEqual(len(self.store.tasks), 1)
        self.assertEqual(self.store.sessions[1]["step"], "")

    def test_quantities_with_units_like_original_bot(self):
        self.create(plan="12 шт")
        self.press(2, "Я раздала")
        self.press(2, "Другое число")
        self.text(2, "9 штук")
        self.assertEqual(bot.total_qty(self.store.tasks[0]), 9)

    def test_board_can_reach_tasks_beyond_first_page(self):
        self.create()
        draft = {"title": "Ещё", "nm": "12345678", "channel": "keyword", "query": "часы", "plan": 3}
        for i in range(20):
            self.store.create_task(chat_id=1, name="Ярослав", draft=draft)
        self.text(1, "Доска")
        seen = set()
        def collect():
            for method, payload in self.calls:
                if method not in ("sendMessage", "editMessageText"):
                    continue
                for row in payload.get("reply_markup", {}).get("inline_keyboard", []):
                    for button in row:
                        if button["callback_data"].startswith("card:"):
                            seen.add(button["callback_data"][5:])
        collect()
        self.press(1, "Дальше →")
        collect()
        self.assertIn("Страница 2 из 3", self.delivered_text())

        self.press(1, "Дальше →")
        collect()
        self.assertEqual(seen, {t["id"] for t in self.store.tasks})
        self.press(1, "← Назад")
        self.assertIn("Страница 2 из 3", self.delivered_text())

    def test_board_dates_totals_and_card_access_for_marker(self):
        self.create()
        first = self.store.tasks[0]
        first["planned_date"] = "2026-11-22"
        first["title"] = "048 блэк"
        second = self.store.create_task(chat_id=1, name="Ярослав", draft={
            "title": "052 голд", "nm": "12345678", "channel": "competitor",
            "query": "1808747385", "plan": 2, "planned_date": "2026-11-21",
        })
        self.store.set_mark(second, 2, "Маша", 2)
        for chat in (1, 2):
            self.text(chat, "Доска")
            sent = [p for m, p in self.calls if m == "sendMessage"]
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0]["text"], "Доска\nОткрыто 1 · без отметок 1")
            buttons = sent[0]["reply_markup"]["inline_keyboard"]
            self.assertTrue(buttons[0][0]["text"].startswith("22.11 048 блэк 0/12"))
            self.text(chat, "Закрытые")
            sent = next(p for m, p in self.calls if m == "sendMessage")
            self.assertEqual(sent["text"], "Закрытые\nЗакрыто 1 · без отметок 0")
            self.assertEqual(sent["reply_markup"]["inline_keyboard"][0][0]["text"],
                             "✓ 21.11 052 голд 2/2 конк. 1808747385")
        self.press(2, "✓ 21.11 052 голд 2/2 конк. 1808747385")
        self.assertIn("Дата раздачи: 21.11.2026", self.delivered_text())
        card = next(p for m, p in self.calls if m == "sendMessage")
        labels = [b["text"] for row in card["reply_markup"]["inline_keyboard"] for b in row]
        self.assertEqual(labels, [])

    def test_open_and_closed_boards_update_after_completion_reopen_and_clear(self):
        self.create(plan="1")
        boards = {}
        closed_boards = {}
        for chat in (1, 2):
            self.text(chat, "Доска")
            boards[chat] = next((cid, mid) for (cid, mid), p in reversed(list(self.messages.items()))
                                if cid == chat and p["text"].startswith("Доска"))
            self.text(chat, "Закрытые")
            closed_boards[chat] = (chat, self.store.boards[f"{chat}:closed"]["message_id"])
        self.press(2, bot.board_line(self.store.tasks[0]))
        self.press(2, "Я раздала")
        self.press(2, "1")
        for key in boards.values():
            board = self.messages[key]
            self.assertIn("Доска пустая", board["text"])
            self.assertEqual(board["reply_markup"]["inline_keyboard"], [])
        for key in closed_boards.values():
            board = self.messages[key]
            self.assertIn("Закрыто 1", board["text"])
            self.assertTrue(board["reply_markup"]["inline_keyboard"][0][0]["text"].startswith("✓ "))
        self.press(1, "Вернуть в работу")
        for key in closed_boards.values():
            self.assertIn("Закрытых нет", self.messages[key]["text"])
        self.press(2, "Мои")
        self.press(2, "0")
        for key in boards.values():
            board = self.messages[key]
            self.assertIn("без отметок 1", board["text"])
            self.assertFalse(board["reply_markup"]["inline_keyboard"][0][0]["text"].startswith("✓ "))
        # The subscription survives a restart, just like marks and drafts.
        restored = bot.Store(self.saved)
        self.assertEqual(len(restored.boards), 4)

    def test_board_refresh_keeps_page_and_updates_on_close(self):
        self.create()
        for i in range(8):
            self.store.create_task(chat_id=1, name="Ярослав", draft={
                "title": f"Товар {i}", "nm": "12345678", "channel": "keyword", "query": "часы", "plan": 1,
            })
        self.text(2, "Доска")
        self.press(2, "Дальше →")
        board = self.store.boards["2:open"]
        self.assertEqual(board["page"], 1)
        self.callback(1, f"add:{self.store.tasks[-1]['id']}:1")
        self.assertEqual(self.store.tasks[-1]["status"], "closed")
        self.assertEqual(self.store.boards["2:open"]["page"], 0)
        current = self.messages[(2, board["message_id"])]
        self.assertIn("Открыто 8", current["text"])

    def test_deleted_board_does_not_prevent_other_boards_refreshing(self):
        self.create(plan="1")
        for chat in (1, 2):
            self.text(chat, "Доска")
        deleted_mid = self.store.boards["1:open"]["message_id"]
        real_transport = self.telegram
        def transport(token, method, payload=None, **kwargs):
            if method == "editMessageText" and payload.get("chat_id") == 1 and payload.get("message_id") == deleted_mid:
                raise RuntimeError("Bad Request: message to edit not found")
            return real_transport(token, method, payload, **kwargs)
        with patch.object(bot, "_tg", transport):
            self.callback(2, f"add:{self.store.tasks[0]['id']}:1")
        self.assertNotIn("1:open", self.store.boards)
        live = self.store.boards["2:open"]
        self.assertIn("Доска пустая", self.messages[(2, live["message_id"])]["text"])

    def test_site_created_task_refreshes_existing_boards(self):
        self.text(2, "Доска")
        board = self.store.boards["2:open"]
        result = bot.publish_competitor_task(title="Тест", nm="12345678", competitor_nm="87654321", plan=2)
        self.assertEqual(result["sent"], 2)
        self.assertIn("Открыто 1", self.messages[(2, board["message_id"])]["text"])
