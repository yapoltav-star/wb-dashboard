const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const context={};vm.createContext(context);vm.runInContext(fs.readFileSync(`${__dirname}/../frontend/rating-workspace.js`,'utf8'),context);
let result=context.rwScenario({5:17,1:2},0,{});
assert.equal(result.total,19);assert.equal(result.mean,87/19);assert.equal(result.need,4);
result=context.rwScenario({5:17,1:2},4,{});assert(result.mean>=4.65);
assert(context.rwScenario({5:17,1:2},3,{}).mean<4.65);
result=context.rwScenario({5:17,1:2},0,{1:500});assert.equal(result.mean,5);assert.equal(result.total,17);assert.equal(result.need,null);
assert.equal(context.rwScenario({},0,{}).mean,null);
assert.equal(context.rwScenario({5:17,1:2},0,{1:1}).total,18);
assert.equal(context.rwScenario({5:17,1:2},0,{1:1}).shown,4.8);
console.log('Rating scenarios, removal bounds and next-step thresholds: OK');
const elements={};
context.document={getElementById:id=>elements[id] ||= {value:'0',checked:false}};
context.RW_FIXTURE={products:[
 {nm_id:'1',article:'A',stars:{1:2,2:0,3:0,4:0,5:10},report:{stars:{1:2,2:0,3:0,4:0,5:10},total:12,scenario_usable:true,period_from:'2026-11-01',period_to:'2026-11-20'}},
 {nm_id:'2',article:'B',stars:{1:-1,2:0,3:0,4:0,5:0},report:{stars:{1:-1,2:0,3:0,4:0,5:0},total:-1,scenario_usable:false,period_from:'2026-11-01',period_to:'2026-11-20'}}
]};
elements.rwSearch={value:''};
vm.runInContext("RW=RW_FIXTURE;RW_SELECTED=new Set(['1','2']);drawRatingWorkspace()",context);
assert(elements.rwCards.innerHTML.includes('4,63636')); // (10*5 + 2 - 1)/(12 - 1)
assert(!elements.rwAdd5.disabled);
assert(elements.rwReportInfo.textContent.includes('учтены со знаком минус'));
vm.runInContext("RW_SELECTED=new Set(['2']);drawRatingWorkspace()",context);
assert(elements.rwAdd5.disabled);
assert(elements.rwForecast.textContent.includes('прогноз недоступен'));
console.log('Signed WB corrections are aggregated once, with invalid negative totals guarded: OK');
vm.runInContext(fs.readFileSync(__dirname+'/../frontend/groups.js','utf8'),context);
assert.equal(context.groupRating([null,5,4.9]).value,'4,9–5,0');
assert.equal(context.groupRating([null,0]).value,'—');
const sample={days:7,articles:{1:'042',2:'040'},groups:{A:['1','2','1']},rows:{
  1:{orders:15,amount:1000,stock:25},2:{orders:8,amount:4000,stock:1}}};
const [group]=context.gsBuild(sample,[
  {nmId:1,placement:'search',conversionType:'direct',sum:90,orders:6},
  {nmId:1,placement:'search',conversionType:'associated',sum:0,orders:20},
  {nmId:1,placement:'recommendation',conversionType:'direct',sum:10,orders:2},
  {nmId:2,placement:'search',conversionType:'direct',sum:10,orders:5}]);
assert.equal(group.orders,23);assert.equal(group.amount,5000);
assert.equal(group.spend,110);assert.equal(group.search,100);
assert.equal(group.ordersAd,11);assert.equal(group.leaders.length,1);
assert.equal(group.leaders[0].name,'042');
assert.equal(context.gsBuild(sample,null)[0].spend,undefined);
const kwInput={days:7,articles:{1:'042',2:'040',3:'046',4:'048',5:'055'},groups:{A:['1','2','3','4'],B:['5']},rows:{
  1:{orders:15,stock:25},2:{orders:8,stock:1},3:{orders:10,stock:25},4:{orders:5,stock:12},5:{orders:10,stock:22}}};
const kw=(nm,orders,spend,views,position,query='смарт часы')=>({nm,query,orders,spend,views,position});
const [g1,g2]=context.gsKeywordGroups(kwInput,[
 kw(1,2,300,10,4),kw(1,4,300,30,8,'СМАРТ  часы'),kw(2,7,70,100,2),
 kw(3,4,40,50,5),kw(4,5,700,25,4),kw(5,9,90,120,1),kw(1,0,45,2,null,'другой')
]);
const top=g1.words[0];
assert.equal(top.orders,22);assert.equal(top.spend,1410);
assert.deepEqual(Array.from(top.picks,t=>t.m.name),['042','048']);
assert.equal(top.picks[0].cpo,100);assert.equal(top.picks[0].weighted/top.picks[0].weight,7);
assert.equal(g2.words[0].picks[0].m.name,'055');
assert.equal(g1.words[1].picks.length,0);
console.log('Keywords: grouping, attribution, stock, sample, positions and spend OK');
const cardsForPreview=[2,4,0,9,8,7,5].map(x=>({article:'Часы '+x,orders7:x,thumb:'https://basket-32.wbbasket.ru/tm/'+x+'.webp'}));
cardsForPreview.push({...cardsForPreview[0],article:'086_бланк',orders7:99},{article:'Без фото',orders7:120});
assert.deepEqual(Array.from(context.rwLeaders(cardsForPreview),p=>p.orders7),[9,8,7,5,4]);
assert.equal(context.rwPhotos([]),'');
assert.equal((context.rwPhotos(cardsForPreview).match(/<img /g)||[]).length,5);
