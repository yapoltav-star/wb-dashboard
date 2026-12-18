"""No live Google/Telegram calls: exercise REST payloads and the persistent outbox."""
import copy
import json
import os
import re
import unittest
from unittest.mock import patch
from urllib.parse import unquote

import razdachi_bot as bot
import razdachi_sheets as sheets
from test_razdachi_flow import TelegramHarness

HEADERS = ["Кабинет","Тип","дата", "артикул", "откуда", "Ссылка на конкурента", "Ключевой запрос",
           "Менеджер", "Отзыв/Оценка", "Цена вб", "Цена покупателя", "Кэш руб.",
           "Ник покупателя", "Выплата дата", "ДАТА ВЫПЛАТЫ"]


def task(**changes):
    result = {"title":"052_S12_middle_gold", "closed_at":"2026-12-09T01:00:00+03:00","id": "t1", "created_at": "2026-12-09T12:00:00+03:00", "status": "closed",
              "planned_date": "2026-12-08", "nm": "941630654", "channel": "competitor",
              "query": "1810372670", "keyword": "смарт часы женские",
              "marks": [{"chat_id": 2, "name": "Маша", "qty": 1, "username": "not_a_name"}]}
    result.update(changes)
    return result


class Response:
    ok = True

    def __init__(self, value):
        self.value = value

    def json(self):
        return copy.deepcopy(self.value)


class FakeGoogle:
    """Apply supported Google requests atomically, including metadata row movement."""
    def __init__(self, headers=HEADERS):
        self.rows = [list(headers), ["manual date", "manual sku", "Поиск", "", "ключ", "Имя", "", 900]]
        self.rows += [[] for _ in range(8)]
        self.width = len(headers)
        self.metadata = []
        self.calls = []
        self.fail_after_commit = False
        self.fail_before_commit = False
        self.closes = 0
        self.auto_fill_inserted_formula = False

    def close(self):
        self.closes += 1

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, copy.deepcopy(kwargs)))
        if method == "GET" and "/values/" not in url:
            rules = {0:["ВБ ПВС"], 1:["товар"], 3:["052_S12_middle_gold"], 4:["Поиск","РП"], 7:["Маша","Мария","Ольга"]}
            table = {"range":{"endRowIndex":len(self.rows)}, "columnProperties":[
                {"columnIndex":i,"dataValidationRule":{"condition":{"type":"ONE_OF_LIST","values":[
                {"userEnteredValue":v} for v in opts]}}} for i,opts in rules.items()]}
            return Response({"sheets": [{"tables":[table],"properties": {"sheetId": sheets.SHEET_ID,
                "title": "Отчет кешбек часы декабрь", "sheetType": "GRID",
                "gridProperties": {"rowCount": len(self.rows), "columnCount": self.width}}}]})
        if method == "GET":
            area = unquote(url.split("/values/")[1])
            match = re.search(r"!A(\d+):[A-Z]+(\d+)$", area)
            rows = copy.deepcopy(self.rows[int(match[1]) - 1:int(match[2])])
            while rows and not rows[-1]:
                rows.pop()
            return Response({"values": rows})
        if url.endswith("/developerMetadata:search"):
            return Response({"matchedDeveloperMetadata": [{"developerMetadata": item} for item in self.metadata]})
        if not url.endswith(":batchUpdate"):
            raise AssertionError(url)
        if self.fail_before_commit:
            raise TimeoutError("simulated failure")
        rows, metadata = copy.deepcopy(self.rows), copy.deepcopy(self.metadata)
        for request in kwargs["json"]["requests"]:
            if "insertDimension" in request:
                r = request["insertDimension"]["range"]
                assert r["dimension"] == "ROWS" and r["sheetId"] == sheets.SHEET_ID
                assert r["endIndex"] <= len(rows)
                count = r["endIndex"] - r["startIndex"]
                rows[r["startIndex"]:r["startIndex"]] = [[] for _ in range(count)]
                if self.auto_fill_inserted_formula:
                    for row in range(r["startIndex"], r["endIndex"]):
                        rows[row] = [""] * 9 + ["=H518-I518"]
                for item in metadata:
                    loc = item["location"]["dimensionRange"]
                    if loc["startIndex"] >= r["startIndex"]:
                        loc["startIndex"] += count
                        loc["endIndex"] += count
            elif "appendDimension" in request:
                r = request["appendDimension"]
                assert r["dimension"] == "ROWS" and r["sheetId"] == sheets.SHEET_ID
                rows.extend([] for _ in range(r["length"]))
            elif "deleteDimension" in request:
                r = request["deleteDimension"]["range"]
                assert r["startIndex"] >= 1 and r["endIndex"] == r["startIndex"] + 1
                rows.pop(r["startIndex"])
                kept = []
                for item in metadata:
                    loc = item["location"]["dimensionRange"]
                    if loc["startIndex"] == r["startIndex"]:
                        continue
                    if loc["startIndex"] > r["startIndex"]:
                        loc["startIndex"] -= 1
                        loc["endIndex"] -= 1
                    kept.append(item)
                metadata = kept
            elif "updateCells" in request:
                r = request["updateCells"]
                if "range" in r:
                    assert r["fields"] == "userEnteredValue" and r["rows"] == []
                    for row in range(r["range"]["startRowIndex"], r["range"]["endRowIndex"]):
                        rows[row] = []
                    continue
                assert r["start"]["sheetId"] == sheets.SHEET_ID
                row, col = r["start"]["rowIndex"], r["start"]["columnIndex"]
                assert row >= 1 and col < self.width
                value = r["rows"][0]["values"][0].get("userEnteredValue", {})
                assert "formulaValue" not in value
                while len(rows[row]) <= col:
                    rows[row].append("")
                rows[row][col] = value.get("numberValue", value.get("stringValue", ""))
            elif "deleteDeveloperMetadata" in request:
                mid = request["deleteDeveloperMetadata"]["dataFilter"]["developerMetadataLookup"]["metadataId"]
                metadata = [m for m in metadata if m["metadataId"] != mid]
            elif "createDeveloperMetadata" in request:
                item = request["createDeveloperMetadata"]["developerMetadata"]
                if any(m["metadataId"] == item["metadataId"] for m in metadata):
                    raise sheets.SheetSyncError("duplicate_metadata_id")
                metadata.append(copy.deepcopy(item))
            else:
                raise AssertionError(request)
        self.rows, self.metadata = rows, metadata
        if self.fail_after_commit:
            self.fail_after_commit = False
            raise TimeoutError("committed but response lost")
        return Response({"replies": []})

    def exported(self):
        return [self.rows[m["location"]["dimensionRange"]["startIndex"]] for m in self.metadata]

    def writes(self):
        return [kwargs["json"]["requests"] for method, url, kwargs in self.calls if url.endswith(":batchUpdate")]


