"""Completion and one-time migration through the real Telegram update handler."""
import copy
import tempfile
from pathlib import Path
from unittest.mock import patch

import razdachi_bot as bot
from test_razdachi_flow import TelegramHarness


class AutoCloseFlowTest(TelegramHarness):
    def test_last_mark_from_another_person_closes_and_preserves_task_data(self):
        self.create(plan="3")
        task_id = self.store.tasks[0]["id"]
        self.callback(1, f"add:{task_id}:1")
        self.assertEqual(self.saved["tasks"][0]["status"], "open")
        before = copy.deepcopy(self.saved["tasks"][0])
        self.press(2, "Я раздала")
        self.press(2, "2")
        task = self.saved["tasks"][0]
        self.assertEqual(task["status"], "closed")
        self.assertEqual(bot.total_qty(task), 3)
        self.assertEqual(task["marks"][0], before["marks"][0])
        for key in before.keys() - {"status", "marks"}:
            self.assertEqual(task[key], before[key], key)
        # A stale button cannot add a second last mark.
        self.callback(2, f"add:{task_id}:2")
        self.assertIn("Она закрыта", self.delivered_text())
        self.assertEqual(self.saved["tasks"][0], task)

    def test_manual_quantity_and_absolute_correction_also_close(self):
        self.create(plan="12")
        task_id = self.store.tasks[0]["id"]
        for button in ("Я раздала", "Мои"):
            with self.subTest(button=button):
                self.press(2, button)
                self.press(2, "Другое число")
                self.text(2, "12")
                self.assertEqual(self.saved["tasks"][0]["status"], "closed")
                self.assertEqual(bot.total_qty(self.saved["tasks"][0]), 12)
                self.callback(1, f"back:{task_id}")
                self.callback(2, f"set:{task_id}:0")
                self.assertEqual(self.saved["tasks"][0]["status"], "open")

    def test_reducing_plan_to_marked_quantity_closes_and_refreshes_boards(self):
        self.create(plan="5")
        task_id = self.store.tasks[0]["id"]
        self.callback(2, f"add:{task_id}:3")
        marks = copy.deepcopy(self.saved["tasks"][0]["marks"])
        for menu in ("Доска", "Закрытые"):
            self.text(1, menu)
        # A plan still above the fact remains open.
        for plan, expected_status in (("4", "open"), ("3", "closed")):
            self.callback(1, f"ed:p:{task_id}")
            self.text(1, plan)
            self.assertEqual(self.saved["tasks"][0]["status"], expected_status)
            self.assertEqual(self.saved["tasks"][0]["marks"], marks)
        opened = self.store.boards["1:open"]
        closed = self.store.boards["1:closed"]
        self.assertIn("Доска пустая", self.messages[(1, opened["message_id"])]["text"])
        self.assertIn("Закрыто 1", self.messages[(1, closed["message_id"])]["text"])

    def test_rejected_plan_does_not_change_marks_or_status(self):
        self.create(plan="5")
        task_id = self.store.tasks[0]["id"]
        self.callback(2, f"add:{task_id}:3")
        before = copy.deepcopy(self.saved["tasks"])
        self.callback(1, f"ed:p:{task_id}")
        self.text(1, "2")
        self.assertEqual(self.saved["tasks"], before)
        self.assertIn("Уже отмечено 3", self.delivered_text())

    def test_start_migrates_only_completed_open_tasks_and_never_repeats(self):
        self.create(plan="3")
        draft = {"title": "Часы", "nm": "12345678", "channel": "competitor",
                 "query": "87654321", "keyword": "смарт часы", "plan": 3,
                 "planned_date": "2026-11-21"}
        for _ in range(3):
            self.store.create_task(chat_id=1, name="Ярослав", draft=draft)
        # Legacy data: exact completion, excess, incomplete, manually closed.
        for task, qty in zip(self.store.tasks, (3, 4, 2, 1)):
            task["marks"] = [{"chat_id": 2, "name": "Маша", "qty": qty,
                              "at": "2026-11-21T12:00:00+03:00"}]
        self.store.tasks[-1]["status"] = "closed"
        self.store.save()
        self.text(1, "Доска")
        self.text(1, "Закрытые")
        before = copy.deepcopy(self.saved)
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(bot, "STATE_PATH", Path(folder) / "state.json"), \
                patch.object(bot, "_STARTED", False), \
                patch.object(bot, "_STORE", None), \
                patch.object(bot, "_arm_webhook", return_value=True), \
                patch.object(bot.threading, "Thread"):
            self.calls.clear()
            self.assertTrue(bot.start())
            self.store = bot._STORE
            expected = copy.deepcopy(before["tasks"])
            expected[0]["status"] = expected[1]["status"] = "closed"
            for i in (0, 1):
                expected[i]["closed_at"] = self.saved["tasks"][i]["closed_at"]
                self.assertTrue(expected[i]["closed_at"])
            self.assertEqual(self.saved["tasks"], expected)
            for key in ("users", "seq", "sessions", "boards"):
                self.assertEqual(self.saved[key], before[key], key)
            self.assertIn(bot.AUTO_CLOSE_MIGRATION, self.saved["migrations"])
            self.assertIn("Открыто 1", self.delivered_text())
            self.assertIn("Закрыто 3", self.delivered_text())
            self.assertTrue(all(method == "editMessageText" for method, _ in self.calls))

            # Reopen is not undone by reads, a repeated start, or a full restart.
            task_id = expected[0]["id"]
            self.callback(1, f"back:{task_id}")
            self.text(1, "Доска")
            self.assertEqual(self.saved["tasks"][0]["status"], "open")
            self.calls.clear()
            self.assertTrue(bot.start())
            self.assertEqual(self.calls, [])
            bot._STORE, bot._STARTED = None, False
            self.assertTrue(bot.start())
            self.assertEqual(bot._STORE.tasks[0]["status"], "open")
            self.assertEqual(self.calls, [])
