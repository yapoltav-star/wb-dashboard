/* Ratings are evidence from our seller account. Scenarios never change WB reviews. */
let RW_EDITING = false;
let RW = {products: [], groups: {}}, RW_SELECTED = new Set(), rwPoll, rwLoaded = false;
const rwEsc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function rwScenario(stars, add, remove) {
  const counts = {};
  for(let star=1; star<=5; star++) counts[star] = Math.max(0, Number(stars[star] || 0) - Math.min(Number(stars[star] || 0), Number(remove[star] || 0)));
  counts[5] += add;
  const total = Object.values(counts).reduce((a,b)=>a+b,0);
  const sum = Object.entries(counts).reduce((n,[star,count])=>n+Number(star)*count,0);
  const mean = total ? sum/total : null;
  const shown = mean == null ? null : Math.round((mean+Number.EPSILON)*10)/10;
  const target = shown == null || shown>=5 ? null : Math.round((shown+0.05)*100)/100;
  const need = target == null ? null : Math.max(0, Math.ceil((target*total-sum-1e-9)/(5-target)));
  const exclusions = {};
  let deficit = target == null ? 0 : Math.max(0, target*total-sum);
  for(let star=1;star<=4 && deficit>1e-9;star++) {
    if(target<=star) continue;
    const count=Math.min(counts[star], Math.ceil((deficit-1e-9)/(target-star)));
    if(count) {exclusions[star]=count;deficit-=count*(target-star);}
  }
  return {counts,total,sum,mean,shown,target,need,exclusions};
}
async function loadRatingWorkspace(force=false) {
  clearTimeout(rwPoll);
  const mode=document.getElementById('rwSource').value, excel=mode==='excel';
  document.getElementById('rwUploadButton').hidden=!excel;
  const status=document.getElementById('rwStatus');
  status.textContent='Загружаем рейтинги своего кабинета…';
  try {
    const response=await fetch(`${RAILWAY_URL}/api/rating-workspace?refresh_data=${force}&excel=${excel}&raw=${mode==='raw'}`);
    const data=await response.json();
    if(!response.ok) throw new Error(data.detail || 'Ошибка загрузки');
    if(mode !== document.getElementById('rwSource').value) return;
    if(!excel && !data.products?.length && !RW.products.length){
      try{
        const res=await fetch(RAILWAY_URL+'/api/group-sales?days=7');
        if(res.ok&&!RW.products.length&&document.getElementById('rwSource').value==='api'){
          const quick=await res.json();
          data.groups=quick.groups;
          data.quick=true;
          data.products=Object.entries(quick.articles).map(([nm_id,article])=>({
            nm_id,article,stars:{},wb_rating:quick.rows[nm_id]?.rating||null
          }));
        }
      }catch{ /* Continue polling for the full rating report. */ }
    }
    if(data.products?.length) {
      RW=data;rwAdvice(data);
      const select=document.getElementById('rwGroup'), previous=select.value;
      select.innerHTML='<option value="">Новый состав</option>'+Object.keys(RW.groups).map(name=>`<option value="${rwEsc(name)}">${rwEsc(name)}</option>`).join('');
      if(Object.hasOwn(RW.groups,previous)) {
        select.value=previous;
        if(!RW_EDITING)RW_SELECTED=new Set(RW.groups[previous].map(String));
      }else if(previous)rwLoaded=false;
      if(!rwLoaded) { rwLoaded=true; const first=Object.keys(RW.groups)[0]; if(first) {select.value=first;rwChooseGroup();} }
      drawRatingWorkspace();
    }
    status.textContent=data.error || (data.syncing ? 'Получаем оценки WB за год. Это может занять несколько минут…' : `Получено ${data.updated_at || '—'}`);
    if(data.syncing) rwPoll=setTimeout(()=>loadRatingWorkspace(),3000);
  } catch(error) {status.textContent=error.message;}
}
async function rwUploadReport(input) {
  const file=input.files[0];if(!file) return;
  const status=document.getElementById('rwStatus'), button=document.getElementById('rwUploadButton');
  if(file.size>12*1024*1024) {status.textContent='Максимальный размер файла — 12 МБ';input.value='';return;}
  button.disabled=true;status.textContent='Проверяем и сохраняем отчёт WB…';
  clearTimeout(rwPoll);
  try {
    const form=new FormData();form.append('file',file);
    const response=await fetch(`${RAILWAY_URL}/api/rating-workspace/report`,{method:'POST',body:form});
    const result=await response.json();if(!response.ok) throw new Error(result.detail || 'Ошибка загрузки');
    RW_SELECTED=new Set(result.nm_ids.map(String));
    document.getElementById('rwGroup').value='';
    document.getElementById('rwGroupName').value='';
    RW_EDITING=false;
    await loadRatingWorkspace();
    rwResetScenario();
    status.textContent=`Отчёт сохранён: ${result.count} товаров · ${result.period_from} — ${result.period_to}.${result.warning_count?` Корректировки WB у ${result.warning_count} товаров сохранены со знаком минус.`:''} Остальные товары не изменены.`;
  }catch(error){status.textContent=error.message;}
  finally {button.disabled=false;input.value='';}
}
function rwChooseGroup() {
  const name=document.getElementById('rwGroup').value;
  document.getElementById('rwDeleteGroup').dataset.confirm='';
  document.getElementById('rwDeleteGroup').textContent='Удалить склейку';
  RW_SELECTED=new Set((RW.groups[name] || []).map(String));
  document.getElementById('rwGroupName').value=name;
  RW_EDITING=!name;
  document.getElementById('rwSearch').value='';
  rwResetScenario();
}
function rwToggleCompositionEditor() {
  RW_EDITING=!RW_EDITING;
  document.getElementById('rwSearch').value='';
  drawRatingWorkspace();
}
function rwResetScenario() {
  ['rwAdd5','rwRemove1','rwRemove2','rwRemove3','rwRemove4'].forEach(id=>document.getElementById(id).value='0');
  drawRatingWorkspace();
}
function rwToggle(nm, checked) {
  if(checked) RW_SELECTED.add(nm); else RW_SELECTED.delete(nm);
  drawRatingWorkspace();
}
async function rwSaveGroup() {
  const name=document.getElementById('rwGroupName').value.trim();
  const status=document.getElementById('rwStatus');
  if(!name || !RW_SELECTED.size) {status.textContent='Введите название и выберите товары для склейки';return;}
  const groups={...RW.groups,[name]:[...RW_SELECTED]};
  try {
    const response=await fetch(`${RAILWAY_URL}/api/rating-workspace/groups`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({groups})});
    const data=await response.json();if(!response.ok) throw new Error(data.detail || 'Ошибка сохранения');
    RW.groups=data.groups;rwAdvice({});
    const select=document.getElementById('rwGroup');
    select.innerHTML='<option value="">Новый состав</option>'+Object.keys(RW.groups).map(g=>`<option value="${rwEsc(g)}">${rwEsc(g)}</option>`).join('');
    select.value=name;RW_EDITING=false;document.getElementById('rwSearch').value='';drawRatingWorkspace();status.textContent='Склейка сохранена';
  }catch(error){status.textContent=error.message;}
}
async function rwDeleteGroup() {
  const select=document.getElementById('rwGroup'), name=select.value;
  const button=document.getElementById('rwDeleteGroup'), status=document.getElementById('rwStatus');
  if(!name || !Object.hasOwn(RW.groups,name)) return;
  if(button.dataset.confirm!==name) {
    button.dataset.confirm=name;button.textContent='Подтвердить удаление';
    status.textContent=`Удалить склейку «${name}»? Товары и отчёты сохранятся.`;return;
  }
  button.disabled=true;
  try {
    const groups={...RW.groups};delete groups[name];
    const response=await fetch(`${RAILWAY_URL}/api/rating-workspace/groups`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({groups})});
    const data=await response.json();if(!response.ok) throw new Error(data.detail || 'Ошибка удаления');
    RW.groups=data.groups;rwAdvice({});
    select.innerHTML='<option value="">Новый состав</option>'+Object.keys(RW.groups).map(g=>`<option value="${rwEsc(g)}">${rwEsc(g)}</option>`).join('');
    select.value=Object.keys(RW.groups)[0] || '';rwChooseGroup();
    status.textContent=`Склейка «${name}» удалена`;
  }catch(error){status.textContent=error.message;}
  finally{button.disabled=false;}
}
function rwReportUsable(report) {
  return Boolean(report && report.scenario_usable !== false && report.total >= 0 &&
    Object.values(report.stars).every(value => value >= 0));
}
function drawRatingWorkspace() {
  if(typeof rwOverview==="function")rwOverview();
  document.getElementById('rwDetail').classList?.toggle('rwQuick',!!RW.quick);
  const selected=RW.products.filter(p=>RW_SELECTED.has(p.nm_id));
  const stars={1:0,2:0,3:0,4:0,5:0};
  selected.forEach(p=>{for(let star=1;star<=5;star++) stars[star]+=Number(p.stars[star] || 0);});
  const covered=selected.filter(p=>p.report);
  const periods=[...new Set(covered.map(p=>`${p.report.period_from} — ${p.report.period_to}`))];
  const invalid=covered.filter(p=>!rwReportUsable(p.report));
  const complete=selected.length>0 && covered.length===selected.length && periods.length===1 && Object.values(stars).every(value=>value>=0);
  const info=document.getElementById('rwReportInfo');
  const sumReport=key=>covered.reduce((sum,p)=>sum+Number(p.report[key] || 0),0);
  const sources=[...new Set(covered.map(p=>`${p.report.filename} · загружен ${p.report.uploaded_at}`))];
  const api=RW.source==='wb_api';
  info.textContent=api ? `WB API · ${RW.period_from} — ${RW.period_to} · ${selected.length?'Оценок в составе — '+sumReport('total').toLocaleString('ru-RU'):'Выберите товары для расчёта'}` : !selected.length?'Выберите товары или загрузите отчёт.':!covered.length?'Для выбранных товаров ещё нет отчёта WB. Загрузите его для расчёта.':
    `Отчёт есть для ${covered.length} из ${selected.length} товаров. Период: ${periods.join('; ')}. Исключено: ${sumReport('excluded')}; не прошли модерацию: ${sumReport('moderation')}; отложено: ${sumReport('deferred')}. ${sources.join('; ')}${invalid.length?` Корректировки WB у ${invalid.length} товаров учтены со знаком минус.`:''}${complete?'':periods.length===1 && covered.length===selected.length?' В итоге по отдельным звёздам остались отрицательные значения — прогноз недоступен.':' Для общего расчёта загрузите отчёты за одинаковый период для всех выбранных товаров.'}`;
  if(RW.quick)info.textContent='Состав и рейтинг WB доступны. Разбивка по звёздам появится после загрузки годового отчёта.';
  const removals={};
  for(let star=1;star<=4;star++) {
    const input=document.getElementById('rwRemove'+star); const available=complete?stars[star]:0; input.max=available; input.disabled=!complete;
    input.value=String(Math.min(available,Math.max(0,Math.floor(Number(input.value)||0))));
    removals[star]=Number(input.value);
  }
  const addInput=document.getElementById('rwAdd5');addInput.disabled=!complete;addInput.value=String(Math.max(0,Math.floor(Number(addInput.value)||0)));
  const base=rwScenario(complete?stars:{},0,{}), scenario=rwScenario(complete?stars:{},complete?Number(addInput.value):0,complete?removals:{});
  const format=n=>n==null?'—':n.toLocaleString('ru-RU',{maximumFractionDigits:5});
  const wb=selected.map(p=>p.wb_rating).filter(v=>v!=null);
  const unique=[...new Set(wb)];
  const actual=typeof groupRating==='function'?groupRating(wb).value:selected.length && wb.length===selected.length && unique.length===1 ? format(unique[0]) : unique.length>1 ? 'Различается' : 'Нет данных';
  document.getElementById('rwCards').innerHTML=[['Рейтинг WB по выбранным',actual],[api?'Среднее за 365 дней':'Среднее по отчёту WB',format(base.mean)],['Прогноз сценария',format(scenario.mean)],['Оценок в расчёте',complete?format(base.total):'—']].map(([label,value])=>`<div class="card"><div class="card-l">${label}</div><div class="card-v">${value}</div></div>`).join('');
  document.getElementById('rwForecast').textContent=!complete && invalid.length?'После учёта корректировок WB итоговые количества по отдельным звёздам отрицательные либо отчёты неполные. Для такого состава прогноз недоступен.':scenario.mean==null && api?'Нет оценок для расчёта.':scenario.mean==null?'Для сценария нужны отчёты WB за одинаковый период по всем выбранным товарам.':scenario.need==null?'Расчётное округление: 5,0.':`Расчётное округление ${format(scenario.shown)} → ${format(Math.round((scenario.shown+0.1)*10)/10)}: нужно ещё ${scenario.need} оценок 5★ (порог среднего ${format(scenario.target)}).`;
  const exclusionPlan=Object.entries(scenario.exclusions).map(([star,count])=>`${count} × ${star}★`).join(' + ');
  if(exclusionPlan) document.getElementById('rwForecast').textContent+=` Альтернатива в сценарии: исключить ${exclusionPlan}.`;
  const q=document.getElementById('rwSearch').value.trim().toLowerCase();
  const only=!RW_EDITING;
  document.getElementById('rwEditComposition').textContent=RW_EDITING?'Готово':'Изменить состав';
  document.getElementById('rwSaveComposition').hidden=!RW_EDITING;
  document.getElementById('rwDeleteGroup').hidden=!document.getElementById('rwGroup').value;
  document.getElementById('rwGroupName').hidden=!RW_EDITING;
  document.getElementById('rwCompositionHint').textContent=RW_EDITING?'Выберите товары галочками и сохраните состав.':'Показаны только артикулы выбранного состава.';
  const products=RW.products.filter(p=>(!only || RW_SELECTED.has(p.nm_id)) && `${p.article} ${p.nm_id}`.toLowerCase().includes(q)).sort((a,b)=>Number(!a.wb_rating)-Number(!b.wb_rating));
  document.getElementById('rwSelection').textContent=`В составе: ${selected.length} товаров`;
  const cells=p=>[5,4,3,2,1].map(star=>`<td class="num">${format(p.stars[star] || 0)}</td>`).join('');
  document.getElementById('rwTable').innerHTML=`<div style="overflow:auto"><table class="wb-prod-tbl"><thead><tr><th>В составе</th><th>Артикул</th><th>5★</th><th>4★</th><th>3★</th><th>2★</th><th>1★</th><th>Всего</th><th>Среднее</th><th>Рейтинг WB</th>${api?'':`<th>Исключено</th><th>Не прошли модерацию</th><th>Отложено</th>`}<th>Период</th></tr></thead><tbody><tr class="total-row"><td></td><td>Итого выбранных</td>${complete?cells({stars}):'<td>—</td>'.repeat(5)}<td>${complete?format(base.total):'—'}</td><td>${format(base.mean)}</td><td>${rwEsc(actual)}</td>${api?'':`<td>${complete?format(sumReport('excluded')):'—'}</td><td>${complete?format(sumReport('moderation')):'—'}</td><td>${complete?format(sumReport('deferred')):'—'}</td>`}<td>${rwEsc(periods.join('; '))}</td></tr>${products.map(p=>{const calc=rwScenario(rwReportUsable(p.report)?p.stars:{},0,{});return `<tr><td><input type="checkbox" aria-label="Учесть ${rwEsc(p.article)}" ${RW_SELECTED.has(p.nm_id)?'checked':''} onchange="rwToggle('${p.nm_id}',this.checked)"></td><td>${rwEsc(p.article)}<div class="nmid">${p.nm_id}</div>${p.report&&!rwReportUsable(p.report)?'<div style="font-size:11px;color:var(--red)">Корректировки WB со знаком минус</div>':''}</td>${p.report?cells(p):'<td>—</td>'.repeat(5)}<td>${p.report?format(p.report.total):'—'}</td><td>${format(calc.mean)}</td><td>${format(p.wb_rating)}</td>${api?'':`<td>${p.report?format(p.report.excluded):'—'}</td><td>${p.report?format(p.report.moderation):'—'}</td><td>${p.report?format(p.report.deferred):'—'}</td>`}<td>${p.report?rwEsc(p.report.period_from+' — '+p.report.period_to):'Нет отчёта'}</td></tr>`;}).join('')}</tbody></table></div>`;
}