class SheetWriterTest(unittest.TestCase):
    def setUp(self):
        p = patch.dict(os.environ, {"RAZDACHI_SHEETS_ENABLED": "1"})
        p.start()
        self.addCleanup(p.stop)
        self.google = FakeGoogle()
        self.writer = sheets.GoogleSheet(self.google)

    def test_open_never_adds_rows(self):
        self.writer.sync([task(status="open")])
        self.assertEqual(self.google.writes(), [])

    def test_people_names_not_usernames_one_row_per_unit(self):
        t = task(marks=[{"chat_id": 2, "name": "Маша", "username": "login", "qty": 3},
                        {"chat_id": 3, "name": "Ольга", "qty": 2},
                        {"chat_id": 4, "name": "Нулевая", "qty": 0}])
        before = copy.deepcopy(t)
        self.writer.sync([t])
        rows = self.google.exported()
        self.assertCountEqual([row[7] for row in rows], ["Маша"] * 3 + ["Ольга"] * 2)
        for row in rows:
            self.assertEqual(row[:7], ["ВБ ПВС","товар",46364, "052_S12_middle_gold", "РП", "1810372670", "смарт часы женские"])
            self.assertEqual(row[8:], [])
        self.assertEqual(t, before)
        self.assertEqual(self.google.rows[1][7], 900)

    def test_repeat_resize_and_reopen_units(self):
        t = task()
        self.writer.sync([t])
        original = copy.deepcopy(self.google.metadata[0])
        t["marks"][0]["qty"] = 2
        t["marks"].append({"chat_id": 3, "name": "Ольга", "qty": 1})
        self.writer.sync([t])
        self.writer.sync([t])
        self.assertIn(original, self.google.metadata)
        self.assertCountEqual([r[7] for r in self.google.exported()], ["Маша", "Маша", "Ольга"])
        t["marks"][0]["qty"] = 1
        self.writer.sync([t])
        self.assertIn(original, self.google.metadata)
        self.assertEqual(len(self.google.metadata), 2)
        t["status"] = "open"
        self.writer.sync([t])
        self.assertFalse(self.google.metadata)

    def test_missing_date_uses_closure_and_manager_stays_blank(self):
        self.writer.sync([task(planned_date="", marks=[])])
        self.assertEqual(self.google.exported()[0][2], 46365)
        self.assertEqual((self.google.exported()[0]+[""]*8)[7], "")
        self.assertEqual(len(self.google.exported()), 1)

    def test_sku_fallback_and_both_channel_types(self):
        self.writer.sync([task(title="unknown")])
        self.assertEqual(self.google.exported()[0][3], "")
        self.writer.sync([task(title="unknown", channel="keyword", query="apple watch", keyword="obsolete")])
        self.assertEqual(self.google.exported()[0][3:7], ["", "Поиск", "", "apple watch"])

    def test_repeat_close_updates_only_bot_cells_preserves_manual_cells_and_renames(self):
        self.writer.sync([task()])
        row = self.google.metadata[0]["location"]["dimensionRange"]["startIndex"]
        self.google.rows[row] += ["оценка", 3000, 1000, 2000, "@buyer", "дата", "вручную"]
        tail = self.google.rows[row][8:]
        changed = task(planned_date="2026-12-09", nm="999999999", channel="keyword", query="=literal",
                       marks=[{"chat_id": 2, "name": "Мария", "qty": 1}])
        self.writer.sync([changed])
        self.assertEqual(len(self.google.metadata), 1)
        self.assertEqual(self.google.exported()[0][2:8], [46365, "052_S12_middle_gold", "Поиск", "", "=literal", "Мария"])
        self.assertEqual(self.google.exported()[0][8:], tail)
        writes = len(self.google.writes())
        self.writer.sync([changed])
        self.assertEqual(len(self.google.writes()), writes)

    def test_same_display_names_and_two_tasks_do_not_merge(self):
        first = task(marks=[{"chat_id": 2, "name": "Маша", "qty": 1}, {"chat_id": 3, "name": "Маша", "qty": 1}])
        second = task(id="t2")
        self.writer.sync([first, second])
        self.assertEqual(len(self.google.exported()), 3)
        self.writer.sync([dict(first, status="open")])
        self.assertEqual(len(self.google.exported()), 1)
        self.assertEqual(self.google.rows[1][0], "manual date")
        self.writer.sync([first])
        self.assertEqual(len(self.google.exported()), 3)

    def test_row_inserted_by_person_does_not_break_identity(self):
        self.writer.sync([task()])
        self.google.request("POST", "test:batchUpdate", json={"requests": [
            {"insertDimension": {"range": sheets.row_range(1), "inheritFromBefore": False}}
        ]})
        self.google.rows[1] = ["someone else's row"]
        self.writer.sync([task(title="unknown")])
        self.assertEqual(self.google.rows[1], ["someone else's row"])
        self.assertEqual(self.google.exported()[0][3], "")

    def test_lost_response_retries_without_duplicates(self):
        self.google.fail_after_commit = True
        with self.assertRaises(TimeoutError):
            self.writer.sync([task()])
        self.writer.sync([task()])
        self.assertEqual(len(self.google.exported()), 1)
        self.assertEqual(len(self.google.writes()), 1)

    def test_metadata_collision_aborts_entire_insert(self):
        self.writer.sync([task()])
        before = copy.deepcopy(self.google.rows)
        with patch.object(sheets, "metadata_id", return_value=self.google.metadata[0]["metadataId"]):
            with self.assertRaises(sheets.SheetSyncError):
                self.writer.sync([task(id="t2")])
        self.assertEqual(self.google.rows, before)

    def test_missing_optional_columns_do_not_create_columns(self):
        google = FakeGoogle(["дата", "артикул", "откуда", "Менеджер"])
        google.rows[1] = ["old", "old", "old", "old"]
        with self.assertRaises(sheets.SheetSyncError):
            sheets.GoogleSheet(google).sync([task()])
        self.assertEqual(google.width, 4)

    def test_header_changes_and_invalid_date_fail_before_writing(self):
        for headers, t in ((HEADERS[:-8], task()), (HEADERS + ["артикул"], task()),
                           (HEADERS, task(planned_date="не дата"))):
            with self.subTest(headers=headers):
                google = FakeGoogle(headers)
                with self.assertRaises(sheets.SheetSyncError):
                    sheets.GoogleSheet(google).sync([t])
                self.assertEqual(google.writes(), [])

    def test_last_row_formula_is_preserved_and_new_extra_cells_are_blank(self):
        self.google.rows[-1] = ["", "", "", "", "", "", "=SUM(H2:H9)"]
        self.writer.sync([task()])
        self.assertEqual(self.google.rows[9][6], "=SUM(H2:H9)")
        self.assertEqual(len(self.google.rows), 10)
        self.assertEqual(self.google.exported()[0][8:], [])

    def test_prefilled_gap_and_manual_fields(self):
        self.google.rows[2] = [""]*7 + ["Маша"]
        self.google.rows[3] = ["ВБ ПВС"] + [""]*7 + ["ручное"]
        self.google.rows[4] = [""]*3 + ["занято"]
        self.writer.sync([task()])
        self.assertEqual(self.google.rows[3][7:], ["Маша","ручное"])
        self.assertEqual(self.google.rows[4][3], "занято")

    def test_full_template_fails_atomically(self):
        with self.assertRaises(sheets.SheetSyncError):
            self.writer.sync([task(id=f"t{i}") for i in range(10)])
        self.assertFalse(self.google.writes())

    def test_disabled_means_zero_reads_auth_and_writes_even_with_credentials(self):
        for flag in ("", "0", "false", "true"):
            with self.subTest(flag=flag), patch.dict(os.environ, {
                "RAZDACHI_SHEETS_ENABLED": flag, "RAZDACHI_SHEETS_SERVICE_ACCOUNT_JSON": "present"}):
                self.assertEqual(self.writer.sync([task()]), {"enabled": False, "requests": 0})
                with self.assertRaisesRegex(sheets.SheetSyncError, "sync_disabled"):
                    sheets.GoogleSheet.from_env()
                with self.assertRaisesRegex(sheets.SheetSyncError, "sync_disabled"):
                    self.writer.request("POST", ":batchUpdate", json={"requests": []})
        self.assertEqual(self.google.calls, [])


