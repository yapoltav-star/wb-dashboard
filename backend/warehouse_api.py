"""Read-only WB ledger and versioned, shared bill of materials."""
import json
from datetime import timedelta, datetime, timezone
import httpx
from fastapi import HTTPException

KEY = 'warehouse_kits_v1'


def register(app, url, headers, clock, vendor_map):
    base = f'{url}/rest/v1/'

    def pages(client, table, **params):
        offset = 0
        while True:
            result = client.get(base + table, params=dict(params, limit=1000, offset=offset))
            result.raise_for_status()
            batch = result.json()
            yield from batch
            if len(batch) < 1000:
                return
            offset += len(batch)

    @app.get('/api/warehouse-ledger')
    def ledger():
        end = clock().date() - timedelta(days=1)
        start = end - timedelta(days=27)
        products = {}
        days = set()
        updated = ''
        with httpx.Client(headers=headers(), timeout=25) as client:
            for row in pages(client, 'article_daily_stats', select='nm_id,dt,orders',
                             dt='gte.'+start.isoformat(), order='dt,nm_id'):
                if not row['nm_id'] or row['dt'] > end.isoformat():
                    continue
                days.add(row['dt'])
                product = products.setdefault(row['nm_id'], {})
                product.setdefault('daily', {})[row['dt']] = row['orders'] or 0
            for row in pages(client, 'stock_warehouses', select='nm_id,warehouse_name,quantity,updated_at',
                             order='nm_id,warehouse_name'):
                if not row['nm_id']:
                    continue
                updated = max(updated, row['updated_at'] or '')
                if (row['quantity'] or 0) <= 0:
                    continue
                wh = products.setdefault(row['nm_id'], {}).setdefault('wh', {})
                name = row['warehouse_name'] or 'Без склада'
                wh[name] = wh.get(name, 0) + row['quantity']
            config = next(pages(client, 'settings', key='eq.'+KEY, select='value,updated_at'), {})
        mapping = vendor_map()
        for nm, p in products.items():
            p['vendor'] = mapping.get(int(nm))
        return dict(products=products, dates=[(end-timedelta(days=i)).isoformat() for i in range(28)],
                    days=sorted(days), updated=updated, version=config.get('updated_at'),
                    kits=json.loads(config.get('value') or '{}'))

    @app.post('/api/warehouse-kit')
    def update_kit(body: dict):
        vendor = body.get('vendor')
        parts = body.get('parts')
        if not isinstance(vendor, str) or not vendor.strip() or len(vendor)>200 or not isinstance(parts,list) or len(parts)>50:
            raise HTTPException(422, 'Проверь артикул и состав')
        seen = set()
        for part in parts:
            if (not isinstance(part,dict) or not isinstance(part.get('name'),str)
                    or not 1 <= len(part['name'].strip()) <= 160 or part['name'].strip().casefold() in seen
                    or type(part.get('qty')) is not int or not 1 <= part['qty'] <= 9999
                    or (part.get('cost') is not None and (type(part['cost']) not in (int,float) or not 0 <= part['cost'] <= 10000000))):
                raise HTTPException(422, 'Проверь названия, повторы, количество и цены')
            seen.add(part['name'].strip().casefold())
        with httpx.Client(headers={**headers(),'Prefer':'return=representation'}, timeout=20) as client:
            row = next(pages(client, 'settings', key='eq.'+KEY, select='value,updated_at'), {})
            if row.get('updated_at') != body.get('version'):
                raise HTTPException(409, 'Состав изменён. Обнови склад')
            data = json.loads(row.get('value') or '{}')
            if parts:
                data[vendor] = parts
            else:
                data.pop(vendor, None)
            payload = dict(value=json.dumps(data, ensure_ascii=False), updated_at=datetime.now(timezone.utc).isoformat())
            if row:
                res = client.patch(base+'settings', params={'key':'eq.'+KEY,'updated_at':'eq.'+row['updated_at']},json=payload)
            else:
                res = client.post(base+'settings',json=dict(key=KEY, **payload))
            if res.status_code==409 or (res.is_success and not res.json()):
                raise HTTPException(409,'Состав изменён. Обнови склад')
            res.raise_for_status()
            return dict(version=res.json()[0]['updated_at'], kits=data)
