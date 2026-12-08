"""Opt-in export to the existing giveaway sheet. No Sheets I/O while disabled."""
from __future__ import annotations

import copy
import hashlib
import json
import os
from datetime import date
from urllib.parse import quote

SPREADSHEET_ID = "1y-sjC_cd1Kudmi0lbre2vC5uj4sRXPaaJ10CAfpajlo"
SHEET_ID = 2007847669
METADATA_KEY = "razdachi_team_bot_row_v1"
HEADERS = {
    "date": "дата", "sku": "артикул", "channel": "откуда",
    "competitor": "ссылка на конкурента", "key": "ключевой запрос",
    "person": "менеджер",
}
REQUIRED = {"date", "sku", "channel", "person"}


class SheetSyncError(RuntimeError):
    pass


def enabled() -> bool:
    return os.getenv("RAZDACHI_SHEETS_ENABLED", "").strip() == "1"


def task_snapshot(task: dict) -> dict:
    """Use this bot's field names, without changing its stored tasks or marks."""
    result = {key: copy.deepcopy(task.get(key)) for key in (
        "id", "created_at", "status", "planned_date", "nm", "channel", "query", "keyword",
    )}
    result["marks"] = [{key: copy.deepcopy(mark.get(key)) for key in ("chat_id", "name", "qty")}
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


def desired_rows(task: dict, columns: dict) -> dict:
    if task.get("status") != "closed":
        return {}
    channel = task.get("channel")
    if channel not in ("keyword", "competitor"):
        raise SheetSyncError("unknown_channel")
    day = str(task.get("planned_date") or "").strip()
    try:
        day_value = (date.fromisoformat(day) - date(1899, 12, 30)).days if day else ""
    except ValueError:
        raise SheetSyncError("invalid_giveaway_date") from None
    query = str(task.get("query") or "")
    common = {
        "date": day_value,
        "sku": str(task.get("nm") or (query if channel == "competitor" else "")),
        "channel": "по ключу" if channel == "keyword" else "через конкурента",
        "competitor": query if channel == "competitor" else "",
        "key": query if channel == "keyword" else str(task.get("keyword") or ""),
    }
    people = {}
    for mark in task.get("marks") or []:
        if int(mark.get("qty") or 0) <= 0:
            continue
        if not mark.get("chat_id"):
            raise SheetSyncError("missing_person_identity")
        # Identity uses the participant, not her display name (two Mashas differ).
        person_id = hashlib.sha256(str(mark["chat_id"]).encode()).hexdigest()[:24]
        people[person_id] = str(mark.get("name") or "")
    if not people:
        people["unmarked"] = ""
    identity = task_identity(task)
    return {f"{identity}/{person}": {columns[key]: value for key, value in
            dict(common, person=name).items() if key in columns}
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


def plan_requests(tasks: list, values: list, metadata: list, row_count: int) -> list:
    """Pure planner: inspect headers and owned row tags, then change only those rows."""
    columns = column_map(values[0] if values else [])
    task_ids = {task_identity(task) for task in tasks}
    wanted = {}
    for task in tasks:
        wanted.update(desired_rows(task, columns))
    owned, occupied = {}, set()
    for item in metadata:
        location = item.get("location", {}).get("dimensionRange", {})
        if item.get("metadataKey") != METADATA_KEY or location.get("sheetId") != SHEET_ID:
            continue
        identity = item.get("metadataValue", "")
        if identity.split("/")[0] not in task_ids:
            continue
        row = location.get("startIndex", -1)
        if (location.get("dimension") != "ROWS" or row < 1 or row >= row_count
                or location.get("endIndex") != row + 1 or identity in owned or row in occupied):
            raise SheetSyncError("ambiguous_row_metadata")
        owned[identity] = row
        occupied.add(row)

    requests = []
    for identity, cells in wanted.items():
        if identity not in owned:
            continue
        row = owned[identity]
        current = values[row] if row < len(values) else []
        for column, value in sorted(cells.items()):
            existing = current[column] if column < len(current) else ""
            if existing != value:
                requests.append(cell_update(row, column, value, columns["date"]))

    deleted = sorted((row for identity, row in owned.items() if identity not in wanted), reverse=True)
    requests.extend({"deleteDimension": {"range": row_range(row)}} for row in deleted)
    added = [(identity, cells) for identity, cells in wanted.items() if identity not in owned]
    if not added:
        return requests
    # Insert new, empty rows after ALL existing values/formulas, including fields
    # filled by people. Never repurpose a seemingly empty date/article cell.
    last_used = max([len(values) - 1, *occupied], default=0)
    insertion = max(1, last_used + 1 - sum(row <= last_used for row in deleted))
    remaining_count = row_count - len(deleted)
    if insertion + len(added) <= remaining_count:
        requests.append({"insertDimension": {"range": {
            "sheetId": SHEET_ID, "dimension": "ROWS", "startIndex": insertion,
            "endIndex": insertion + len(added)}, "inheritFromBefore": True}})
    else:
        # insertDimension requires a bounded range inside the current grid.
        # If there is not enough trailing space, append beyond the grid instead.
        insertion = remaining_count
        requests.append({"appendDimension": {"sheetId": SHEET_ID, "dimension": "ROWS",
                                               "length": len(added)}})
    for offset, (identity, cells) in enumerate(added):
        row = insertion + offset
        # Sheets can extend neighbouring formulas into inserted rows. Clear
        # values on this new row only before filling the bot-owned columns.
        requests.append({"updateCells": {
            "range": {"sheetId": SHEET_ID, "startRowIndex": row, "endRowIndex": row + 1},
            "rows": [], "fields": "userEnteredValue",
        }})
        requests.extend(cell_update(row, column, value, columns["date"])
                        for column, value in sorted(cells.items()))
        requests.append({"createDeveloperMetadata": {"developerMetadata": {
            "metadataId": metadata_id(identity), "metadataKey": METADATA_KEY,
            "metadataValue": identity, "visibility": "DOCUMENT",
            "location": {"dimensionRange": row_range(row)},
        }}})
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

    def sync(self, tasks: list) -> dict:
        if not enabled():
            return {"enabled": False, "requests": 0}
        document = self.request("GET", params={"fields": "sheets.properties"})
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
        column_map(values[0] if values else [])
        metadata = self.request("POST", "/developerMetadata:search", json={"dataFilters": [
            {"developerMetadataLookup": {"metadataKey": METADATA_KEY, "visibility": "DOCUMENT"}}
        ]}).get("matchedDeveloperMetadata", [])
        requests = plan_requests(tasks, values, [item["developerMetadata"] for item in metadata], height)
        if requests:
            self.request("POST", ":batchUpdate", json={"requests": requests})
        return {"enabled": True, "requests": len(requests)}
