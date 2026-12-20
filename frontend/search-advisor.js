/* Explicitly read-only. Prices are CPM in rubles. */
let advisorData=null,advisorRequest=0,advisorLimit=20,advisorExpiry;
function advisorMode(enabled){
  gsEl('advisorView').hidden=gsEl('advisorAll').hidden=!enabled;
  gsEl('advisorTab').classList.toggle('on',enabled);
  gsEl('advisorTab').setAttribute('aria-pressed',String(enabled));
  gsEl('gsDays').hidden=gsEl('gsDates').hidden=gsEl('gsFooter').hidden=enabled;
  if(!enabled)return;
  for(const id of ['gsTabTotals','gkTab']){
    gsEl(id).classList.remove('on');gsEl(id).setAttribute('aria-pressed','false');
  }
  for(const id of ['gsRoot','gsStatus','gkView'])gsEl(id).hidden=true;
  gsEl('gkQuery').hidden=false;
  const url=new URL(location.href);
  url.searchParams.delete('keys');url.searchParams.set('advisor','1');
  history.replaceState(history.state,'',url);
  advisorLoad();
}
async function advisorLoad(refresh=false){
  const n=++advisorRequest;
  clearTimeout(advisorExpiry);
  const el=gsEl('advisorView');
  advisorData=null;advisorLimit=20;
  el.innerHTML='<p role="status">Сверяем активные ставки WB и две недели заказов…</p>';
  try{
    const res=await fetch(RAILWAY_URL+'/api/group-bid-advice?refresh='+refresh,{cache:'no-store'});
    const data=await res.json();
    if(n!==advisorRequest)return;
    if(!res.ok||data.mode!=='read_only')throw Error(data.detail||'Нет данных советника');
    advisorData=data;
    advisorDraw();
    advisorExpiry=setTimeout(()=>{
      if(n!==advisorRequest)return;
      advisorData=null;
      el.innerHTML='<p>Ставки могли измениться. <button class="action-btn" onclick="advisorLoad(true)">Проверить заново</button></p>';
    },600000);
  }catch(e){if(n===advisorRequest)el.innerHTML='<p role="alert">'+rwEsc(e.message)+'</p><button class="action-btn" onclick="advisorLoad(true)">Повторить</button>'}
}
function advisorDraw(){
  const el=gsEl('advisorView');
  if(el.hidden||!advisorData)return;
  const normalize=s=>s.toLowerCase().trim().replace(/[-‑–—\s]+/g,' ');
  const article=normalize(gsEl('gsFind').value),q=normalize(gsEl('gkQuery').value);
  const all=gsEl('advisorAll').value==='all';
  const num=n=>n==null?'—':n.toLocaleString('ru-RU',{maximumFractionDigits:1});
  const rub=n=>n==null?'—':num(Math.round(n))+' ₽';
  const date=d=>d.split('-').reverse().join('.');
  const data=advisorData;
  const rows=data.rows.filter(r=>(all||r.action)&&normalize(r.query).includes(q)&&
    (!article||normalize(r.group).includes(article)||r.items.some(t=>normalize(t.sku+' '+t.nm+' '+t.cid).includes(article))));
  const html=rows.slice(0,advisorLimit).map(r=>{
    const a=r.action,t=a&&r.items.find(x=>x.cid===a.cid&&x.nm===a.nm);
    const leader=r.items.find(x=>x.leader);
    const table=r.items.map(x=>{
      const label=x===t?'Предлагаемый тест':x.reason||(x.leader?'Лидер':'Оставить');
      return '<tr><td>'+rwEsc(x.sku)+'<small>№ '+x.cid+' · '+rwEsc(label)+'</small></td>'+
        [num(x.bid),num(x.orders),rub(x.cpo),rub(x.spend),rub(x.previous_orders?x.previous_spend/x.previous_orders:null),
          num(x.clicks),num(x.cpc),num(x.position),num(x.views),num(x.previous_views),num(x.carts),num(x.all_orders),
          num(x.stock)+' / '+num(x.days)].map(y=>'<td>'+y+'</td>').join('')+'</tr>';
    }).join('');
    const test=t?'<div class="ga-test"><strong>'+rwEsc(t.sku)+'</strong><b>'+num(t.bid)+' → '+num(a.proposed)+' ₽ CPM</b><span>'+
      (a.kind==='down'?'−10%':'+5%')+' · № '+t.cid+'</span></div>'+
      '<p>'+num(t.orders)+' зак. за '+rub(t.spend)+' · '+rub(t.cpo)+' за заказ'+
      (a.kind==='down'?' против '+rub(leader.cpo)+' у '+rwEsc(leader.sku)+'. Его ставку оставляем.':'. '+rwEsc(a.reason))+'</p>':
      '<p>Оставить ставки'+(leader?' · лидер '+rwEsc(leader.sku)+' — '+rub(leader.cpo)+' за заказ':' · нет подтверждённого лидера')+'</p>';
    return '<section class="gk-block ga-block"><h3>'+rwEsc(r.group)+' <small>'+rwEsc(r.query)+'</small></h3>'+test+
      '<details><summary>Сравнить карточки · '+r.items.length+'</summary><div class="gk-scroll"><table><thead><tr>'+
      ['Артикул','CPM, ₽','Заказы','За заказ','Расход','За заказ ранее','Клики','CPC, ₽','Позиция','Показы','Ранее','Корзины','Все заказы','WB шт. / дн.'].map(x=>'<th>'+x+'</th>').join('')+
      '</tr></thead><tbody>'+table+'</tbody></table></div></details></section>';
  }).join('');
  el.innerHTML='<div class="gs-note"><b>Только рекомендации</b> · '+date(data.start)+' — '+date(data.end)+
    ' против предыдущих 7 дней · Ставки на '+rwEsc(data.updated)+' МСК · Найдено '+rows.length+'</div>'+
    '<details class="ga-rules"><summary>Как выбираем тест</summary><p>Только активный ручной поиск с отдельной ставкой на ключ. Сравниваем в одной склейке по одной кампании на артикул и ключ. Лидер — от 5 заказов, 30 кликов и 7 дней запаса WB. При падении показов от 25% ждём. 046 Black и запуск 056 исключены.</p>'+
    '<p>−10% при 50 кликах, расходе от 1 500 ₽ и двух цен заказа лидера, если заказ дороже в 1,5 раза или заказов нет. Неделей раньше тоже нужен разрыв от 25% либо расход без заказов. +5% для сильного лидера с запасом от 14 дней при позиции дальше 30-й и отсутствии роста показов.</p>'+
    '<p>Это оценка по рекламным заказам WB. Маржа и сроки доставки в расчёт не входят. Для теста меняем одну ставку, затем сравниваем все заказы и ДРР склейки.</p></details>'+
    (html||'<p>Подходящих тестов нет. Выбери «Все ключи со ставками», чтобы увидеть причины.</p>')+
    (rows.length>advisorLimit?'<button class="action-btn" onclick="advisorLimit+=20;advisorDraw()">Показать ещё</button>':'');
}
