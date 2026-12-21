"""Read-only rating evidence plus user-defined simulation groups."""
import threading
import time
from datetime import datetime, timedelta
from fastapi import HTTPException, Request


def normalize_groups(groups, allowed):
    if not isinstance(groups, dict):
        raise HTTPException(400, 'Ожидается список склеек')
    result = {}
    for name, members in groups.items():
        if not isinstance(name, str) or not name.strip() or len(name) > 120 or not isinstance(members, list):
            raise HTTPException(400, 'Проверьте название и состав склейки')
        if any(str(nm) not in allowed for nm in members):
            raise HTTPException(400, 'В склейке есть неизвестный артикул вашего кабинета')
        result[name.strip()] = list(dict.fromkeys(str(nm) for nm in members))
    return result


def register_rating_workspace(app, deps):
    cache = {'data': None, 'syncing': False, 'error': None, 'ts': 0, 'group_revision': 0}
    lock = threading.Lock()
    report_lock = threading.Lock()
    report_state = {'loaded':False, 'items':{}}

    from rating_advisor import KEY, monitor, slot
    scheduler = deps().get('scheduler')

    def refresh():
        try:
            api = deps()
            with lock:
                revision = cache['group_revision']
            with report_lock:
                if not report_state['loaded']:
                    report_state['items'] = api['get_setting_json']('rating_workspace_reports', {}) or {}
                    report_state['loaded'] = True
            from rating_year import fetch_rating_year
            now = api['_msk_now']()
            counts, start, end = fetch_rating_year(api, now)
            mapping = {str(n):a for n,a in api['build_nm_to_vendor_map']().items()}
            from rating_groups import fetch_cards, build_groups
            cards = fetch_cards(api) if scheduler else []
            thumbs = {c['nm_id']:c.get('thumb') for c in cards}
            for card in cards:
                mapping[str(card['nm_id'])] = card['article']
            for nm, row in counts.items():
                mapping.setdefault(nm, row['article'])
            by_nm = {}
            for nm, article in mapping.items():
                stars = counts.get(nm, {}).get('stars', dict.fromkeys('12345', 0))
                by_nm[nm] = {'nm_id':nm, 'article':article or nm, 'stars':stars,
                    'report':{'source':'wb_api','period_from':start,'period_to':end,
                              'total':sum(stars.values()), 'stars':stars}}
            ids = [int(nm) for nm in by_nm]
            official = {}
            # Existing seller-token Sales Funnel API; never import another shop's ratings.
            for offset in range(0, len(ids), 500):
                if offset:
                    time.sleep(21)
                for attempt in range(3):
                    batch = api['fetch_own_stats_v3'](ids[offset:offset+500],
                        (now-timedelta(days=7)).date().isoformat(), (now-timedelta(days=1)).date().isoformat())
                    if batch or not scheduler:
                        break
                    if attempt < 2:
                        time.sleep(22)
                if scheduler and not batch:
                    raise ValueError('WB sales funnel unavailable')
                official.update(batch)
            for nm, item in by_nm.items():
                # fetch_own_stats_v3 can fall back to old imported ratings; do not use that field.
                item['thumb'] = thumbs.get(nm)
                item['orders7'] = official.get(nm, {}).get('orders')
                rating = official.get(nm, {}).get('api_feedback_rating')
                item['wb_rating'] = rating if isinstance(rating, (int, float)) and 1 <= rating <= 5 else None
            saved = api['get_setting_json']('rating_workspace_groups', None)
            if scheduler:
                saved = build_groups(cards, {})
                if not saved or not counts or not any(p['wb_rating'] for p in by_nm.values()):
                    raise ValueError('Incomplete WB snapshot')
            if not saved:
                reverse = {item['article']: nm for nm, item in by_nm.items()}
                response = api['_dash_get']('groups_config?select=name,articles&order=sort_order', 15)
                response.raise_for_status()
                saved = {g['name']: list(dict.fromkeys(reverse[a] for a in g.get('articles', []) if a in reverse))
                         for g in response.json()}
            data = {'products': sorted(by_nm.values(), key=lambda p: p['article']), 'groups': saved,
                    'updated_at': now.strftime('%d.%m.%Y %H:%M'),
                    'source':'wb_api', 'period_from':start, 'period_to':end,
                    'wb_available': any(p['wb_rating'] is not None for p in by_nm.values())}
            if scheduler:
                monitor(api,data,cards,by_nm,now)
            with lock:
                if cache['group_revision'] != revision and cache['data']:
                    data.pop('advisor',None)
                    data['groups'] = cache['data']['groups']
                    have = {p['nm_id'] for p in data['products']}
                    data['products'].extend(p for p in cache['data']['products'] if p['nm_id'] not in have)
                cache.update(data=data, ts=time.time(), error=None)
        except Exception:
            deps()['logger'].exception('Rating workspace refresh failed')
            with lock:
                cache['ts'] = time.time()
                cache['error'] = 'Не удалось загрузить данные рейтинга. Попробуйте обновить позже.'
        finally:
            with lock:
                cache['syncing'] = False

    def tick():
        api = deps()
        with lock:
            if cache['syncing']:
                return
            current = (cache['data'] or {}).get('advisor',{}).get('slot')
            if current == slot(api['_msk_now']()) and not cache['error']:
                return
            cache['syncing'] = True
        refresh()

    if scheduler:
        def restore():
            api = deps()
            saved = api['get_setting_json'](KEY,{}).get('data')
            if saved and saved.get('advisor',{}).get('analytics') and any('thumb' in p for p in saved['products']):
                with report_lock:
                    if not report_state['loaded']:
                        report_state.update(loaded=True,items=api['get_setting_json']('rating_workspace_reports',{}))
                with lock:
                    if cache['data'] is None:
                        cache.update(data=saved,ts=time.time())
            tick()
        scheduler.add_job(tick,'cron',hour='7,18',minute=0,timezone='Europe/Moscow',
                          id='rating_moscow',misfire_grace_time=600,coalesce=True)
        scheduler.add_job(tick,'interval',minutes=10,id='rating_recovery',max_instances=1)
        threading.Thread(target=restore,daemon=True).start()

    @app.get('/api/rating-workspace')
    def get_workspace(refresh_data: bool = False, excel: bool = False, raw: bool = False):
        with lock:
            if (refresh_data or (cache['data'] is None and not cache['error']) or (cache['error'] and time.time()-cache['ts'] > 600)) and not cache['syncing']:
                cache['syncing'] = True
                cache['error'] = None
                threading.Thread(target=refresh, daemon=True).start()
            from rating_report import apply_rating_reports
            result = {**(cache['data'] or {'groups':{}}), 'syncing':cache['syncing'], 'error':cache['error']}
            if raw and result.get('products'):
                result.pop('advisor',None)
                result['products'] = [dict(p,report=p.get('raw_report'),stars=(p.get('raw_report') or {}).get('stars',{})) for p in result['products']]
                period = next((p['report'] for p in result['products'] if p['report']),{})
                result.update(period_from=period.get('period_from'),period_to=period.get('period_to'))
            if excel:
                return apply_rating_reports({**result, 'source':'excel'}, report_state['items'])
            return result

    @app.post('/api/rating-workspace/report')
    async def upload_workspace_report(request: Request):
        from rating_report import parse_rating_report
        from starlette.concurrency import run_in_threadpool
        form = await request.form()
        upload = form.get('file')
        if upload is None or not hasattr(upload, 'read') or not str(upload.filename or '').lower().endswith('.xlsx'):
            raise HTTPException(400, 'Выберите исходный отчёт WB в формате .xlsx')
        content = await upload.read(12 * 1024 * 1024 + 1)
        await upload.close()
        if len(content) > 12 * 1024 * 1024:
            raise HTTPException(400, 'Максимальный размер файла — 12 МБ')
        try:
            items = await run_in_threadpool(parse_rating_report, content)
        except Exception as error:
            deps()['logger'].warning('Rating report validation: %s', error)
            raise HTTPException(400, str(error) if isinstance(error, ValueError) else 'Не удалось прочитать файл Excel')
        api = deps()
        uploaded_at = api['_msk_now']().strftime('%d.%m.%Y %H:%M')
        filename = str(upload.filename or 'Отчёт WB.xlsx').replace('\\', '/').split('/')[-1][:200]
        def persist_report():
            with report_lock:
                old = report_state['items'] if report_state['loaded'] else (api['get_setting_json']('rating_workspace_reports', {}) or {})
                updated = {**old, **{item['nm_id']:{**item, 'uploaded_at':uploaded_at, 'filename':filename} for item in items}}
                if not api['save_setting_value']('rating_workspace_reports', updated):
                    raise HTTPException(502, 'Не удалось сохранить отчёт. Предыдущие данные не изменены')
                report_state.update(loaded=True, items=updated)
        await run_in_threadpool(persist_report)
        return {'count':len(items), 'warning_count':sum(not item.get('scenario_usable', True) for item in items), 'nm_ids':[item['nm_id'] for item in items], 'uploaded_at':uploaded_at,
                'period_from':items[0]['period_from'], 'period_to':items[0]['period_to']}

    @app.post('/api/rating-workspace/sync-wb-groups')
    def sync_wb_groups():
        from rating_groups import fetch_cards, build_groups
        api = deps()
        try:
            cards = fetch_cards(api)
        except Exception as error:
            api['logger'].warning('WB group listing failed: %s', type(error).__name__)
            raise HTTPException(502, str(error) if isinstance(error, ValueError) else 'Не удалось прочитать все карточки WB; составы не изменены')
        with lock:
            if cache['data'] is None:
                raise HTTPException(409, 'Дождитесь загрузки рейтингов и повторите сверку')
            old = cache['data']['groups']
            if old == build_groups(cards,{}) and cache['data'].get('advisor'):
                return dict(groups=old,card_count=len(cards),group_count=len(old),
                            grouped_cards=sum(map(len,old.values())),updated_at=api['_msk_now']().isoformat())
            groups = build_groups(cards, old)
            if not groups:
                raise HTTPException(409, 'WB не вернул объединённых карточек; прежние составы сохранены')
            stamp = api['_msk_now']().isoformat()
            backup = {'groups':old, 'saved_at':stamp}
            if not api['save_setting_value']('rating_workspace_groups_backup', backup):
                raise HTTPException(502, 'Не удалось сохранить резервную копию; составы не изменены')
            if not api['save_setting_value']('rating_workspace_wb_cards', cards):
                raise HTTPException(502, 'Не удалось сохранить каталог WB; составы не изменены')
            if not api['save_setting_value']('rating_workspace_groups', groups):
                raise HTTPException(502, 'Не удалось сохранить новые склейки')
            cache['data'].pop('advisor',None)
            cache['data']['groups'] = groups
            cache['group_revision'] += 1
            have = {p['nm_id'] for p in cache['data']['products']}
            cache['data']['products'].extend({'nm_id':c['nm_id'], 'article':c['article'], 'stars':{}, 'wb_rating':None}
                                           for c in cards if c['nm_id'] not in have)
        return {'groups':groups, 'card_count':len(cards), 'group_count':len(groups),
                'grouped_cards':sum(map(len,groups.values())), 'updated_at':stamp}

    @app.post('/api/rating-workspace/groups')
    def save_workspace_groups(request: dict):
        with lock:
            data = cache['data']
            if data is None:
                raise HTTPException(409, 'Сначала дождитесь загрузки товаров')
            groups = normalize_groups(request.get('groups'), {p['nm_id'] for p in data['products']} | set(report_state['items']))
        if not deps()['save_setting_value']('rating_workspace_groups', groups):
            raise HTTPException(502, 'Не удалось сохранить склейки')
        with lock:
            cache['data'].pop('advisor',None)
            cache['data']['groups'] = groups
            cache['group_revision'] += 1
        return {'groups': groups}

    sales_cache = {}
    sales_lock = threading.Lock()

    @app.get('/api/group-sales')
    def group_sales(days: int = 7, refresh: bool = False):
        from rating_groups import build_groups, sales_snapshot
        if days not in (1, 3, 7, 14):
            raise HTTPException(400, 'Неизвестный период')
        api = deps()
        today = api['_msk_now']().date()
        start = today-timedelta(days=days)
        end = today-timedelta(days=1)
        past = dict(start=str(start-timedelta(days=days)),end=str(start-timedelta(days=1)))
        cards = api['get_setting_json']('rating_workspace_wb_cards', []) or []
        groups = build_groups(cards, {})
        if not groups:
            raise HTTPException(409, 'Обновите составы в разделе «Рейтинг»')
        with sales_lock:
            entry = sales_cache.get(days)
            if refresh or not entry or entry['end'] != str(end) or time.time()-entry['ts']>900:
                try:
                    rows = sales_snapshot(api,str(start),str(end),past)
                except Exception as error:
                    api['logger'].warning('Group sales: %s',type(error).__name__)
                    raise HTTPException(502,'Воронка WB недоступна. Повторите обновление позже.')
                entry = dict(rows=rows, start=str(start), end=str(end), past=past, ts=time.time())
                sales_cache[days] = entry
        return dict(**entry,groups=groups,articles={c['nm_id']:c['article'] for c in cards})

    advice_lock = threading.Lock()
    advice_cache = {}

    @app.get('/api/group-bid-advice')
    def group_bid_advice(refresh: bool = False):
        from group_bid_advice import snapshots, evaluate
        from bid_history import collect
        api = deps()
        sales = group_sales(days=7)
        with advice_lock:
            age = time.time()-advice_cache.get('ts',0)
            if (age < (30 if refresh else 600) and advice_cache.get('end')==sales['end']
                    and advice_cache.get('groups')==sales['groups']):
                return advice_cache['data']
            try:
                daily = snapshots(api,sales['end'])
                bids, history = collect(api)
                rows = evaluate(sales,daily,bids,history)
            except Exception as exc:
                api['logger'].warning('Search advice unavailable: %s',type(exc).__name__)
                detail = str(exc) if str(exc).startswith('Нет данных по ключам за ') else 'Не удалось сверить ставки и статистику WB'
                raise HTTPException(503,detail)
            result = dict(rows=rows,mode='read_only',start=sales['start'],end=sales['end'],
                          updated=api['_msk_now']().strftime('%d.%m %H:%M'),bid_count=len(bids))
            advice_cache.update(data=result,ts=time.time(),end=sales['end'],groups=sales['groups'])
            return result

    from team_memory import register_team
    register_team(app,deps(),group_sales,group_bid_advice)
