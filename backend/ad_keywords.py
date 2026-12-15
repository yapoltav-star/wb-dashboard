"""Daily WB cluster data for products with search impressions."""
from datetime import date, datetime, timedelta
import threading
import time

import httpx
from fastapi import HTTPException
from ad_zones import MSK, encode, decode, period

lock = threading.Lock()
state = {}
prefix = "ad_keywords_v1:"
metrics = ("views", "clicks", "atbs", "orders", "spend")


def days(start, end):
    period(start, end)
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    return [str(a + timedelta(days=i)) for i in range((b-a).days+1)]


def fetch(env, start, end, zone):
    pairs = sorted({(int(r["advertId"]), int(r["nmId"])) for r in zone["rows"]
                    if r["placement"] == "search" and r.get("views")})
    data = {day: [] for day in days(start, end)}
    for offset in range(0, len(pairs), 100):
        if offset:
            time.sleep(6.2)
        batch = pairs[offset:offset+100]
        body = {"from": start, "to": end,
                "items": [dict(advertId=a, nmId=n) for a,n in batch]}
        for attempt in range(3):
            res = httpx.post(env["WB_PROMOTION_URL"]+"/adv/v1/normquery/stats",
                             headers=env["wb_headers"](), json=body, timeout=90)
            if res.status_code != 429 or attempt == 2:
                break
            time.sleep(8*(attempt+1))
        if not res.is_success:
            raise RuntimeError(f"WB HTTP {res.status_code}")
        for item in res.json()["items"] or []:
            a,n = int(item["advertId"]),int(item["nmId"])
            if (a,n) not in batch:
                raise RuntimeError("Неизвестная кампания в ответе WB")
            for d in item.get("dailyStats") or []:
                s = d["stat"]
                data[d["date"][:10]].append([a,n,s["normQuery"],s.get("avgPos"),
                                             *[s.get(k) or 0 for k in metrics]])
    if pairs and not any(data.values()):
        raise RuntimeError("WB не вернул ключи")
    return data, len(pairs)


def aggregate(data, query, vendors, daily=False):
    totals = {}
    for day, rows in data.items():
        for aid,nm,word,pos,*values in rows:
            if query and ' '.join(word.lower().split()) != query:
                continue
            key = (nm,word,day if daily else "")
            g = totals.setdefault(key,dict(nm=nm, vendor=vendors.get(nm) or vendors.get(str(nm)),
                                           query=word,date=key[2],weighted=0,weight=0,
                                           **dict.fromkeys(metrics,0)))
            if pos and pos>0:
                g["weighted"] += pos*values[0]
                g["weight"] += values[0]
            for k,v in zip(metrics,values):
                g[k] += v
    for g in totals.values():
        weight, weighted = g.pop("weight"),g.pop("weighted")
        g["position"] = round(weighted/weight, 2) if weight else None
        g["ctr"] = round(100*g["clicks"]/g["views"],2) if g["views"] else None
        g["spend"] = round(g["spend"],2)
    return sorted(totals.values(),key=lambda g:-g["views"])


def register(app, env):
    def sync():
        if not lock.acquire(False):
            return
        try:
            today = datetime.now(MSK).date()
            start,end = str(today-timedelta(days=6)),str(today-timedelta(days=1))
            state.update(status="loading",error=None)
            raw = env["get_setting_raw"](period(start,end))
            if not raw:
                raise RuntimeError("Ожидается отчёт по зонам")
            data,count = fetch(env,start,end,decode(raw))
            stamp = datetime.now(MSK).isoformat()
            for day, rows in data.items():
                key = prefix+day
                packed = encode(dict(rows=rows,updated=stamp,pairs=count,day=day))
                if not env["save_setting_value"](key,packed) or env["get_setting_raw"](key)!=packed:
                    raise RuntimeError("Ошибка проверки Supabase "+day)
            state.update(status="ready",updated=stamp,pairs=count)
        except Exception as exc:
            error=str(exc)[:100] if isinstance(exc,(RuntimeError,KeyError)) else type(exc).__name__
            state.update(status="error",error=error)
            env["logger"].warning("Keyword sync %s",error)
        finally:
            lock.release()

    @app.get("/api/ads/keywords")
    def report(start:str,end:str,query:str="",daily:bool=False):
        try:
            dates=days(start,end)
        except ValueError:
            raise HTTPException(400,"Проверь даты, максимум 31 день")
        data={}
        stamps=[]
        for day in dates:
            raw=env["get_setting_raw"](prefix+day)
            if raw:
                block=decode(raw)
                data[day]=block["rows"]
                stamps.append(block["updated"])
        vendors={**env["build_promo_nm_to_vendor"](),**env["_nm_vendor_cards_map"]()} if data else {}
        vendors.update({int(p["nm_id"]):p["vendor_code"] for p in
                        env["WB_PRODUCTS_CACHE"].get("products") or []
                        if p.get("nm_id") and p.get("vendor_code")})
        vendors.update(env["DASHBOARD_VENDOR_BY_NM"])
        rows=aggregate(data,' '.join(query.lower().split()),vendors,daily)
        return dict(sync=state.copy(),missing=[d for d in dates if d not in data],
                    updated=min(stamps,default=None),rows=rows)

    def warm():
        yesterday=str(datetime.now(MSK).date()-timedelta(days=1))
        if not env["get_setting_raw"](prefix+yesterday):
            sync()

    scheduler=env["scheduler"]
    scheduler.add_job(warm,"date",run_date=datetime.now(MSK)+timedelta(seconds=10),id="warm_keywords")
    scheduler.add_job(sync,"cron",hour=7,minute=5,timezone=MSK,id="daily_keywords")
    scheduler.add_job(warm,"cron",hour=8,minute=5,timezone=MSK,id="retry_keywords")
