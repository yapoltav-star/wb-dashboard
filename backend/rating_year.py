"""Count unique WB feedback valuations over 365 Moscow calendar days."""
import time
from datetime import datetime, timedelta, timezone

MSK = timezone(timedelta(hours=3))


def annual_counts(fetch, now, size=5000):
    end = now.astimezone(MSK) if now.tzinfo else now.replace(tzinfo=MSK)
    start = end.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=364)
    seen, counts = set(), {}
    for stream in ('false', 'true', 'archive'):
        skip = 0
        previous = None
        while True:
            params = dict(take=size, skip=skip, order='dateDesc')
            if stream != 'archive':
                params.update(isAnswered=stream, dateFrom=int(start.timestamp()), dateTo=int(end.timestamp()))
            rows = fetch(stream, params)
            if not isinstance(rows, list):
                raise ValueError('Missing WB feedback page')
            if not rows:
                break
            if rows[-1]['id'] == previous:
                raise ValueError('Repeated WB feedback page')
            previous = rows[-1]['id']
            for row in rows:
                created = datetime.fromisoformat(row['createdDate'].replace('Z', '+00:00'))
                if not start <= created <= end or row['id'] in seen:
                    continue
                star = str(row.get('productValuation'))
                if star not in ('1','2','3','4','5'):
                    continue
                product = row['productDetails']
                nm = str(product['nmId'])
                if not nm.isdigit():
                    continue
                seen.add(row['id'])
                item = counts.setdefault(nm, {'article':product.get('supplierArticle') or nm,
                                              'stars':dict.fromkeys('12345', 0)})
                item['stars'][star] += 1
            if len(rows) < size or created < start:
                break
            skip += len(rows)
    return counts, start.date().isoformat(), end.date().isoformat()


def fetch_rating_year(api, now):
    import httpx
    with httpx.Client(headers=api['wb_headers'](), timeout=60) as client:
        def fetch(stream, params):
            url = api['WB_FEEDBACKS_URL'] + '/api/v1/feedbacks'
            if stream == 'archive':
                url += '/archive'
            for attempt in range(4):
                time.sleep(0.45)
                try:
                    response = client.get(url, params=params)
                except httpx.TransportError:
                    if attempt == 3:
                        raise
                else:
                    if response.status_code != 429 and response.status_code < 500:
                        break
                time.sleep(2 ** attempt)
            response.raise_for_status()
            payload = response.json()
            if payload.get('error'):
                raise ValueError('WB feedback error')
            return payload['data']['feedbacks']
        return annual_counts(fetch, now)