class SheetOutboxTest(TelegramHarness):
    def setUp(self):
        super().setUp()
        self.google = FakeGoogle()
        for p in (patch.dict(os.environ, {"RAZDACHI_SHEETS_ENABLED": "0"}),
                  patch.object(bot, "_SHEETS_ERROR", ""),
                  patch.object(sheets.GoogleSheet, "from_env", return_value=sheets.GoogleSheet(self.google))):
            p.start()
            self.addCleanup(p.stop)

    def cycle(self):
        with patch.dict(os.environ, {"RAZDACHI_SHEETS_ENABLED": "1"}):
            return bot._sheets_cycle()

    def test_close_reopen_reclose_and_state_reload(self):
        self.create(plan="2")
        self.press(2, "Я раздала")
        self.press(2, "1")
        self.assertEqual(self.store.sheet_outbox, {})
        self.press(2, "Я раздала")
        self.press(2, "1")
        self.assertEqual(self.google.calls, [])
        self.store = bot.Store(copy.deepcopy(self.saved), persist=True)
        with patch.object(bot, "_STORE", self.store):
            self.assertTrue(self.cycle())
            self.assertEqual(len(self.google.exported()), 2)
            self.assertEqual(self.saved["sheet_outbox"], {})
            self.press(1, "Вернуть в работу")
            self.assertEqual(self.saved["sheet_outbox"]["t1"]["status"], "open")
            self.assertTrue(self.cycle())
            self.assertEqual(self.google.exported(), [])
            self.press(1, "Закрыть")
            self.assertTrue(self.cycle())
            self.assertEqual(len(self.google.exported()), 2)

    def test_background_disabled_never_constructs_client_or_starts_thread(self):
        self.create(plan="1")
        self.callback(2, "add:t1:1")
        with patch.object(sheets.GoogleSheet, "from_env") as client, patch.object(bot.threading, "Thread") as thread:
            bot._start_sheets_sync()
            self.assertFalse(bot._sheets_cycle())
            client.assert_not_called()
            thread.assert_not_called()
        self.assertEqual(self.google.calls, [])

    def test_failure_after_commit_keeps_queue_and_retry_acknowledges(self):
        self.create(plan="1")
        self.callback(2, "add:t1:1")
        before = copy.deepcopy(self.saved["tasks"])
        self.google.fail_after_commit = True
        self.assertFalse(self.cycle())
        self.assertEqual(self.google.closes, 1)
        self.assertEqual(self.saved["tasks"], before)
        self.assertIn("t1", self.saved["sheet_outbox"])
        self.assertTrue(self.cycle())
        self.assertEqual(self.saved["sheet_outbox"], {})
        self.assertEqual(len(self.google.exported()), 1)

    def test_reopen_before_retry_does_not_export_stale_closed_task(self):
        self.create(plan="1")
        self.callback(2, "add:t1:1")
        self.google.fail_before_commit = True
        self.assertFalse(self.cycle())
        self.press(1, "Вернуть в работу")
        self.google.fail_before_commit = False
        self.assertTrue(self.cycle())
        self.assertEqual(self.google.exported(), [])

    def test_manual_unmarked_close_delete_and_history_retention(self):
        self.create(plan="2")
        self.callback(1, "close:t1")
        self.cycle()
        self.assertEqual((self.google.exported()[0]+[""]*8)[7], "")
        # History trimming must not remove exported historical rows.
        self.store.tasks = []
        self.store.save()
        self.assertEqual(self.store.sheet_outbox, {})
        self.assertFalse(self.cycle())
        self.assertEqual(len(self.google.exported()), 1)

    def test_explicit_delete_of_closed_unmarked_task_removes_owned_row(self):
        self.create(plan="2")
        self.callback(1, "close:t1")
        self.cycle()
        self.callback(1, "delok:t1")
        self.assertEqual(self.store.tasks, [])
        self.assertTrue(self.cycle())
        self.assertEqual(self.google.exported(), [])

    def test_old_closed_archive_is_not_imported_by_merely_enabling(self):
        self.create(plan="2")
        self.store.tasks[0]["status"] = "closed"
        self.store._sheet_cache = {"t1": sheets.task_snapshot(self.store.tasks[0])}
        self.store.save()
        self.assertEqual(self.saved["sheet_outbox"], {})
        self.assertFalse(bot._sheets_cycle())
        self.assertFalse(self.cycle())
        self.assertEqual(self.google.calls, [])
        self.assertEqual(self.google.exported(), [])

    def test_reducing_plan_to_marked_quantity_enqueues_closed_task(self):
        self.create(plan="5")
        self.callback(2, "add:t1:2")
        self.assertEqual(self.saved["sheet_outbox"], {})
        self.press(1, "Изменить")
        self.press(1, "План")
        self.text(1, "2")
        self.assertEqual(self.saved["sheet_outbox"]["t1"]["status"], "closed")
        self.assertTrue(self.cycle())
        self.assertEqual(len(self.google.exported()), 2)
        self.assertEqual(self.google.exported()[0][7], "Маша")


