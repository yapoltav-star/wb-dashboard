"""One mKeeper warehouse breakdown per Moscow day, never mixed with official stock."""
import io, os, re, secrets, zipfile
from openpyxl import load_workbook

PREFIX = 'mk_stocks_v1:'

def parse_stock(raw):
    stream = io.BytesIO(raw)
    with zipfile.ZipFile(stream) as book:
        if sum(x.file_size for x in book.infolist()) > 24000000:
            raise ValueError('oversize')
    stream.seek(0)
    wb = load_workbook(stream, read_only=True, data_only=True)
    try:
        table = wb.active
        if (table.max_column or 0)>500 or (table.max_row or 0)>5000:
            raise ValueError('oversize')
        rows = table.values
        headers = [str(x or '').strip() for x in next(rows)]
        if headers[:4]!=['Номенклатура','Название','Всего','Всего складов'] or len(headers)<6:
            raise ValueError('schema')
        warehouses = headers[4:]
        if '' in warehouses or len(set(warehouses))!=len(warehouses):
            raise ValueError('warehouses')
        items = {}
        total = None
        def quantity(x):
            text=str(x).replace(' ','').replace('\xa0','')
            if not re.fullmatch(r'>?[0-9]{1,9}',text):
                raise ValueError('quantity')
            return text if text.startswith('>') else int(text)
        for row in rows:
            if not any(row):continue
            if total is not None:raise ValueError('footer')
            if row[0]=='Итого':
                total=quantity(row[2])
                continue
            nm=str(row[0])
            if not nm.isdecimal() or nm in items:raise ValueError('item')
            wh={w:quantity(x) for w,x in zip(warehouses,row[4:]) if x is not None}
            items[nm]={'total':quantity(row[2]),'wh':{w:q for w,q in wh.items() if q}}
        if total is None or len(items)<10:raise ValueError('incomplete')
        if isinstance(total,int) and all(isinstance(v['total'],int) for v in items.values()):
            if sum(v['total'] for v in items.values())!=total:raise ValueError('total')
        return dict(items=items,warehouses=warehouses,total=total)
    finally:
        wb.close()

def register(app,clock,read,save):
    from fastapi import Request, HTTPException
    from starlette.concurrency import run_in_threadpool
    @app.post('/api/mkeeper/import')
    async def upload(request: Request):
        token=os.getenv('MK_UPLOAD_KEY','')
        if len(token)<32 or not secrets.compare_digest(request.headers.get('authorization','').encode(),('Bearer '+token).encode()):
            raise HTTPException(401,'unauthorized')
        raw=bytearray()
        async for part in request.stream():
            if len(raw)+len(part)>3000000:raise HTTPException(413)
            raw.extend(part)
        try:
            snapshot=await run_in_threadpool(parse_stock,raw)
        except Exception:
            raise HTTPException(422,'Проверь формат и полноту отчёта')
        now=clock()
        snapshot.update(captured=now.isoformat(),seller='519220')
        key=PREFIX+now.date().isoformat()
        if not await run_in_threadpool(save,key,snapshot) or await run_in_threadpool(read,key)!=snapshot:
            raise HTTPException(503,'Снимок не подтверждён')
        return {'saved':True,'rows':len(snapshot['items'])}

    @app.get('/api/mkeeper/stock')
    def history(day:str):
        from datetime import date
        try:
            key=PREFIX+date.fromisoformat(day).isoformat()
        except ValueError:
            raise HTTPException(422,'Дата')
        return read(key,{})
