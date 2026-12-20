function inventoryRows(db, own, inbound, period, growth, target) {
  const complete=db.orders?.end===db.dates[0], orders=db.orders?.items||{};
  const models=new Map(), cards=new Map(), items=inbound.items;
  function card(vc){
    if(cards.has(vc))return cards.get(vc);
    const meta=own.by_vendor?.[vc], root=meta?.root||vc;
    if(!models.has(root))models.set(root,{root,name:meta?.model_name||root,own:meta?.family_stock??null,
      wb:0,transit:0,gate:0,planned:0,orders:0,cards:[],wh:new Map()});
    const group=models.get(root);
    if(meta) {group.name=meta.model_name||root; group.own=meta.family_stock??null}
    const row={vc,group,orders:0,wb:0,nms:[],parts:Object.hasOwn(db.kits,vc)?db.kits[vc]:[]};
    group.cards.push(row);cards.set(vc,row);return row;
  }
  for(const vc of new Set([...Object.keys(own.by_vendor||{}),...Object.keys(db.kits)]))card(vc);
  for(const nm of new Set([...Object.keys(db.products),...Object.keys(items),...Object.keys(orders)])){
    const p=db.products[nm]||{}, flow=items[nm]||{}, c=card(p.vendor||flow.vendor||orders[nm]?.[1]||'WB '+nm), g=c.group;
    c.nms.push(nm);
    const count=Number(orders[nm]?.[0]||0);
    c.orders+=count;g.orders+=count;
    for(const [w,n] of Object.entries(p.wh||{})){
      g.wh.set(w,(g.wh.get(w)||0)+n);c.wb+=n;g.wb+=n;
    }
    for(const key of ['transit','gate','planned'])g[key]+=flow[key]||0;
  }
  for(const g of models.values()){
    g.cards.sort((a,b)=>b.orders-a.orders);
    g.total=g.wb+g.transit+g.gate;
    g.rate=complete?g.orders/period*(1+growth/100):null;
    g.days=g.rate?g.wb/g.rate:null;
    g.cover=g.rate?g.total/g.rate:null;
    g.need=g.rate===null?null:Math.max(0,Math.ceil(g.rate*target-1e-8)-g.total-g.planned);
    g.buy=g.need===null||g.own==null||!own.fresh?null:Math.max(0,g.need-g.own);
  }
  const byOrders=(a,b)=>b.orders-a.orders;
  return {models:[...models.values()].sort(byOrders),cards:[...cards.values()].sort(byOrders),complete};
}
if(typeof module!=='undefined')module.exports=inventoryRows;
const warehouse=(()=>{
  let db,own,flow,tab,loading,rows,period=7,growth=0,target=14,query='',mode='all';
  const el=id=>document.getElementById(id),root=()=>el('page-'+tab);
  const esc=s=>String(s??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
  const num=n=>n==null?'—':n.toLocaleString('ru-RU',{maximumFractionDigits:2});
  const stamp=t=>t?new Date(t).toLocaleString('ru-RU',{timeZone:'Europe/Moscow',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}):'нет данных';
  async function api(path,body){
    const r=await fetch(RAILWAY_URL+'/api/'+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store'});
    const d=await r.json();
    if(!r.ok||d.error)throw Error(d.error||d.detail||'Нет ответа');
    return d;
  }
  async function open(id,refresh=false){
    if(tab!==id){if(tab)root().replaceChildren();mode='all';query=''}
    tab=id;
    if(refresh||!db||Date.now()-db.loaded>300000){
      root().innerHTML='<div class="empty">Сверяю остатки, заказы и поставки WB…</div>';
      try{
        if(!loading) loading=Promise.all([api('warehouse-ledger'),api('own-warehouse-stock'),api('supply-inbound')]).finally(()=>loading=null);
        const data=await loading;
        if(!data[0].updated||!data[2].items)throw Error('Неполный ответ по запасам');
        [db,own,flow]=data;db.loaded=Date.now();inboundSnapshot=flow;
        OWN_WH=own;OWN_WH_BY_VENDOR=own.by_vendor||{};OWN_WH_LOADED=true;
      }catch(e){root().innerHTML='<div class="empty">Нет полного среза. '+esc(e.message)+' <button onclick="warehouse.reload()">Повторить</button></div>';return}
    }
    if(!db.orders||db.period!==period) return loadOrders();
    layout();
  }
  let generation=0;
  async function loadOrders(){
    const seq=++generation, requested=period;
    root().innerHTML='<div class="empty">Сверяю заказы с воронкой WB за '+period+' дн.…</div>';
    try{
      const data=await api('warehouse-orders?period='+requested);
      if(seq!==generation)return;
      if(data.end!==db.dates[0]){db=null;return open(tab,true)}
      db.orders=data;db.period=requested;
      layout();
    }catch(err){
      if(seq===generation) root().innerHTML='<div class="empty">'+esc(err.message)+' <button onclick="warehouse.reload()">Повторить</button></div>';
    }
  }
  const opts=(arr,v,suffix='')=>arr.map(([k,label])=>'<option value="'+esc(k)+'" '+(k===v?'selected':'')+'>'+esc(label+suffix)+'</option>').join('');
  function layout(){
    const kits=tab==='kits';
    root().innerHTML=`<div class="iv-line"><h2>${kits?'Комплекты':'Склад'}</h2>
      <input id="ivq" type="search" aria-label="Поиск" placeholder="Артикул или модель" value="${esc(query)}">
      <select id="ivmode" aria-label="Показать">${opts(kits?[['all','Все артикулы'],['empty','Без состава'],['filled','С составом']]:[['all','Все модели'],['low','Меньше 7 дней'],['need','Нужно отгрузить'],['shared','Общий запас']],mode)}</select>
      <label>Заказы за <select id="ivperiod">${opts([7,14,21,28].map(x=>[x,x]),period,' дн.')}</select></label>
      ${kits?'':`<label>Рост <select id="ivgrowth">${opts([0,10,20,30,40].map(x=>[x,x]),growth,'%')}</select></label>
      <label>Запас на <select id="ivtarget">${opts([7,10,14,21,28,30].map(x=>[x,x]),target,' дн.')}</select></label>`}
      <button onclick="warehouse.reload()">Обновить</button><button id="ivexcel">Excel</button></div>
      <div id="ivnote"></div><div class="iv-grid" id="ivgrid"></div><dialog id="ivedit"></dialog>`;
    el('ivq').oninput=e=>{query=e.target.value;draw()};
    el('ivmode').onchange=e=>{mode=e.target.value;draw()};
    el('ivperiod').onchange=e=>{period=+e.target.value;loadOrders()};
    if(!kits){
      el('ivgrowth').onchange=e=>{growth=+e.target.value;draw()};
      el('ivtarget').onchange=e=>{target=+e.target.value;draw()};
    }
    draw();
  }
  function mkDetail(model){
    if(!db.mk?.captured)return '';
    return model.cards.flatMap(c=>c.nms.map(n=>{
      const item=db.mk.items[n];
      if(!item)return '<br><b>'+esc(c.vc)+'</b> · в mKeeper нет строки';
      const lines=Object.entries(item.wh).sort((a,b)=>parseInt(String(b[1]).replace('>',''))-parseInt(String(a[1]).replace('>','')));
      const part=fbs=>lines.filter(([w])=>/^FBS/i.test(w)===fbs).map(([w,x])=>esc(w)+' '+esc(x)).join(' · ');
      return '<br><b>'+esc(c.vc)+' · mKeeper '+stamp(db.mk.captured)+' МСК</b> · '+(part(false)||'нет данных')+(part(true)?'<br><b>FBS</b> '+part(true):'');
    })).join('');
  }
  function draw(){
    const kits=tab==='kits', q=query.trim().toLowerCase();
    const date=String(own.as_of||'').split('.').reverse().join('-');
    own.fresh=!own.zeroed&&!own.error&&!flow.stale&&date>=db.dates[6]&&date<=new Date(Date.now()+10800000).toISOString().slice(0,10);
    rows=inventoryRows(db,own,flow,period,growth,target);
    const matches=c=>[c.vc,c.group.name,...c.nms,...c.parts.map(p=>p.name)].join(' ').toLowerCase().includes(q);
    const list=kits?rows.cards.filter(c=>matches(c)&&(mode==='all'||(mode==='empty')===!c.parts.length)):
      rows.models.filter(g=>g.cards.some(matches)&&(mode==='all'||mode==='low'&&g.days!=null&&g.days<7||mode==='need'&&g.need>0||mode==='shared'&&g.cards.length>1));
    const sum=k=>list.reduce((s,r)=>s+r[k],0);
    const warnings=[!rows.complete&&'Неполная история заказов. Прогноз отключён',flow.stale&&'Поставки из кэша',!own.fresh&&!kits&&'Проверь свой склад перед закупкой',flow.review?.length&&!kits?'Вне расчёта старых поставок: '+flow.review.length:''].filter(Boolean);
    el('ivnote').innerHTML=`<b>${kits?'Артикулов':'Моделей'} ${list.length} · Заказано ${num(sum('orders'))} · На WB ${num(sum('wb'))}</b>
      <span>${db.dates[period-1]} — ${db.dates[0]} · Остатки WB ${stamp(db.updated)} · Поставки ${stamp(flow.ts*1000)} МСК · mKeeper ${db.mk?.captured?stamp(db.mk.captured)+' МСК · '+Object.keys(db.mk.items).length+' карточек':'ждём первую выгрузку'} · Свой склад ${esc(own.as_of||'без даты')}</span>
      <div>Заказы из воронки WB, без Ozon. ${kits?'Основная модель расходуется по 1 шт. на заказ. Цены комплектующих вводятся вручную.':'Дни — по доступному остатку и с учётом пути. Отгрузка учитывает также план на 7 дней. Закупка указана до учёта заказов у поставщика.'}
      <strong>${warnings.join(' · ')}</strong></div>`;
    const headers=kits?['Артикул','Основная модель','Доп. детали','Заказы','На WB','Себест., ₽','Состав']:
      ['Артикул / модель','Заказы','В день','Свой склад','На WB','В пути','Ворота','С поставками','Дней сейчас','С путём, дн.','Отгрузить','Докупить'];
    const values=list.map(r=>kits?[r.vc,r.group.name,r.parts.slice(1).map(p=>p.name+' × '+p.qty).join(', ')||'—',r.orders,r.wb,
      r.parts.length&&r.parts.every(p=>p.cost!=null)?r.parts.reduce((s,p)=>s+p.cost*p.qty,0):null,r.parts.length?'Изменить':'Задать']:
      [r.cards.map(c=>c.vc).join(', '),r.orders,r.rate,r.own,r.wb,r.transit,r.gate,r.total,r.days,r.cover,r.need,r.buy]);
    const cell=(x,i)=>'<td class="'+(!kits&&[8,9].includes(i)&&x!=null?(x<7?'red':x<14?'amber':'green'):'')+'">'+
      (typeof x==='string'?esc(x):num(x))+'</td>';
    el('ivgrid').innerHTML='<table><thead><tr>'+headers.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+values.map((v,i)=>{
      const r=list[i];
      if(kits)return '<tr>'+v.slice(0,-1).map(cell).join('')+'<td><button data-kit="'+i+'">'+v.at(-1)+'</button></td></tr>';
      return `<tr><td><button class="ivtoggle" data-expand="${i}" aria-expanded="false">▸ ${esc(r.cards[0].vc)}${r.cards.length>1?' +'+(r.cards.length-1):''}</button>${r.name!==r.cards[0].vc?'<small>'+esc(r.name)+'</small>':''}</td>${v.map((x,j)=>j?cell(x,j):'').join('')}</tr>
      <tr hidden class="ivmore"><td colspan="12"><b>Артикулы и заказы</b> ${r.cards.map(c=>esc(c.vc)+' · '+c.orders).join(' / ')}<br><b>План на 7 дней</b> ${r.planned} шт. · <b>Остатки WB</b> ${[...r.wh].sort((a,b)=>b[1]-a[1]).map(([w,n])=>esc(w)+' '+n).join(' · ')||'нет'}${mkDetail(r)}</td></tr>`;
    }).join('')+'</tbody></table>'+(list.length?'':'<div class="empty">Нет совпадений</div>');
    el('ivgrid').onclick=e=>{
      const b=e.target.closest('button');if(!b)return;
      if(b.dataset.kit!=null)return edit(list[b.dataset.kit]);
      const row=b.closest('tr').nextElementSibling;row.hidden=!row.hidden;b.setAttribute('aria-expanded',!row.hidden);
    };
    el('ivexcel').onclick=()=>{
      const book=XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(book,XLSX.utils.aoa_to_sheet([headers,...values]),kits?'Комплекты':'Склад');
      if(kits)XLSX.utils.book_append_sheet(book,XLSX.utils.aoa_to_sheet([['Артикул','Деталь','Кол-во','Цена'],...list.flatMap(c=>c.parts.map(p=>[c.vc,p.name,p.qty,p.cost]))]),'Состав');
      XLSX.writeFile(book,tab+'-'+db.dates[0]+'.xlsx');
    };
  }
  function edit(c){
    const d=el('ivedit'),g=c.group;
    const locked=g.root===c.vc&&g.cards.length>1;
    d.innerHTML=`<form><h3>${esc(c.vc)}</h3><label>Общий запас модели<select id="ivroot" ${locked?'disabled':''}>
      ${opts([...new Map([[c.vc,'Отдельный запас · '+c.vc],...rows.models.map(m=>[m.root,m.name+' · '+m.root])])],g.root)}</select></label>
      <p>${locked?'Это основной артикул группы. Переносить можно связанные артикулы.':'При смене модели остаток артикула войдёт в выбранную группу.'}</p>
      <div class="ivpart"><b>Деталь</b><b>Шт.</b><b>Цена, ₽</b></div><div id="ivparts"></div>
      <button type="button" id="ivadd">+ Деталь</button><p id="iverr" role="alert"></p>
      <div class="iv-line"><button type="button" id="ivcancel">Отмена</button><button type="submit">Сохранить</button></div></form>`;
    function add(p={},main=false){
      const line=document.createElement('div');line.className='ivpart';
      line.innerHTML=`<input required maxlength="160" aria-label="Деталь" value="${esc(p.name)}" ${main?'readonly':''}><input aria-label="Количество" required type="number" min="1" max="9999" value="${esc(p.qty||1)}" ${main?'readonly':''}><input aria-label="Цена" type="number" step="0.01" min="0" max="10000000" value="${esc(p.cost)}">${main?'':'<button type="button" aria-label="Убрать деталь">×</button>'}`;
      if(!main)line.lastChild.onclick=()=>line.remove();
      el('ivparts').append(line);
    }
    add({name:g.name,cost:c.parts[0]?.cost},true);c.parts.slice(1).forEach(p=>add(p));
    el('ivroot').onchange=e=>{
      const first=el('ivparts').firstChild;
      first.children[0].value=rows.models.find(m=>m.root===e.target.value)?.name||c.vc;
      first.children[2].value='';
    };
    el('ivadd').onclick=()=>add();el('ivcancel').onclick=()=>d.close();
    d.querySelector('form').onsubmit=async e=>{
      e.preventDefault();
      const parts=Array.from(el('ivparts').children,line=>{
        const [name,n,cost]=line.children;return {name:name.value.trim(),qty:+n.value,cost:cost.value===''?null:+cost.value};
      });
      const root=el('ivroot').value;
      e.submitter.disabled=true;
      try{
        const result=await api('warehouse-kit',{vendor:c.vc,parts,version:db.version});
        Object.assign(db,result);
        if(root!==g.root){
          try{
            const data=await api('own-warehouse-set-model',{vendor_code:c.vc,root});
            Object.assign(own,data);OWN_WH_BY_VENDOR=own.by_vendor;
          }catch(err){throw Error('Состав сохранён, привязка модели не обновилась. '+err.message)}
        }
        d.close();draw();
      }catch(err){el('iverr').textContent=err.message;e.submitter.disabled=false}
    };
    d.showModal();
  }
  return {open,reload:()=>open(tab,true)};
})();