async function rwSyncWBGroups() {
  const button=document.getElementById('rwSyncWBGroups'), status=document.getElementById('rwStatus');
  button.disabled=true;button.textContent='Сверяем склейки…';clearTimeout(rwPoll);
  status.textContent='Читаем все карточки WB. Обновится только состав групп на этом сайте.';
  try {
    const response=await fetch(`${RAILWAY_URL}/api/rating-workspace/sync-wb-groups`,{method:'POST'});
    const result=await response.json();
    if(!response.ok) throw new Error(result.detail || 'Не удалось сверить склейки');
    RW_EDITING=false;RW_SELECTED.clear();rwLoaded=false;
    await loadRatingWorkspace(true);
    status.textContent=`Сверено с WB: ${result.group_count} склеек, ${result.grouped_cards} товаров в них. Проверено карточек: ${result.card_count}. Прежние составы сохранены в резервной копии.`;
  } catch(error) {status.textContent=error.message;}
  finally {button.disabled=false;button.textContent='Сверить склейки с WB';}
}

function rwAdvice(data) {
  const box=document.getElementById('rwAdvisor');
  if(!box)return;
  const a=data.advisor;
  box.hidden=data.source!=='wb_api'||!a;
  if(box.hidden)return;
  const fmt=(v,n=4)=>v==null?'—':v.toFixed(n).replace('.',',');
  const label=['','Проверить расхождение','Усилить','Удержать','Поднять рейтинг','У порога · сверить с WB'];
  const alerts=a.groups.filter(g=>(!g.matched&&g.wb&&Math.min(Math.abs(g.mean-g.floor),Math.abs(g.mean-g.floor-.1))<.01)||g.changed || (g.wb && g.prev>g.wb) || (g.matched && g.mean<g.floor+.01));
  const names=g=>rwEsc(g.name);
  const plan=p=>`<div class="ra-plan"><div><strong>${p.articles.map(rwEsc).join(' + ')}</strong><br>${p.count} оценок 5★ · ${label[p.kind]}</div>
    <div>Из ${rwEsc(p.source)}<br><b>${fmt(p.before)} → ${fmt(p.after)}</b> · порог ${fmt(p.floor,2)}</div>
    <div>В ${rwEsc(p.target)}<br><b>${fmt(p.start)} → ${fmt(p.end)}</b>${[1,5].includes(p.kind)?' · среднее расходится с WB':''}</div></div>`;
  box.innerHTML=`<div class="ra-top"><h3>Советник по склейкам</h3><span>07:00 и 18:00 МСК · ${a.cards} карточек · ${Object.keys(data.groups).length} склеек · ${a.count.toLocaleString('ru-RU')} оценок в склейках · по ${rwEsc(data.period_to)}</span></div>
    ${alerts.map(g=>`<div class="ra-alert">${names(g)} · ${[!g.matched?'WB '+fmt(g.wb,1)+' и среднее '+fmt(g.mean)+' расходятся':'',g.changed?'изменился состав':'',g.wb && g.prev>g.wb?'снижение WB '+fmt(g.prev,1)+' → '+fmt(g.wb,1):'',g.matched&&g.mean<g.floor+.01?'у порога '+fmt(g.floor,2):''].filter(Boolean).join(' · ')}</div>`).join('')}
    ${data.error||data.syncing?'Сценарии появятся после успешной сверки.':!a.plans.length?'Нет подходящих переносов с запасом у донора.':plan(a.plans[0])+(a.plans.length>1?`<details><summary>Другие варианты (${a.plans.length-1})</summary>${a.plans.slice(1).map(plan).join('')}</details>`:'')}
    ${a.covered<a.active?`<div class="ra-alert">Неполные данные, пропущены: ${Object.keys(data.groups).filter(n=>!a.groups.some(g=>g.name===n)).map(rwEsc).join(", ")}</div>`:""}
    <div class="ra-note">Каждый вариант рассчитан отдельно. Не складывай варианты. У донора остаётся минимум 0,01 над порогом. Перед переносом проверь совместимость моделей. Расчёт без весов WB, результат на витрине может отличаться.</div>
    <details><summary>Расчёты и изменения по склейкам</summary>
    <div class="ra-note">${a.analytics?'Оценка товара WB за 365 дней':'Отзывы WB за 365 дней с архивом, без учёта исключений'} · отчёт «Оценка товара» покрывает ${a.covered} из ${a.active} артикулов в склейках. Рейтинг WB получен для ${a.ratings} карточек. ${a.previous?'Прошлая сверка '+rwEsc(a.previous):'Первая сверка'}</div>
    <div style="overflow:auto"><table><thead><tr><th>Склейка</th><th>WB ранее</th><th>WB сейчас</th><th>Среднее</th><th>До порога вниз</th><th>До роста, 5★</th></tr></thead><tbody>
    ${a.groups.map(g=>`<tr><td>${names(g)}</td><td>${fmt(g.prev,1)}</td><td>${fmt(g.wb,1)}</td><td>${fmt(g.mean)}${!g.matched?' · сверить':''}</td><td>${g.matched?fmt(g.mean-g.floor):'—'}</td><td>${g.matched&&g.wb<5?Math.max(0,Math.ceil(g.loss/(4.9-g.floor)-g.total-1e-8)):'—'}</td></tr>`).join('')}
    </tbody></table></div></details>`;
}
