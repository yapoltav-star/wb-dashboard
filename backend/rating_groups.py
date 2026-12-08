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
        exact = next((name for name, old in previous.items() if set(map(str,old)) == set(ids)), None)
        models = sorted({m.group(1) for c in members if (m := re.match(r'^(0[1-7]\d)(?:_|\b)',c['article']))})
        label = ' + '.join(models) if models else members[0]['subject']
        name = exact if exact and exact not in groups else f'{label[:80]} · WB {imt}'
        groups[name] = ids
    return groups
