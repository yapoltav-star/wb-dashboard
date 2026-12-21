/* Explicitly read-only. Prices are CPM in rubles. */
let advisorData=null,advisorRequest=0,advisorLimit=20,advisorExpiry;
function advisorMode(enabled){
  closeBidInfo();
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
  closeBidInfo();advisorData=null;advisorLimit=20;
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
      closeBidInfo();advisorData=null;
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
  closeBidInfo();
  bidRows=[];
  const data=advisorData;
  const rows=data.rows.filter(r=>(all||r.action)&&normalize(r.query).includes(q)&&
    (!article||normalize(r.group).includes(article)||r.items.some(t=>normalize(t.sku+' '+t.nm+' '+t.cid).includes(article))));
  const html=rows.slice(0,advisorLimit).map(r=>{
    const a=r.action,t=a&&r.items.find(x=>x.cid===a.cid&&x.nm===a.nm);
    const leader=r.items.find(x=>x.leader);
    const table=r.items.map(x=>{
      const label=x===t?'Предлагаемый тест':x.reason||(x.leader?'Лидер':'Оставить');
      return '<tr><td>'+rwEsc(x.sku)+'<small>№ '+x.cid+' · '+rwEsc(label)+'</small></td>'+
        '<td>'+bidButton(x,r.query)+'</td>'+
        [num(x.orders),rub(x.cpo),rub(x.spend),rub(x.previous_orders?x.previous_spend/x.previous_orders:null),
          num(x.clicks),num(x.cpc),num(x.position),num(x.views),num(x.previous_views),num(x.carts),num(x.all_orders),
          num(x.stock)+' / '+num(x.days)].map(y=>'<td>'+y+'</td>').join('')+'</tr>';
    }).join('');
    const test=t?'<div class="ga-test"><strong>'+rwEsc(t.sku)+'</strong><b>'+num(t.bid)+' → '+num(a.proposed)+' ₽ CPM</b><span>'+
      (a.kind==='down'?'−10%':'+5%')+' · № '+t.cid+'</span></div>'+
      '<p>'+num(t.orders)+' зак. за '+rub(t.spend)+' · '+rub(t.cpo)+' за заказ'+
      (a.kind==='down'?' против '+rub(leader.cpo)+' у '+rwEsc(leader.sku)+'. Его ставку оставляем.':'. '+rwEsc(a.reason))+'</p>':
      '<p>Оставить ставки'+(leader?' · лидер '+rwEsc(leader.sku)+' — '+rub(leader.cpo)+' за заказ':' · нет подтверждённого лидера')+'</p>';
    return '<section class="gk-block ga-block"><h3>'+rwEsc(r.group)+' <small>'+rwEsc(r.query)+'</small></h3>'+test+
      '<details><summary>Ставки и история · '+r.items.length+'</summary><div class="gk-scroll"><table><thead><tr>'+
      ['Артикул','Сейчас / средняя, ₽ CPM','Заказы','За заказ','Расход','За заказ ранее','Клики','CPC, ₽','Позиция','Показы','Ранее','Корзины','Все заказы','WB шт. / дн.'].map(x=>'<th>'+x+'</th>').join('')+
      '</tr></thead><tbody>'+table+'</tbody></table></div></details></section>';
  }).join('');
  el.innerHTML='<div class="gs-note"><b>Только рекомендации</b> · '+date(data.start)+' — '+date(data.end)+
    ' против предыдущих 7 дней · Ставки на '+rwEsc(data.updated)+' МСК · Найдено '+rows.length+'</div>'+
    '<label class="bid-period">Средняя ставка за <select onchange="bidDays=Number(this.value);advisorDraw()">'+
    [1,3,7,14].map(n=>'<option value="'+n+'" '+(n===bidDays?'selected':'')+'>'+n+({1:' день',3:' дня'}[n]||' дней')+'</option>').join('')+
    '</select> · '+bidRange()+' · Наведи или нажми на ставку</label>'+
    '<details class="ga-rules"><summary>Как выбираем тест</summary><p>Только активный ручной поиск с отдельной ставкой на ключ. Сравниваем в одной склейке по одной кампании на артикул и ключ. Лидер — от 5 заказов, 30 кликов и 7 дней запаса WB. При падении показов от 25% ждём. 046 Black и запуск 056 исключены.</p>'+
    '<p>−10% при 50 кликах, расходе от 1 500 ₽ и двух цен заказа лидера, если заказ дороже в 1,5 раза или заказов нет. Неделей раньше тоже нужен разрыв от 25% либо расход без заказов. +5% для сильного лидера с запасом от 14 дней при позиции дальше 30-й и отсутствии роста показов.</p>'+
    '<p>Средняя учитывает время действия каждой установленной ставки, включая паузы. Для изменений между проверками берём середину интервала и ставим ≈. Период выше меняет только среднюю. Для решения нужны минимум 3 полных дня наблюдений. День изменения исключаем из сравнения. Если история неполная, её не достраиваем текущей ставкой.</p>'+
    '<p>Это оценка по рекламным заказам WB. Маржа и сроки доставки в расчёт не входят. Для теста меняем одну ставку, затем сравниваем все заказы и ДРР склейки.</p></details>'+
    (html||'<p>Подходящих тестов нет. Выбери «Все ключи со ставками», чтобы увидеть причины.</p>')+
    (rows.length>advisorLimit?'<button class="action-btn" onclick="advisorLimit+=20;advisorDraw()">Показать ещё</button>':'');
}

