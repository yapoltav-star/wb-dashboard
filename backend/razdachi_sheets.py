"""Opt-in export to the existing giveaway sheet. No Sheets I/O while disabled."""
from __future__ import annotations

import copy
import hashlib
import json
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo
from urllib.parse import quote

SPREADSHEET_ID = "1y-sjC_cd1Kudmi0lbre2vC5uj4sRXPaaJ10CAfpajlo"
SHEET_ID = 2007847669
METADATA_KEY = "razdachi_team_bot_row_v1"
HEADERS = {
    "office": "кабинет", "kind": "тип", "date": "дата", "sku": "артикул", "channel": "откуда",
    "competitor": "ссылка на конкурента", "key": "ключевой запрос",
    "person": "менеджер",
}
REQUIRED = set(HEADERS)


class SheetSyncError(RuntimeError):
    pass


def enabled() -> bool:
    return os.getenv("RAZDACHI_SHEETS_ENABLED", "").strip() == "1"


def task_snapshot(task: dict) -> dict:
    """Use this bot's field names, without changing its stored tasks or marks."""
    result = {key: copy.deepcopy(task.get(key)) for key in (
        "id", "created_at", "status", "closed_at", "title", "seller_name", "give_date", "channel_value", "search_key", "planned_date", "nm", "channel", "query", "keyword",
    )}
    result["marks"] = [{key: copy.deepcopy(mark.get(key)) for key in ("chat_id", "name", "qty", "at")}
                       for mark in task.get("marks") or []]
    return result


def track_changes(tasks: list, previous: dict, outbox: dict) -> dict:
    current = {task["id"]: task_snapshot(task) for task in tasks}
    for task_id, task in current.items():
        old = previous.get(task_id, {})
        if task != old and (task["status"] == "closed" or old.get("status") == "closed"
                            or task_id in outbox):
            outbox[task_id] = copy.deepcopy(task)
    # Missing tasks can be archive truncation (the bot retains only 400). Do not
    # delete their historical rows. Explicit deletions enqueue a tombstone instead.
    return current


