function groupRating(values){
  const valid=values.map(Number).filter(x=>x>=1&&x<=5);
  const fmt=x=>x.toLocaleString('ru-RU',{minimumFractionDigits:1,maximumFractionDigits:2});
  const min=Math.min(...valid),max=Math.max(...valid);
  return {value:valid.length?fmt(min)+(min===max?'':'–'+fmt(max)):'—',count:valid.length};
}
function rwLeaders(items){
  return items.filter(p=>p && p.thumb && !/бланк|blank/i.test(p.article)
    && /^https:\/\/(?:[a-z0-9-]+\.)*(?:wbbasket\.ru|wb\.ru|wildberries\.ru|wbcontent\.net)\//i.test(p.thumb))
    .sort((a,b)=>(b.orders7||0)-(a.orders7||0) || Number(!!b.wb_rating)-Number(!!a.wb_rating)
      || (b.report?.total||0)-(a.report?.total||0) || Number(a.nm_id)-Number(b.nm_id))
    .slice(0,5);
}
function rwPhotos(items){
  const leaders=rwLeaders(items);
  if(!leaders.length)return '';
  return '<span class="rw-photos">'+leaders.map((p,i)=>{
    const label=rwEsc(p.article)+(p.orders7==null?'':' · заказов за 7 дней: '+Number(p.orders7));
    return '<img src="'+rwEsc(p.thumb)+'" alt="" title="'+label+'" style="z-index:'+(5-i)+'" decoding="async" onerror="this.remove()">';
  }).join('')+'</span>';
}
function rwOverview(){
  const grid=document.getElementById('rwGrid'), select=document.getElementById('rwGroup');
  const products=new Map(RW.products.map(p=>[String(p.nm_id),p]));
  const names=Object.keys(RW.groups||{});
  const q=document.getElementById('rwFilter').value.trim().toLowerCase();
  const focus=grid.contains(document.activeElement)?document.activeElement.dataset.idx:null;
  grid.innerHTML=names.map((name,i)=>{
    const ids=RW.groups[name], items=ids.map(id=>products.get(String(id)));
    if(q&&![name,...ids,...items.map(p=>p?.article)].some(x=>String(x||'').toLowerCase().includes(q)))return '';
    const r=groupRating(items.map(p=>p?.wb_rating));
    return '<button type="button" aria-controls="rwDetail" data-idx="'+i+'" aria-pressed="'+(select.value===name)+'" onclick="rwOpen('+i+')">' +rwPhotos(items)+'<strong>'+rwEsc(name)+'</strong><b>'+(r.count?'<span>★</span> ':'')+r.value+'</b><small>Карточек '+ids.length+' · '+(r.count?'рейтинг есть у '+r.count:'нет рейтинга WB')+'</small></button>';
  }).join('') || '<p class="gs-note">Склейки не найдены</p>';
  if(focus!=null)grid.querySelector('[data-idx="'+focus+'"]')?.focus({preventScroll:true});
  document.getElementById('rwTitle').textContent=select.value||'Новый состав';
  document.getElementById('rwDetail').hidden=false;
}
function rwOpen(i){
  document.getElementById('rwGroup').value=Object.keys(RW.groups)[i]||'';
  rwChooseGroup();
  const detail=document.getElementById('rwDetail');
  if(detail.getBoundingClientRect().top>window.innerHeight-250)detail.scrollIntoView({block:'start'});
}

function gsBuild(data, zones){
  const ads=new Map();
  for(const r of zones||[]){
    const id=String(r.nmId);
    if(!ads.has(id))ads.set(id,{spend:0,search:0,clicks:0,ordersAd:0,views:0});
    const ad=ads.get(id);
    ad.spend+=Number(r.sum||0);
    if(r.placement==='search'&&r.conversionType==='direct'){
      ad.search+=Number(r.sum||0);ad.clicks+=Number(r.clicks||0);
      ad.ordersAd+=Number(r.orders||0);ad.views+=Number(r.views||0);
    }
  }
  return Object.entries(data.groups).map(([name,ids])=>{
    const members=[...new Set(ids.map(String))].map(id=>{
      const item=data.rows[id],ad=ads.get(id);
      return {id,name:data.articles[id]||id,...item,...(zones?ad||{spend:0,search:0,clicks:0,ordersAd:0,views:0}:{})};
    }).sort((a,b)=>(b.orders||0)-(a.orders||0)||(b.spend||0)-(a.spend||0));
    const g={name,members};
    for(const field of ['orders','previous','amount','stock','carts','spend','search','ordersAd','clicks','views']){
      const valid=members.filter(m=>Number.isFinite(m[field]));
      if(valid.length)g[field]=valid.reduce((sum,m)=>sum+m[field],0);
    }
    const leaders=members.filter(m=>m.ordersAd>=5&&m.search>0&&m.stock>0&&m.orders>0&&m.ordersAd<=m.orders&&m.stock*data.days>=7*m.orders)
      .sort((a,b)=>a.search/a.ordersAd-b.search/b.ordersAd).slice(0,2);
    for(const m of leaders)m.leader=true;
    g.leaders=leaders;
    return g;
  }).sort((a,b)=>(b.orders||0)-(a.orders||0));
}
let gsData=null,gsZones=null,gsSeq=0;
const gsOpen=new Set();
const gsEl=id=>document.getElementById(id);
function gsDraw(){
  if(!gsData)return;
  const q=gsEl('gsFind').value.toLowerCase().trim();
  const money=n=>Number.isFinite(n)?Math.round(n).toLocaleString('ru-RU')+' ₽':'—';
  const num=n=>n==null?'—':n.toLocaleString('ru-RU');
  const cell=(value,hint='')=>'<span>'+value+(hint?'<small>'+hint+'</small>':'')+'</span>';
  function line(m,i){
    const group=!!m.members, open=gsOpen.has(m.name);
    const delta=m.previous!=null&&m.orders!=null?m.orders-m.previous:null;
    const hint=group?m.members.length+' карт. · '+(!gsZones?'нет данных поиска':m.leaders.length?m.leaders.map(l=>rwEsc(l.name)).join(' / '):'без лидера'):
      (m.leader?'<em>Кандидат в лидеры</em>':m.id);
    const tag=group?'button':'div';
    return '<'+tag+' class="gs-line '+(group?'gs-row':'gs-item')+'" '+(group?'aria-expanded="'+open+'" onclick="gsToggle('+i+',this)"':'')+'>'+
      cell((group?(open?'▾ ':'▸ '):'')+rwEsc(m.name),hint)+
      cell(num(m.orders),delta==null?'':'<b class="'+(delta<0?'neg':delta>0?'pos':'')+'">'+(delta>0?'+':'')+num(delta)+'</b> к '+num(m.previous))+
      cell(money(m.amount),m.carts==null?'':num(m.carts)+' корз.')+cell(money(m.spend),m.orders?money(m.spend/m.orders)+' / шт.':'')+
      cell(m.amount&&m.spend!=null?(100*m.spend/m.amount).toFixed(1).replace('.',',')+'%':'—')+
      cell(num(m.stock),m.orders&&m.stock!=null?Math.floor(m.stock*gsData.days/m.orders)+' дн.':'')+
      cell(money(m.search),m.views?num(m.views)+' пок.':'')+cell(num(m.clicks),m.clicks?money(m.search/m.clicks)+' CPC':'')+
      cell(num(m.ordersAd))+cell(m.ordersAd?money(m.search/m.ordersAd):'—')+'</'+tag+'>';
  }
  const groups=gsBuild(gsData,gsZones);
  const html=groups.map((g,i)=>{
    if(q&&![g.name,...g.members.map(m=>m.name+' '+m.id)].some(s=>s.toLowerCase().includes(q)))return '';
    return line(g,i)+(gsOpen.has(g.name)?g.members.map(m=>line(m)).join(''):'');
  }).join('');
  gsEl('gsRoot').innerHTML=html?'<div class="gs-note">Раскрой склейку для сравнения. Кандидаты — до двух карточек с самой низкой ценой заказа в поиске, от 5 прямых заказов и с запасом WB от 7 дней. Это отбор для проверки, ставки не меняются.</div><div class="gs-list"><div class="gs-line gs-head">'+
    ['Склейка / кандидаты','Все заказы','Сумма','Реклама','ДРР','На WB','Поиск, ₽','Клики','Заказы из поиска','Цена заказа'].map(x=>cell(x)).join('')+'</div>'+html+'</div>':'Склейки не найдены';
}
function gsToggle(i,btn){
  const name=gsBuild(gsData,gsZones)[i].name;
  if(gsOpen.has(name))gsOpen.delete(name);else gsOpen.add(name);
  const left=btn.parentElement.scrollLeft;
  gsDraw();
  const list=gsEl('gsRoot').querySelector('.gs-list');
  list.scrollLeft=left;
  list.querySelector('[onclick^="gsToggle('+i+',"]').focus({preventScroll:true});
}
async function gsLoad(refresh=false){
  const seq=++gsSeq, days=Number(gsEl('gsDays').value);
  gsData=gsZones=null;
  gkRows=null;gkLimit.clear();gkMessage='';gkDraw();
  gsEl('gsRoot').replaceChildren();gsEl('gsDates').textContent='';
  const status=gsEl('gsStatus');status.textContent='Получаем заказы WB…';
  async function get(url,method='GET'){
    const res=await fetch(RAILWAY_URL+url,{method,cache:'no-store'});
    const result=await res.json();
    if(!res.ok)throw Error(result.detail||'Ошибка '+res.status);
    return result;
  }
  try{
    const data=await get('/api/group-sales?days='+days+'&refresh='+refresh);
    if(seq!==gsSeq)return;
    gsData={...data,days};gsDraw();if(!gsEl("gkView").hidden)gkFetch();
    const date=d=>d.split('-').reverse().join('.');
    gsEl('gsDates').textContent=date(data.start)+' — '+date(data.end)+'  ·  Сравнение с '+date(data.past.start)+' — '+date(data.past.end)+'  ·  '+Object.keys(data.groups).length+' склеек';
    status.textContent='Загружаем расходы и поиск…';
    const url='/api/ads/placements?start='+data.start+'&end='+data.end;
    let report=await get(url+'&refresh='+refresh,'POST');
    for(let i=0;i<50&&seq===gsSeq;i++){
      if(report.status==='busy'||report.status==='loading'){
        status.textContent='Собираем рекламу WB · '+(report.done||0)+' из '+(report.total||'…')+' кампаний';
        await new Promise(resolve=>setTimeout(resolve,4500));
        if(seq!==gsSeq)return;
      }
      report=await get(url,report.status==='busy'?'POST':'GET');
      if(report.rows||report.status==='error')break;
    }
    if(seq!==gsSeq)return;
    if(!report.rows?.length||report.start!==data.start||report.end!==data.end||report.rows.some(r=>r.currency&&r.currency!=='RUB'))throw Error(report.error||'Нет полного отчёта по рекламе');
    gsZones=report.rows;gsDraw();gkDraw();
    status.textContent='Реклама WB · '+report.updated.slice(0,16).replace('T',' ')+' МСК'+(report.warning?' · обновление не удалось, показан сохранённый отчёт':'');
  }catch(e){if(seq===gsSeq&&!gsData){gkMessage=e.message;gkDraw()}if(seq===gsSeq)status.textContent=(gsData?'Реклама недоступна. ':'')+e.message;}
}

// WB keyword orders are attributed by cluster. They are never added to funnel orders.
function gsKeywordGroups(data,rows){
  const index=new Map(), groups=gsBuild(data,null);
  for(const g of groups){
    g.words=new Map();
    for(const m of g.members)index.set(m.id,{g,m});
  }
  for(const r of rows){
    const pair=index.get(String(r.nm)), query=String(r.query||'').trim().toLowerCase().replace(/\s+/g,' ');
    if(!pair||!query)continue;
    const {g,m}=pair;
    if(!g.words.has(query))g.words.set(query,{query,byId:new Map(),spend:0,orders:0});
    const w=g.words.get(query);
    if(!w.byId.has(m.id))w.byId.set(m.id,{m,spend:0,orders:0,views:0,clicks:0,atbs:0,weighted:0,weight:0});
    const t=w.byId.get(m.id);
    for(const k of ['spend','orders','views','clicks','atbs'])t[k]+=Number(r[k]||0);
    if(r.position>0&&r.views>0){t.weighted+=r.position*r.views;t.weight+=r.views}
  }
  for(const g of groups){
    g.words=[...g.words.values()];
    for(const w of g.words){
      w.items=[...w.byId.values()];
      for(const t of w.items){
        w.spend+=t.spend;w.orders+=t.orders;
        t.cpo=t.orders&&t.spend>0?t.spend/t.orders:null;
        t.cover=t.m.orders>0&&t.m.stock!=null?Math.floor(t.m.stock*data.days/t.m.orders):null;
        t.reason=t.orders>t.m.orders&&t.m.orders!=null?'Сверить атрибуцию':
          t.orders<5?(t.orders?'Мало заказов':'Без заказов'):!t.cpo?'Нет расхода':
          t.cover==null?'Нет данных о запасе':t.cover<7?'Мало запаса':'';
      }
      w.items.sort((a,b)=>(a.cpo??Infinity)-(b.cpo??Infinity)||b.orders-a.orders||b.spend-a.spend);
      w.picks=w.items.filter(t=>!t.reason).slice(0,2);
    }
    g.words.sort((a,b)=>b.spend-a.spend||b.orders-a.orders);
  }
  return groups;
}
let gkRows=null,gkMessage='',gkRequest=0;
const gkExpanded=new Set(),gkLimit=new Map();
function gkMode(show){
  advisorMode(false);
  gsEl('gkView').hidden=gsEl('gkQuery').hidden=!show;
  gsEl('gsRoot').hidden=gsEl('gsStatus').hidden=show;
  for(const id of ['gkTab','gsTabTotals']){
    const on=(id==='gkTab')===show;
    gsEl(id).classList.toggle('on',on);gsEl(id).setAttribute('aria-pressed',String(on));
  }
  const locationUrl=new URL(location.href);
  locationUrl.searchParams.delete('advisor');
  if(show)locationUrl.searchParams.set('keys','1');else locationUrl.searchParams.delete('keys');
  history.replaceState(history.state,'',locationUrl);
  if(show&&gsData){
    if(!gkRows&&!gkMessage)gkFetch();else gkDraw();
  }
}
async function gkFetch(){
  const req=++gkRequest,seq=gsSeq;
  const {start,end}=gsData;
  gkMessage='Загружаем поисковые запросы WB…';gkDraw();
  try{
    const res=await fetch(RAILWAY_URL+'/api/ads/keywords?'+new URLSearchParams({start,end}),{cache:'no-store'});
    if(!res.ok)throw Error('Не удалось получить ключи WB. Повтори загрузку.');
    const data=await res.json();
    if(req!==gkRequest||seq!==gsSeq)return;
    if(data.missing?.length)throw Error('Нет статистики за '+data.missing.join(', ')+'. Сравнение за неполный период отключено.');
    gkRows=gsKeywordGroups(gsData,data.rows);gkMessage='';
  }catch(e){if(req!==gkRequest||seq!==gsSeq)return;gkMessage=e.message}
  gkDraw();
}
function gkDraw(){
  const out=gsEl('gkView');
  if(out.hidden)return;
  if(!gkRows){
    out.innerHTML='<p role="status">'+rwEsc(gkMessage||'Получаем заказы WB…')+'</p>'+
      (gsData&&!gkMessage.includes('Загружаем')?'<button class="action-btn" onclick="gkFetch()">Повторить</button>':'');
    return;
  }
  const normalize=s=>s.toLowerCase().trim().replace(/[-‑–—\s]+/g,' ');
  const q=normalize(gsEl('gkQuery').value);
  const overall=new Map(gsBuild(gsData,gsZones).map(g=>[g.name,g.ordersAd>0?g.search/g.ordersAd:null]));
  const article=gsEl('gsFind').value.toLowerCase().trim();
  const num=(n,d=0)=>Number.isFinite(n)?n.toLocaleString('ru-RU',{maximumFractionDigits:d}):'—';
  const rub=(n,d=0)=>Number.isFinite(n)?num(n,d)+' ₽':'—';
  const blocks=gkRows.map((g,i)=>{
    if(article&&![g.name,...g.members.map(m=>m.name+' '+m.id)].some(s=>s.toLowerCase().includes(article)))return '';
    const words=q?g.words.filter(w=>normalize(w.query).includes(q)).sort((a,b)=>Number(normalize(b.query)===q)-Number(normalize(a.query)===q)):g.words;
    if(q&&!words.length)return '';
    const average=overall.get(g.name);
    const limit=gkLimit.get(i)||8;
    const body=words.slice(0,limit).map(w=>{
      const key=i+':'+w.query;
      const label=w.picks.map(t=>{
        const over=average>0&&t.cpo>average;
        return '<span>'+rwEsc(t.m.name)+' <b'+(over?' class="gk-high"':'')+'>'+rub(t.cpo)+(over?' ↑':'')+'</b></span>';
      }).join('');
      return '<details class="gk-word" data-key="'+rwEsc(key)+'" '+(gkExpanded.has(key)?'open':'')+' ontoggle="gkRemember(this)">'+
        '<summary><strong>'+rwEsc(w.query)+'</strong><span>'+rub(w.spend)+' · заказов '+num(w.orders)+'</span><span class="gk-picks">'+(label||'Пока без кандидата')+'</span></summary>'+
        '<div class="gk-scroll"><table><thead><tr>'+['Артикул','Заказ, ₽','Заказы','Расход, ₽','Показы','Клики','CTR','CPC, ₽','Корзины','Позиция','Запас WB'].map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+
        w.items.map(t=>{
          const rank=w.picks.indexOf(t);
          const info=rank>=0?(rank===0?'Первый кандидат':'Второй кандидат'):t.reason||'Дороже лидеров';
          return '<tr><td>'+rwEsc(t.m.name)+'<small class="'+(rank>=0?'gk-best':'')+'">'+info+'</small></td>'+
            [num(t.cpo,2),num(t.orders),num(t.spend,2),num(t.views),num(t.clicks),t.views?num(t.clicks*100/t.views,2)+'%':'—',t.clicks?num(t.spend/t.clicks,2):'—',num(t.atbs),t.weight?num(t.weighted/t.weight,1):'—',t.cover==null?'—':t.cover+' дн.'].map(x=>'<td>'+x+'</td>').join('')+'</tr>';
        }).join('')+'</tbody></table></div></details>';
    }).join('');
    return '<section class="gk-block"><h3>'+rwEsc(g.name)+' <small>Запросов '+words.length+(q?' · расход по совпадениям ':' · расход ')+rub(words.reduce((s,w)=>s+w.spend,0))+(average?' · поиск в среднем '+rub(average)+' за заказ':'')+'</small></h3>'+
      (body?'<div class="gk-head"><span>Запрос</span><span>Расход и заказы WB</span><span>Кандидаты · цена заказа</span></div>'+body:'<p class="gs-note">В отчёте WB нет ключей этой склейки.</p>')+
      (words.length>limit?'<button class="action-btn" onclick="gkLimit.set('+i+','+(limit+20)+');gkDraw()">Ещё '+Math.min(20,words.length-limit)+'</button>':'')+'</section>';
  }).join('');
  out.innerHTML='<p class="gs-note">Запросы по убыванию расхода. Нажми на запрос для сравнения карточек. До двух кандидатов по минимальной цене заказа, от 5 заказов по ключу и запаса WB на 7 дней. '+(gsZones?'↑ — дороже среднего заказа из поиска по склейке.':'Средняя цена заказа по поиску пока недоступна.')+' Рейтинг по цене заказа не учитывает маржу. Заказы по ключам учитываются по атрибуции WB. Ставки не меняются.</p>'+(blocks||'<p>Совпадений нет. Проверь запрос или артикул.</p>');
}
function gkRemember(el){
  if(!el.isConnected)return;
  if(el.open)gkExpanded.add(el.dataset.key);else gkExpanded.delete(el.dataset.key);
}