class GoogleAuthTest(unittest.TestCase):
    def test_real_auth_client_constructs_offline_without_token_or_sheet_requests(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        info = {"type": "service_account", "project_id": "test-only",
                "private_key_id": "test-only", "client_id": "123",
                "private_key": key.private_bytes(serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode(),
                "client_email": "test@test-only.iam.gserviceaccount.com",
                "token_uri": "https://oauth2.googleapis.com/token"}
        with patch.dict(os.environ, {"RAZDACHI_SHEETS_ENABLED": "1",
                "RAZDACHI_SHEETS_SERVICE_ACCOUNT_JSON": json.dumps(info)}), \
                patch("requests.sessions.Session.request", side_effect=AssertionError("unexpected network")) as network:
            with sheets.GoogleSheet.from_env() as writer:
                self.assertEqual(writer.session.credentials.scopes,
                                 ["https://www.googleapis.com/auth/spreadsheets"])
            network.assert_not_called()

    def test_missing_or_invalid_credentials_cannot_start_writer(self):
        for raw, error in (("", "service_account_missing"), ("[]", "invalid_service_account"),
                           (json.dumps({"token_uri": "https://example.com"}), "invalid_service_account")):
            with self.subTest(raw=raw), patch.dict(os.environ, {"RAZDACHI_SHEETS_ENABLED": "1",
                    "RAZDACHI_SHEETS_SERVICE_ACCOUNT_JSON": raw}):
                with self.assertRaisesRegex(sheets.SheetSyncError, error):
                    sheets.GoogleSheet.from_env()


if __name__ == "__main__":
    unittest.main()