def task_identity(task: dict) -> str:
    if not task.get("id") or not task.get("created_at"):
        raise SheetSyncError("missing_task_identity")
    raw = json.dumps([METADATA_KEY, task["id"], task["created_at"]], ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def column_map(headers: list) -> dict:
    normalized = [str(value or "").strip().casefold() for value in headers]
    result = {}
    for key, label in HEADERS.items():
        matches = [i for i, value in enumerate(normalized) if value == label]
        if len(matches) > 1:
            raise SheetSyncError("duplicate_header")
        if matches:
            result[key] = matches[0]
    if not REQUIRED.issubset(result):
        raise SheetSyncError("required_header_missing")
    return result


def desired_rows(task: dict, columns: dict, options: dict) -> dict:
    if task.get("status") != "closed":
        return {}
    channel = task.get("channel")
    if channel not in ("keyword", "competitor"):
        raise SheetSyncError("unknown_channel")
    day = str(task.get("give_date") or task.get("planned_date") or "").strip()
    if not day:
        stamp = task.get("closed_at") or max((m.get("at") or "" for m in task.get("marks", [])), default="")
        if not stamp:
            raise SheetSyncError("missing_close_date")
        day = datetime.fromisoformat(stamp).astimezone(ZoneInfo("Europe/Moscow")).date().isoformat()
    try:
        day_value = (date.fromisoformat(day) - date(1899, 12, 30)).days if day else ""
    except ValueError:
        raise SheetSyncError("invalid_giveaway_date") from None
    query = str(task.get("channel_value") or task.get("query") or "")
    seller = str(task.get("seller_name") or task.get("title") or "").strip()
    def choice(key, wanted):
        return next((v for v in options[key] if v.casefold() == wanted.casefold()), "")
    source = choice("channel", "поиск" if channel == "keyword" else "РП")
    if not source or "ВБ ПВС" not in options["office"] or "товар" not in options["kind"]:
        raise SheetSyncError("missing_dropdown_choice")
    common = {
        "date": day_value,
        "office": "ВБ ПВС", "kind": "товар",
        "sku": seller if seller in options["sku"] and not seller.isdigit() else "",
        "channel": source,
        "competitor": query if channel == "competitor" else "",
        "key": query if channel == "keyword" else str(task.get("search_key") or task.get("keyword") or ""),
    }
    people = {}
    for mark in task.get("marks") or []:
        if int(mark.get("qty") or 0) <= 0:
            continue
        if not mark.get("chat_id"):
            raise SheetSyncError("missing_person_identity")
        # Identity uses the participant, not her display name (two Mashas differ).
        person_id = hashlib.sha256(str(mark["chat_id"]).encode()).hexdigest()[:24]
        # Keep the existing per-person key for unit one so retries reuse legacy rows.
        for unit in range(1, int(mark["qty"]) + 1):
            key = person_id if unit == 1 else f"{person_id}/{unit}"
            people[key] = str(mark.get("name") or "")
    if not people:
        people["unmarked"] = ""
    identity = task_identity(task)
    return {f"{identity}/{person}": {columns[key]: value for key, value in
            dict(common, person=choice("person", name)).items() if key in columns}
            for person, name in sorted(people.items())}


def metadata_id(identity: str) -> int:
    # A stable ID makes an ambiguous/late HTTP response safe to retry: a second
    # create with this ID fails atomically instead of appending a duplicate row.
    return (int(hashlib.sha256(identity.encode()).hexdigest()[:8], 16) & 0x7fffffff) or 1


def col_letter(index: int) -> str:
    result = ""
    while index >= 0:
        index, rest = divmod(index, 26)
        result = chr(65 + rest) + result
        index -= 1
    return result


def row_range(row: int) -> dict:
    return {"sheetId": SHEET_ID, "dimension": "ROWS", "startIndex": row, "endIndex": row + 1}


def cell_update(row: int, column: int, value, date_column: int) -> dict:
    cell = {}
    if value != "":
        cell["userEnteredValue"] = ({"numberValue": value} if isinstance(value, (int, float))
                                    else {"stringValue": value})
    fields = "userEnteredValue"
    if column == date_column:
        cell["userEnteredFormat"] = {"numberFormat": {"type": "DATE", "pattern": "dd.mm.yyyy"}}
        fields += ",userEnteredFormat.numberFormat"
    return {"updateCells": {
        "start": {"sheetId": SHEET_ID, "rowIndex": row, "columnIndex": column},
        "rows": [{"values": [cell]}], "fields": fields,
    }}


REPAIR_IDS = ("16849ec188fce1e532825f019a6fc503", "2b5d4e292a41e83af3111657fbe3972d",
              "e8663afd29710c0dcf4680b90d0ec715", "211f4805d8e2b07447d2aecee84e8698")


def plan_requests(tasks, values, metadata, row_count, options, repair=False):
    cols = column_map(values[0])
    def get(row, col):
        return values[row][col] if row < len(values) and col < len(values[row]) else ""
    tags, occupied = {}, set()
    for item in metadata:
        loc = item["location"].get("dimensionRange", {})
        if loc.get("sheetId") != SHEET_ID or item["metadataKey"] != METADATA_KEY:
            continue
        row, key = loc["startIndex"], item["metadataValue"]
        if row < 1 or key in tags or row in occupied or loc != row_range(row):
            raise SheetSyncError("ambiguous_row_metadata")
        tags[key] = (row, item["metadataId"])
        occupied.add(row)
    free = (i for i in range(1, row_count) if i not in occupied and
            all(not str(get(i, cols[k]) or "").strip() for k in ("sku", "person")))
    requests = []
    for task in tasks:
        prefix = task_identity(task) + "/"
        wanted = desired_rows(task, cols, options)
        existing = {k:v for k,v in tags.items() if k.startswith(prefix)}
        for key in dict.fromkeys([*existing, *wanted]):
            old, mid = existing.get(key, (None, metadata_id(key)))
            if repair and (old is None or key not in wanted or
                           get(old, cols["channel"]) not in ("по ключу", "через конкурента") or
                           str(get(old, cols["sku"])) != str(task.get("nm"))):
                continue
            if repair:
                manager = get(old, cols["person"])
                if manager in options["person"]:
                    wanted[key][cols["person"]] = manager
            if old is not None and (repair or key not in wanted):
                for k,c in cols.items():
                    if k != "office" and get(old,c) != "":
                        requests.append(cell_update(old,c,"",cols["date"]))
                if key not in wanted:
                    requests.append({"deleteDeveloperMetadata":{"dataFilter":{"developerMetadataLookup":{"metadataId":mid}}}})
                    continue
            row = next(free, None) if repair or old is None else old
            if row is None:
                raise SheetSyncError("no_free_template_row")
            for c,v in sorted(wanted[key].items()):
                if get(row,c) != v:
                    requests.append(cell_update(row,c,v,cols["date"]))
            location = {"dimensionRange":row_range(row)}
            if old is None:
                requests.append({"createDeveloperMetadata":{"developerMetadata":{
                    "metadataId":mid,"metadataKey":METADATA_KEY,"metadataValue":key,
                    "visibility":"DOCUMENT","location":location}}})
            elif repair:
                requests.append({"updateDeveloperMetadata":{"dataFilters":[{"developerMetadataLookup":{"metadataId":mid}}],
                    "developerMetadata":{"location":location},"fields":"location"}})
    return requests


class GoogleSheet:
    def __init__(self, session):
        self.session = session
        self.base = f"https://sheets.googleapis.com/v4/spreadsheets/{SPREADSHEET_ID}"

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.session.close()

    @classmethod
    def from_env(cls):
        if not enabled():
            raise SheetSyncError("sync_disabled")
        raw = os.getenv("RAZDACHI_SHEETS_SERVICE_ACCOUNT_JSON", "").strip()
        if not raw:
            raise SheetSyncError("service_account_missing")
        # Lazy import: disabled integration needs neither credentials nor Google I/O.
        from google.oauth2.service_account import Credentials
        from google.auth.transport.requests import AuthorizedSession
        try:
            info = json.loads(raw)
            if not isinstance(info, dict) or info.get("token_uri") != "https://oauth2.googleapis.com/token":
                raise ValueError("unexpected token endpoint")
            credentials = Credentials.from_service_account_info(
                info, scopes=["https://www.googleapis.com/auth/spreadsheets"])
        except (ValueError, KeyError, TypeError):
            raise SheetSyncError("invalid_service_account") from None
        return cls(AuthorizedSession(credentials))

    def request(self, method: str, suffix: str = "", **kwargs):
        if not enabled():
            raise SheetSyncError("sync_disabled")
        response = self.session.request(method, self.base + suffix, timeout=15, **kwargs)
        if not response.ok:
            # Do not log response bodies, row data, tokens, or credential JSON.
            raise SheetSyncError(f"google_http_{response.status_code}")
        return response.json()

    def sync(self, tasks: list, repair=False) -> dict:
        if not enabled():
            return {"enabled": False, "requests": 0}
        document = self.request("GET", params={"fields": "sheets(properties,tables)"})
        properties = next((s["properties"] for s in document.get("sheets", [])
                           if s["properties"]["sheetId"] == SHEET_ID), None)
        if not properties or properties.get("sheetType", "GRID") != "GRID":
            raise SheetSyncError("target_sheet_missing")
        grid = properties["gridProperties"]
        width, height = grid["columnCount"], grid["rowCount"]
        title = "'" + properties["title"].replace("'", "''") + "'"
        values = []
        # Bounded reads, with formulas visible so append never overwrites one.
        page_size = max(1, 20000 // width)
        for first in range(0, height, page_size):
            last = min(first + page_size, height)
            area = f"{title}!A{first + 1}:{col_letter(width - 1)}{last}"
            page = self.request("GET", "/values/" + quote(area, safe=""), params={
                "valueRenderOption": "FORMULA", "dateTimeRenderOption": "SERIAL_NUMBER",
            }).get("values", [])
            values.extend(page + [[] for _ in range(last - first - len(page))])
        while values and not any(value not in (None, "") for value in values[-1]):
            values.pop()
        # Validate before even planning a mutation; optional key/competitor columns
        # may be absent, but are never created by this integration.
        cols = column_map(values[0] if values else [])
        table = next(t for sh in document["sheets"] if sh["properties"]["sheetId"] == SHEET_ID
                     for t in sh.get("tables", []) if not t["range"].get("startRowIndex") and not t["range"].get("startColumnIndex"))
        height = min(height, table["range"]["endRowIndex"])
        rules = {c.get("columnIndex",0): c.get("dataValidationRule",{}).get("condition",{})
                 for c in table["columnProperties"]}
        options = {}
        for key in ("office","kind","sku","channel","person"):
            rule = rules.get(cols[key], {})
            choices = [x["userEnteredValue"] for x in rule.get("values", [])]
            if rule.get("type") == "ONE_OF_RANGE":
                area = choices[0].removeprefix("=").replace("$","")
                choices = [str(x) for line in self.request("GET","/values/"+quote(area,safe="")).get("values",[]) for x in line if x]
            elif rule.get("type") != "ONE_OF_LIST":
                raise SheetSyncError("missing_dropdown_rule")
            options[key] = choices
        metadata = self.request("POST", "/developerMetadata:search", json={"dataFilters": [
            {"developerMetadataLookup": {"metadataKey": METADATA_KEY, "visibility": "DOCUMENT"}}
        ]}).get("matchedDeveloperMetadata", [])
        requests = plan_requests(tasks, values, [item["developerMetadata"] for item in metadata], height, options, repair)
        if requests:
            self.request("POST", ":batchUpdate", json={"requests": requests})
        return {"enabled": True, "requests": len(requests)}