let bidRows=[],bidDays=7,bidAnchor,bidTimer,bidPanel;
function bidDate(d){return d.slice(0,10).split('-').reverse().join('.')+d.slice(10)}
function bidRange(){
  const end=advisorData.end,start=new Date(end+'T00:00:00Z');
  start.setUTCDate(start.getUTCDate()-bidDays+1);
  return bidDate(start.toISOString().slice(0,10))+' — '+bidDate(end);
}
function bidMoney(n){return n==null?'—':n.toLocaleString('ru-RU',{maximumFractionDigits:2})+' ₽'}
function bidButton(x,query){
  const i=bidRows.push({x,query})-1,h=x.history?.averages?.[bidDays];
  return '<button class="bid-open" aria-expanded="false" aria-label="История ставок '+rwEsc(x.sku)+' '+bidMoney(x.bid)+'" '+
    'onmouseenter="if(matchMedia(\'(hover:hover)\').matches)showBidInfo(this,'+i+')" onmouseleave="delayBidClose()" '+
    'onfocus="showBidInfo(this,'+i+')" onclick="showBidInfo(this,'+i+')">'+bidMoney(x.bid)+
    '<small>'+(h?.complete?(h.estimate?'≈ ':'')+bidMoney(h.avg):h?.hours?'Неполный период':'Нет истории')+'</small></button>';
}
function closeBidInfo(){
  clearTimeout(bidTimer);
  bidAnchor?.setAttribute('aria-expanded','false');
  bidPanel?.remove();bidPanel=bidAnchor=null;
}
function delayBidClose(){
  clearTimeout(bidTimer);
  bidTimer=setTimeout(()=>{if(!bidPanel?.contains(document.activeElement)&&document.activeElement!==bidAnchor)closeBidInfo()},240);
}
function showBidInfo(el,i){
  clearTimeout(bidTimer);
  if(el===bidAnchor)return;
  closeBidInfo();
  const {x,query}=bidRows[i],h=x.history,avg=h?.averages?.[bidDays],c=h?.comparison;
  const panel=document.createElement('aside');
  panel.className='bid-panel';panel.tabIndex=-1;
  panel.setAttribute('aria-label','История ставки');
  panel.innerHTML='<button aria-label="Закрыть" onclick="closeBidInfo()">×</button><strong>'+rwEsc(x.sku)+'</strong><div>'+rwEsc(query)+'</div>'+
    '<p>Сейчас <b>'+bidMoney(x.bid)+'</b> · '+(avg?.complete?'Средняя': 'По известным часам')+' <b>'+(avg?.estimate?'≈ ':'')+bidMoney(avg?.avg)+'</b> CPM<br>'+
    bidRange()+' · '+(avg?.hours||0)+' из '+bidDays*24+' ч</p>'+
    (c?'<table><thead><tr><th>Полные дни</th><th>До</th><th>После</th></tr></thead><tbody>'+
    [['Даты',z=>bidDate(z.start).slice(0,5)+'–'+bidDate(z.end).slice(0,5)],['Ставка',z=>bidMoney(z.bid)],
    ['Показы',z=>z.views],['Клики',z=>z.clicks],['Расход',z=>bidMoney(z.spend)],['Заказы',z=>z.orders],['За заказ',z=>bidMoney(z.cpo)]]
    .map(([title,fn])=>'<tr><td>'+title+'</td><td>'+fn(c.before)+'</td><td>'+fn(c.after)+'</td></tr>').join('')+
    '</tbody></table><p>Заказы по рекламе WB могут добавиться позже. Паузы кампании влияют на результат.</p>':
    '<p>Пока нет сопоставимых полных дней до и после в пределах двух недель.</p>')+
    '<strong>История · МСК</strong>'+[...(h?.events||[])].reverse().map(e=>
    '<div class="bid-event">'+(e.kind==='wb'?'Журнал WB':e.kind==='gap'?'Перерыв наблюдений':e.kind==='poll'?'Между проверками':e.new?'Начало наблюдений':'Ставка не видна')+
    ' · '+(e.left?bidDate(e.left)+' — ':'')+bidDate(e.at)+'<br><b>'+(e.old?bidMoney(e.old)+' → ':'')+bidMoney(e.new)+'</b></div>').join('');
  bidAnchor=el;bidPanel=panel;el.setAttribute('aria-expanded','true');
  panel.onmouseenter=()=>clearTimeout(bidTimer);panel.onmouseleave=delayBidClose;
  document.body.append(panel);
  const a=el.getBoundingClientRect(),w=panel.offsetWidth,hp=panel.offsetHeight;
  const below=innerHeight-a.bottom-12,above=a.top-12;
  const down=below>=hp||below>=above;
  panel.style.maxHeight=Math.min(hp,Math.max(above,below))+'px';
  panel.style.left=Math.max(8,Math.min(innerWidth-w-8,a.left))+'px';
  panel.style.top=Math.max(8,down?a.bottom+4:a.top-panel.offsetHeight-4)+'px';
}
document.addEventListener('keydown',e=>{if(e.key==='Escape')closeBidInfo()});
for(const event of ['pointerdown','focusin','scroll']){
  document.addEventListener(event,e=>{
    if(bidPanel&&!bidPanel.contains(e.target)&&!bidAnchor.contains(e.target))closeBidInfo();
  },true);
}
