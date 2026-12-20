"""One fixed PVS rule. No public mutation endpoint."""
import json
import threading
from datetime import datetime, timedelta, timezone
import httpx

MSK = timezone(timedelta(hours=3))
AD, NM = 42353899, 2344232607
SKU = "055_PVS12_brown_O"
KEY = f"night_bids_v1:{AD}:{NM}"
ZONES = ("search", "recommendations")
lock = threading.Lock()


def call(e, method, path, **kwargs):
    r = httpx.request(method, e["WB_PROMOTION_URL"] + path,
                      headers=e["wb_headers"](), timeout=12, **kwargs)
    if not r.is_success:
        raise ValueError(f"WB {path} · HTTP {r.status_code}")
    return r.json() if method == "GET" or path.endswith(("/min","get-bids","/budget")) else {}


def read(e):
    data = call(e, "GET", "/api/advert/v2/adverts", params={"ids":AD})
    ad = next(a for a in data["adverts"] if a["id"] == AD)
    config = ad["settings"]
    if (ad["bid_type"] != "manual" or config["payment_type"] != "cpm"
            or ad.get("currency","RUB") != "RUB" or ad["status"] not in (9,11)):
        raise ValueError("Проверь статус кампании и модель оплаты")
    nm = next(n for n in ad["nm_settings"] if n["nm_id"] == NM)
    bids = {z:int(nm["bids_kopecks"][z]) for z in ZONES if config["placements"].get(z)}
    if "search" in bids:
        items = call(e,"POST","/adv/v0/normquery/get-bids",
                     json={"items":[{"advert_id":AD,"nm_id":NM}]})
        for row in items["bids"] or []:
            if row["advert_id"] == AD and row["nm_id"] == NM and row["bid_kopecks"] > 0:
                bids["q:"+row["norm_query"]] = int(row["bid_kopecks"])
    if not bids or min(bids.values()) <= 0:
        raise ValueError("Нет действующих ставок")
    return bids


def limits(e):
    res = call(e,"POST","/api/advert/v1/bids/min",json={
        "advert_id":AD,"nm_ids":[NM],"payment_type":"cpm",
        "placement_types":["search","recommendation"]})
    return {b["type"].replace("recommendations","recommendation"):int(b["value"])
            for b in res["bids"][0]["bids"]}


def plan(bids, floors):
    return {k:min(v,max((v+1)//2,floors["recommendation" if k=="recommendations" else "search"]))
            for k,v in bids.items()}


def apply(e, changes):
    for k in ZONES:
        if k in changes:
            call(e,"PATCH","/api/advert/v1/bids",json={"bids":[{"advert_id":AD,
                "nm_bids":[{"nm_id":NM,"bid_kopecks":changes[k],"placement":k}]}]})
    queries = [{"advertId":AD,"nmId":NM,"normQuery":k[2:],"bidMinorUnits":v}
               for k,v in changes.items() if k.startswith("q:")]
    for i in range(0,len(queries),50):
        call(e,"POST","/api/advert/v1/normquery/bids",json={"bids":queries[i:i+50]})


def load(e):
    r=httpx.get(e["SUPABASE_URL"]+"/rest/v1/settings",headers=e["sb_headers"](),
                params={"key":"eq."+KEY,"select":"value"},timeout=10)
    r.raise_for_status()
    rows=r.json()
    return json.loads(rows[0]["value"]) if rows else {}


def save(e,state):
    if not e["save_setting_value"](KEY,state):
        raise ValueError("Ошибка сохранения в Supabase")


def tick(e, now=None):
    if not lock.acquire(False):
        return
    s=None
    try:
        s=load(e)
        if s.get("enabled") is not True:
            return
        dt=now or datetime.now(MSK)
        day=str(dt.date())
        night=dt.hour<6
        if not s.get("active") and not night:
            return
        if not s.get("active") and s.get("day")==day:
            return
        if night and s.get("day")==day and s.get("phase")=="Ночной режим":
            return
        current=read(e)
        if not s.get("active"):
            s.update(active=True,day=day,base=current,target=plan(current,limits(e)),
                     attempted=[],manual=[],phase="Подготовлено",error="")
            save(e,s)
        lowering=night and s["day"]==day
        src,dest=(s["base"],s["target"]) if lowering else (s["target"],s["base"])
        changes={}
        for k,v in src.items():
            if k in s["manual"] or v==dest[k] or (not lowering and k not in s["attempted"]):
                continue
            if current.get(k)==dest[k]:
                continue
            if current.get(k)!=v or (lowering and s["phase"]=="Ночной режим"):
                s["manual"].append(k)
            else:
                changes[k]=dest[k]
        if changes:
            s["attempted"]=sorted(set(s["attempted"])|set(changes))
            save(e,s)
            if lowering and (now or datetime.now(MSK)).hour>=6:
                return
            apply(e,changes)
            current=read(e)
            if any(current.get(k)!=v for k,v in changes.items()):
                raise ValueError("WB пока не подтвердил ставки")
        phase="Ночной режим" if lowering else "Дневные ставки восстановлены"
        if phase!=s["phase"] or s.get("error") or s.get("last_manual")!=len(s["manual"]):
            s.update(phase=phase,active=lowering,error="",last_manual=len(s["manual"]))
            s["history"]=([dict(at=dt.strftime("%d.%m %H:%M"),phase=phase,
                               skipped=len(s["manual"]))]+s.get("history",[]))[:16]
            save(e,s)
    except Exception as exc:
        msg=str(exc) if type(exc) is ValueError else type(exc).__name__
        e["logger"].error("Night bids %s: %s",AD,msg)
        if s is not None and s.get("error")!=msg:
            s["error"]=msg
            save(e,s)
    finally:
        lock.release()


def register(app,e):
    from fastapi.responses import FileResponse
    @app.get("/ad-automation")
    def page():
        return FileResponse(e["FRONTEND_DIR"]/"automation.html",headers={"Cache-Control":"no-store"})

    @app.get("/api/ad-automation")
    def status():
        s=load(e)
        result=dict(enabled=s.get("enabled") is True,sku=SKU,ad=AD,state=s,at=datetime.now(MSK).strftime("%d.%m.%Y %H:%M"))
        try:
            result["live"]=read(e)
            if result["enabled"]:
                result["preview"]=s["target"] if s.get("active") else plan(result["live"],limits(e))
        except Exception as err:
            result["warning"]=str(err) if type(err) is ValueError else type(err).__name__
        return result

    e["scheduler"].add_job(lambda:tick(e),"cron",minute="*",second=0,timezone=MSK,
        id="night_bids_055",max_instances=1,coalesce=True,misfire_grace_time=55,
        next_run_time=datetime.now(MSK)+timedelta(seconds=5))
