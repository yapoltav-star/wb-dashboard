function groupRating(values){
  const valid=values.map(Number).filter(x=>x>=1&&x<=5);
  const fmt=x=>x.toLocaleString('ru-RU',{minimumFractionDigits:1,maximumFractionDigits:2});
  const min=Math.min(...valid),max=Math.max(...valid);
  return {value:valid.length?fmt(min)+(min===max?'':'–'+fmt(max)):'—',count:valid.length};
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
    return '<button type="button" aria-controls="rwDetail" data-idx="'+i+'" aria-pressed="'+(select.value===name)+'" onclick="rwOpen('+i+')"><strong>'+rwEsc(name)+'</strong><b>'+(r.count?'<span>★</span> ':'')+r.value+'</b><small>Карточек '+ids.length+' · '+(r.count?'рейтинг есть у '+r.count:'нет рейтинга WB')+'</small></button>';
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
    gsData={...data,days};gsDraw();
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
    gsZones=report.rows;gsDraw();
    status.textContent='Реклама WB · '+report.updated.slice(0,16).replace('T',' ')+' МСК'+(report.warning?' · обновление не удалось, показан сохранённый отчёт':'');
  }catch(e){if(seq===gsSeq)status.textContent=(gsData?'Реклама недоступна. ':'')+e.message;}
}
