(()=>{
 const $=id=>document.getElementById('pe'+id);
 const esc=v=>String(v??'').replace(/[&<>"']/g,x=>'&#'+x.charCodeAt(0)+';');
 const fmt=n=>n==null?'—':Number(n).toLocaleString('ru-RU',{maximumFractionDigits:2});
 const pilot={ad:41722042,nm:2219327613,query:'смарт часы мужские'};
 let selected=pilot,page=0,seq=0,timer,detailSeq=0;
 const columns={days:'Дни',pos:'Место',ctr:'CTR, %',cpc:'Клик, ₽',cpo:'Заказ, ₽',orders:'Заказы',pace:'Заказов/день',spend:'Расход, ₽',views:'Показы',clicks:'Клики',carts:'Корзины',cpa:'Корзина, ₽',cpm:'CPM, ₽'};
 const get=async params=>{
  const r=await fetch('/api/ads/position-efficiency?'+new URLSearchParams({days:$('Days').value,...params}));
  if(!r.ok)throw Error(r.status===404?'По ключу нет данных за этот период':'Не удалось получить историю. Обнови данные.');
  return await r.json()
 };
 function table(first,rows,label,cols=columns,active=()=>false){
  return '<div class="pe-box"><table><thead><tr><th>'+first+'</th>'+Object.values(cols).map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+rows.map((r,i)=>'<tr class="'+(active(r)?'pe-current':'')+'"><td>'+label(r,i)+'</td>'+Object.keys(cols).map(k=>'<td>'+fmt(r[k])+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
 }
 async function detail(item){
  selected=item;const id=++detailSeq;
  $('Detail').textContent='Загружаю историю ключа…';
  try{
   const r=await get({ad:item.ad,nm:item.nm,query:item.query});
   if(id!==detailSeq)return;
   const best=r.best,trial=r.trial;
   $('Detail').innerHTML='<div class="pe-summary"><h3>'+esc(r.sku)+' · '+esc(r.query)+'</h3>Кампания '+item.ad+' · Последняя ставка '+fmt(r.bid)+' ₽ CPM · '+fmt(r.total.orders)+' заказов · '+fmt(r.total.spend)+' ₽ расхода<br>'+
    (best?'Проверить диапазон <b>'+best.label+'</b>. В нём минимальная цена заказа среди диапазонов с достаточной выборкой — '+fmt(best.cpo)+' ₽.':'Для сравнения нужны два диапазона хотя бы с 3 днями, 30 кликами и 5 заказами каждый.')+
    (r.pilot?'<br><b>Тест 048 Black</b> · '+esc(trial.message||'Наблюдение, ставки не меняются'):'')+'</div>'+
    (r.pilot&&trial.before?table('Этап',[trial.before,trial.after].filter(Boolean),(x,i)=>(i?'Тест':'До')+' · '+esc(x.start)+' — '+esc(x.end),{allOrders:'Все заказы товара',...columns}):'')+
    table('Место',r.bins.filter(x=>x.days),x=>esc(x.label),columns,x=>best&&x.label===best.label)+
    '<details><summary>По дням · '+r.daily.length+'</summary>'+table('Дата',r.daily,x=>esc(x.day)+(r.changes.some(c=>c[0].slice(0,10)===x.day)?' · ставка или перерыв':''),Object.fromEntries(Object.entries(columns).slice(1)))+'</details>'+
    '<details><summary>История ставок · '+r.changes.length+'</summary><div class="gs-note">Время опроса — когда увидели изменение. Пробел означает перерыв в наблюдении.</div>'+r.changes.map(([at,a,b,k])=>'<p>'+esc(at)+' · '+fmt(a)+' → '+fmt(b)+' ₽ · '+esc(k)+'</p>').join('')+'</details>';
  }catch(e){if(id===detailSeq)$('Detail').textContent=e.message}
 }
 async function list(){
  const id=++seq;$('List').textContent='Загружаю кампании…';$('Nav').hidden=true;
  try{
   const r=await get({page,sku:$('Sku').value.trim(),query:$('Word').value.trim()});
   if(id!==seq)return;
   $('Meta').textContent='С '+r.start+' по '+r.end+' · '+r.dates+' дн. с данными · '+r.skus+' товаров · '+fmt(r.count)+' связок · ставки на '+(r.observed||'—')+' МСК';
   $('List').innerHTML=r.count?table('Ключ и артикул',r.rows,(x,i)=>'<button class="pe-pick" data-pe="'+i+'">'+esc(x.query)+'<small>'+esc(x.sku)+' · №'+x.ad+'</small></button>',{bid:'Ставка, ₽',...columns},x=>x.ad===selected.ad&&x.nm===selected.nm&&x.query===selected.query):'Совпадений нет. Попробуй другой ключ или артикул.';
   $('List').onclick=e=>{let b=e.target.closest('[data-pe]');if(!b)return;
    $('List').querySelectorAll('tr').forEach(t=>t.classList.toggle('pe-current',t===b.closest('tr')));
    detail(r.rows[Number(b.dataset.pe)]);$('Detail').scrollIntoView({block:'start'})};
   $('Nav').hidden=r.count<=50;$('Prev').disabled=!page;$('Next').disabled=(page+1)*50>=r.count;$('Page').textContent=(page+1)+' / '+Math.ceil(r.count/50)
  }catch(e){if(id===seq)$('List').textContent=e.message}
 }
 window.positionPage=()=>{
  history.replaceState({section:'growth'},'','/rnp?efficiency=1');
  for(const name of ['Word','Sku'])$(name).oninput=()=>{clearTimeout(timer);timer=setTimeout(()=>{page=0;list()},280)};
  $('Days').onchange=$('Refresh').onclick=()=>{page=0;list();detail(selected)};
  $('Pilot').onclick=()=>{page=0;$('Sku').value='048 black';$('Word').value='';detail(pilot);list()};
  for(const k of ['Prev','Next'])$(k).onclick=()=>{page+=k==='Prev'?-1:1;list();$('List').scrollIntoView({block:'start'})};
  list();detail(selected)
 }
})();
