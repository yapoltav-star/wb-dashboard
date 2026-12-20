"""One quantity per WB item and shipment, independent of warehouse rows."""
from datetime import date, timedelta

FIELDS = {2: 'planned', 3: 'transit', 6: 'gate'}


def collect(fetch, today):
    def pages(path, body=None):
        offset = 0
        while True:
            batch = fetch(path, offset, body)
            if not isinstance(batch, list):
                raise ValueError('Invalid WB page')
            yield from batch
            if len(batch) < 1000:
                return
            offset += len(batch)

    unique = {}
    for row in pages('', {'statusIDs': list(FIELDS)}):
        if row.get('statusID') not in FIELDS:
            continue
        sid = int(row['supplyID'])
        if sid not in unique or str(row.get('updatedDate')) > str(unique[sid].get('updatedDate')):
            unique[sid] = row

    items, review, counted = {}, [], []
    for sid, row in unique.items():
        field = FIELDS[row['statusID']]
        raw = row.get('supplyDate') or row.get('createDate')
        day = date.fromisoformat(raw[:10]) if raw else None
        if field == 'planned':
            if not row.get('supplyDate') or not today <= day < today + timedelta(days=7):
                continue
        elif not day or day < today - timedelta(days=30):
            review.append(sid)
            continue
        for line in pages(f'/{sid}/goods'):
            nm = str(int(line['nmID']))
            # Accepted and ready-to-sell counts overlap.
            received = max(int(line.get(k) or 0) for k in ('acceptedQuantity', 'readyForSaleQuantity'))
            qty = max(0, int(line['quantity']) - received)
            if not qty:
                continue
            item = items.setdefault(nm, dict(planned=0, transit=0, gate=0,
                                             vendor=line.get('vendorCode') or '', barcode=line.get('barcode') or ''))
            item[field] += qty
        counted.append(sid)
    return dict(items=items, review=review, counted=counted)
