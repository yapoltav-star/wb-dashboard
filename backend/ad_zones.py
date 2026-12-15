"""Read-only WB promotion reports. Persist complete snapshots, never partial totals."""
import base64
import json
import threading
import time
import zlib
from datetime import date, datetime, timedelta, timezone

import httpx
from fastapi import HTTPException

MSK = timezone(timedelta(hours=3))
LOCK = threading.Lock()
STATE = {}
FIELDS = "advertId nmId date placement conversionType currency views clicks sum atbs orders sumPrice".split()


def period(start, end):
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    if not 0 <= (b-a).days <= 30:
        raise ValueError("Период от 1 до 31 дня")
    return f"ad_zones_v1:{a}:{b}"


def campaign_ids(payload, start):
    ids = set()
    for group in payload["adverts"]:
        if group["status"] not in (7, 9, 11):
            continue
        for ad in group.get("advert_list") or []:
            changed = ad.get("changeTime")
            if changed and group["status"] == 7 and changed[:10] < start:
                continue
            ids.add(int(ad["advertId"]))
    if not ids:
        raise ValueError("Нет кампаний WB")
    return sorted(ids, reverse=True)


def encode(report):
    return base64.b64encode(zlib.compress(json.dumps(report,ensure_ascii=False).encode())).decode()


def decode(raw):
    return json.loads(zlib.decompress(base64.b64decode(raw)))


def register(app, env):
    def collect(key, start, end):
        try:
            def get(path, params):
                for attempt in range(2):
                    res = httpx.get(env["WB_PROMOTION_URL"] + path,
                                    headers=env["wb_headers"](), params=params, timeout=60)
                    if res.status_code == 429 and not attempt:
                        time.sleep(23)
                        continue
                    if not res.is_success:
                        raise ValueError(f"WB {path} HTTP {res.status_code}")
                    return res.json()
            ids = campaign_ids(get("/adv/v1/promotion/count", {}), start)
            vendors = env["_nm_vendor_cards_map"]() or env["fetch_nm_vendor_from_cards"]()
            rows = []
            for i in range(0, len(ids), 50):
                STATE[key] = dict(status="loading", done=i, total=len(ids))
                if i:
                    time.sleep(21)
                batch = ids[i:i+50]
                response = get("/api/advert/v4/fullstats", dict(
                    advertIds=",".join(map(str,batch)), beginDate=start, endDate=end))
                for r in response["rows"]:
                    if int(r["advertId"]) not in batch or not start <= r["date"][:10] <= end or not r["placement"]:
                        raise ValueError("Данные WB вне периода или без зоны")
                    nm = int(r["nmId"])
                    rows.append(dict(vendor=vendors.get(nm) or vendors.get(str(nm)),
                                     **{k:r.get(k) for k in FIELDS}))
            if not rows:
                raise ValueError("WB не вернул статистику")
            report = dict(rows=rows, total=len(ids), updated=datetime.now(MSK).isoformat(),
                          start=start, end=end, status="ready")
            packed = encode(report)
            if not env["save_setting_value"](key,packed) or env["get_setting_raw"](key)!=packed:
                raise ValueError("Не подтверждена запись в Supabase")
            STATE.pop(key,None)
        except Exception as exc:
            msg = str(exc)[:120] if type(exc) is ValueError else type(exc).__name__
            STATE[key] = dict(status="error",error=msg)
            env["logger"].warning("WB zones %s %s",key,msg)
        finally:
            LOCK.release()

    def launch(start,end,refresh=False):
        try:
            key=period(start,end)
        except ValueError:
            raise HTTPException(400,"Проверь даты")
        if not LOCK.acquire(False):
            return STATE.get(key,dict(status="busy"))
        try:
            if not refresh and env["get_setting_raw"](key):
                LOCK.release()
                return dict(status="ready")
            STATE[key]=dict(status="loading",done=0)
            threading.Thread(target=collect,args=(key,start,end),daemon=True).start()
        except Exception:
            LOCK.release()
            raise
        return dict(status="loading",done=0)

    @app.post("/api/ads/placements")
    def update_zones(start:str,end:str,refresh:bool=False):
        return launch(start,end,refresh)

    @app.get("/api/ads/placements")
    def read_zones(start:str,end:str):
        try:
            key=period(start,end)
        except ValueError:
            raise HTTPException(400,"Проверь даты")
        current=STATE.get(key)
        if current and current["status"]=="loading":
            return current
        raw=env["get_setting_raw"](key)
        if raw:
            report=decode(raw)
            vendors=env["_nm_vendor_cards_map"]()
            if "build_promo_nm_to_vendor" in env and any(not r.get("vendor") and r.get("sum") for r in report["rows"]):
                vendors={**env["build_promo_nm_to_vendor"](),**vendors}
            for row in report["rows"]:
                if not row.get("vendor"):
                    row["vendor"]=vendors.get(int(row["nmId"])) or vendors.get(str(row["nmId"]))
            if current:
                report["warning"]=current.get("error")
            return report
        return current or dict(status="missing")

    def daily():
        today=datetime.now(MSK).date()
        launch(str(today-timedelta(days=6)),str(today-timedelta(days=1)),True)

    env["scheduler"].add_job(daily,"cron",hour=6,minute=35,timezone=MSK,id="daily_ad_zones")

    def warm():
        today=datetime.now(MSK).date()
        if env.get("WB_TOKEN") and env.get("SUPABASE_KEY"):
            launch(str(today-timedelta(days=6)),str(today-timedelta(days=1)))
    if env.get("__name__")!="__main__":
        env["scheduler"].add_job(warm,"date",run_date=datetime.now(MSK)+timedelta(seconds=30),id="warm_ad_zones")
