"""Read current WB groups. Only the read-only Content listing endpoint is used."""
import re
import time


def fetch_cards(api):
    cursor = {'limit': 100}
    seen_cursors = set()
    cards = {}
    for _ in range(200):
        response = api['httpx'].post(
            f"{api['WB_CONTENT_URL']}/content/v2/get/cards/list",
            headers=api['wb_headers'](),
            json={'settings': {'sort': {'ascending': True}, 'filter': {'withPhoto': -1}, 'cursor': cursor}},
            timeout=40)
        response.raise_for_status()
        payload = response.json()
        batch = payload.get('cards')
        if not isinstance(batch, list) or payload.get('error'):
            raise ValueError('WB вернул неполный список карточек')
        for card in batch:
            nm, imt = str(card.get('nmID') or ''), str(card.get('imtID') or '')
            if not nm.isdigit() or not imt.isdigit() or int(imt) <= 0:
                raise ValueError('В ответе WB отсутствует идентификатор склейки')
            value = {'nm_id': nm, 'imt_id': imt, 'article': str(card.get('vendorCode') or nm),
                     'subject': card.get('subjectName') or 'Товары'}
            photos = card.get('photos') or []
            first = photos[0] if isinstance(photos, list) and photos else {}
            if isinstance(first, dict):
                value['thumb'] = first.get('tm') or first.get('square') or first.get('c246x328') or first.get('big')
            if nm in cards and cards[nm] != value:
                raise ValueError('Карточки изменились во время сверки. Повторите обновление')
            cards[nm] = value
        if len(batch) < 100:
            if not cards:
                raise ValueError('WB вернул пустой каталог. Сохранённые склейки не изменены')
            return list(cards.values())
        next_cursor = payload.get('cursor') or {}
        key = (next_cursor.get('updatedAt'), next_cursor.get('nmID'))
        if not all(key) or key in seen_cursors:
            raise ValueError('Не удалось получить все страницы карточек WB')
        seen_cursors.add(key)
        cursor = {'limit':100, 'updatedAt':key[0], 'nmID':key[1]}
        time.sleep(.65)
    raise ValueError('Превышен лимит страниц WB; склейки не изменены')


def build_groups(cards, previous):
    by_imt = {}
    for card in cards:
        by_imt.setdefault(card['imt_id'], []).append(card)
    groups = {}
    for imt, members in sorted(by_imt.items(), key=lambda pair:int(pair[0])):
        if len(members) < 2:
            continue
        ids = sorted({c['nm_id'] for c in members}, key=int)
        counts = {}
        for card in members:
            article = card['article'].strip()
            match = re.match(r'^(0[1-7]\d)(?:_|\b)', article)
            if match and not re.search('бланк|дубль|blank', article, re.I):
                code = match[1]
                counts[code] = counts.get(code, 0) + 1
        models = sorted(counts, key=lambda x: (-counts[x], x))
        if models:
            name = models[0] + (' (' + ', '.join(models[1:]) + ')' if len(models)>1 else '')
        else:
            name = {'123762990':'Зарядки и ремешки','831717673':'Зарядки и комплекты',
                    '4017301275':'Ремешки · леопард','3121131694':'Ремешки 45 мм',
                    '878769372':'100 · Подарочные боксы'}.get(imt, members[0]['subject'])
        if name in groups:
            name += ' · ' + imt
        groups[name] = ids
    return dict(sorted(groups.items()))


def sales_snapshot(api, start, end, past):
    """Orders from the funnel, one row per nm. Never sum attributed conversions here."""
    rows = {}
    for offset in range(0, 20000, 1000):
        response = api['httpx'].post(api['WB_ANALYTICS_URL']+'/api/analytics/v3/sales-funnel/products',
            headers=api['wb_headers'](), timeout=40, json={
                'selectedPeriod':{'start':start,'end':end}, 'pastPeriod':past,
                'limit':1000, 'offset':offset})
        response.raise_for_status()
        batch = response.json()['data']['products']
        for item in batch:
            p, stats = item['product'], item['statistic']
            nm = str(p['nmId'])
            cur, prev = stats['selected'], stats.get('past') or {}
            if nm in rows or cur['period'] != {'start':start,'end':end}:
                raise ValueError('Неполная воронка')
            rows[nm] = dict(orders=cur['orderCount'], amount=cur['orderSum'], carts=cur['cartCount'],
                            previous=prev.get('orderCount') if prev.get('period')==past else None,
                            stock=(p.get('stocks') or {}).get('wb'), rating=p.get('feedbackRating'))
        if len(batch)<1000 and rows:
            return rows
        if not batch:
            break
    raise ValueError('Пустая или неполная воронка')
