// 本機解析只回傳能識別的欄位，日後可替換成其他解析器。
function parseRequest(text, stops) {
  const s = text.replaceAll('臺','台').replace(/\s+/g,'');
  const changes = {}, notes = [];
  const n = raw => {
    const digit = x => '零一二三四五六七八九'.indexOf(x.replace('兩','二'));
    if (/^\d+$/.test(raw)) return Number(raw);
    if (raw.includes('十')) {
      const [a,b] = raw.split('十');
      return (a ? digit(a) : 1)*10 + (b ? digit(b) : 0);
    }
    return digit(raw);
  };
  const names = [...new Set(stops.map(x=>x.name.replaceAll('臺','台')))].sort((a,b)=>b.length-a.length);
  let first = true;
  for (let i=0; i<s.length; i++) {
    const name = names.find(x=>s.startsWith(x,i));
    if (!name) continue;
    const choices = stops.filter(x=>x.name.replaceAll('臺','台')===name);
    const stop = choices[0];
    const key = first && !/(?:想去|前往|目的地是|要去)$/.test(s.slice(0,i)) ? 'origin' : 'destination';
    changes[key] = [stop.name,stop.id,stop.line_name].join(' · ');
    if (choices.length>1) notes.push(name+'有多個站碼，請確認所選路線。');
    i+=name.length-1; first=false;
  }
  const time = s.match(/(早上|上午|下午|晚上|中午|凌晨)?([兩一二三四五六七八九十\d]+)(?:[點時](半|[一二三四五六七八九十\d]+分)?|[:：](\d\d))/);
  if (time) {
    let h=n(time[2]), m=time[4]?Number(time[4]):time[3]==='半'?30:time[3]?n(time[3].slice(0,-1)):0;
    if (['下午','晚上','中午'].includes(time[1]) && h<12) h+=12;
    if (['凌晨','上午'].includes(time[1]) && h===12) h=0;
    if (h>23 || m>59 || m<0) throw Error('時間不正確，請改用 14:00 格式。');
    changes.clock=[h,m].map(x=>String(x).padStart(2,'0')).join(':');
  }
  const hours=s.match(/([兩一二三四五六七八九十\d]+)個?小時(半)?/);
  const mins=s.match(/([兩一二三四五六七八九十\d]+)分鐘/);
  if (hours || mins || s.includes('半小時')) changes.budget=(hours?n(hours[1])*60+(hours[2]?30:0):s.includes('半小時')?30:0)+(mins?n(mins[1]):0);
  const kinds=[[/廁所|洗手間/,'找廁所'],[/寄物|行李/,'寄放行李'],[/夜市/,'夜市'],[/地下街/,'地下街'],[/便利商店|超商/,'便利商店'],[/加油站/,'加油站'],[/商圈/,'商圈'],[/老街/,'老街'],[/住宿|旅館|飯店/,'住宿'],[/商場|購物|逛街/,'大型商場'],[/景點|歷史文化|公園|博物館/,'景點'],[/美食|餐廳|吃飯|牛肉麵|拉麵/,'圈外餐飲']];
  const matches=kinds.filter(([rule])=>rule.test(s));
  if (matches.length) changes.kind=matches[0][1];
  if (matches.length>1) notes.push('一次搜尋一類，請確認優先需求。');
  const word=s.match(/歷史文化|公園|博物館|牛肉麵|拉麵/);
  if (word) changes.keyword=word[0];
  if (/不(?:用|需|必|要)?(?:回|返)/.test(s)) changes.back='不用返回';
  else if (/返回|回到|回原/.test(s)) changes.back='需要返回';
  return {changes,notes};
}

function setupSearch(ctx) {
  const {el, form, catalog, submit, syncMode, labels, updateArea} = ctx;
  const field = key=>el('itinerary-'+key);
  const preferred=el('preferred'), weight=el('weight');
  for (const choice of [...el('kind').options].slice(1,11)) preferred.add(new Option(choice.text,choice.value));
  function syncRanking() {
    el('soft-filter').hidden=el('kind').value!=='不限';
    el('weight-setting').hidden=!preferred.value;
    el('weight-label').textContent=weight.value+'% · 步行權重 '+(100-weight.value)+'%';
  }
  form.addEventListener('input',syncRanking);
  syncRanking();
  let parsed='', reviewing=false, revision=0;
  const iai=el('iai');
  iai.checked=false;
  if(catalog.iai_enabled) {
    el('iai-option').hidden=false;
    el('parse-hint').textContent='預設使用本機規則。勾選後只將輸入文字交給高科解析，請勿輸入私密資訊。';
  }
  form.addEventListener('input',()=>{ revision++; });
  const invalidate = () => {
    reviewing=false; submit.textContent='開始推薦';
    el('conditions').textContent=['寄放行李'].includes(el('kind').value)?'資料待補齊':'';
  };
  iai.oninput=el('request').oninput=()=>{parsed=''; invalidate();};
  field('clear').addEventListener('click',()=>{
    revision++; el('request').value=''; parsed=''; invalidate();
  });
  form.addEventListener('input',()=>{if(reviewing && !['寄放行李'].includes(el('kind').value)) el('conditions').textContent='已修改條件，請核對後送出。';});
  form.addEventListener('invalid',()=>{el('advanced').open=true;},true);
  function conditions() {
    const station = id=>{
      const value=field(id).value.trim();
      return labels.get(value)||value;
    };
    return {origin:station('origin'),destination:station('destination'),departure_at:field('departure').value,
      holiday:field('holiday').checked?'1':'0',fare_mode:'stored_value',budget_min:field('budget').value,
      exit_min:field('exit').value,kind:el('kind').value,keyword:el('keyword').value.trim(),
      preferred:el('kind').value==='不限'?preferred.value:'',weight:weight.value,
      stay:Number(el('stay').value),cost:el('cost').value,walk:Number(el('walk').value),back:el('back').value};
  }
  return async function check() {
    const text=el('request').value.trim();
    const notes=[];
    if (text && parsed!==text) {
      let changes;
      if (catalog.iai_enabled && iai.checked) {
        const token=revision;
        el('conditions').textContent='高科 iAI 解析中…';
        try {
          const res=await fetch('/api/parse',{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({text}),signal:AbortSignal.timeout(16000)});
          if(!res.ok) throw Error();
          changes=(await res.json()).changes;
          notes.push('高科 iAI 已解析，請核對站名、方向與時間。');
        } catch {
          notes.push('高科 iAI 無法解析，已改用本機規則。');
        }
        if(token!==revision) return null;
      }
      if (!changes) {
        const result=parseRequest(text,catalog.stops);
        notes.push(...result.notes);
        changes=result.changes;
      } else {
        for (const key of ['origin','destination']) {
          if(!changes[key]) continue;
          const value=changes[key].replaceAll('臺','台');
          const matches=catalog.stops.filter(s=>s.id===value || s.name.replaceAll('臺','台')===value);
          if(matches.length===1) {
            const stop=matches[0];
            changes[key]=[stop.name,stop.id,stop.line_name].join(' · ');
          } else notes.push(value+'請手動指定站碼。');
        }
      }
      if (changes.origin && !changes.destination) field('destination').value='';
      for(const [key,value] of Object.entries(changes)) {
        if(key==='clock') field('departure').value=field('departure').value.slice(0,11)+value;
        else (['origin','destination','budget'].includes(key)?field(key):el(key)).value=value;
      }
      parsed=text; syncMode(); updateArea();
    }
    syncRanking();
    const q=conditions();
    if (['寄放行李'].includes(q.kind)) throw Error('資料待補齊');
    if (!reviewing) {
      reviewing=true;
      el('advanced').open=true;
      el('conditions').textContent=[...notes,'請確認以下條件。未辨識的部分沿用表單設定，預設板橋、目前時間、240 分鐘、步行上限 1,200 公尺。'].join(' ');
      submit.textContent='確認並搜尋';
      el('conditions').scrollIntoView({block:'nearest'});
      return null;
    }
    if (q.back==='待確認') { el('advanced').open=true; el('back').focus(); throw Error('請先確認是否需要返回出發站。'); }
    if (q.back==='需要返回') { el('advanced').open=true; throw Error('尚未支援回程班次和往返總時間。請改查單程或調整條件。'); }
    if (!q.origin || !form.reportValidity()) throw Error('請核對出發站與時間。');
    return q;
  };
}

function comparePlaces(a,b) {
  return (b.score??0)-(a.score??0) || a.total-b.total || a.access.meters-b.access.meters || a.name.localeCompare(b.name,'zh-TW');
}

function showPlaces(ctx, q, data) {
  const {results, feedback, node, minutes, heldPlaceIds, el, form} = ctx;
  const route=data.route, fare=route.fare.total_twd;
  const price=fare==null?'待確認':'NT$ '+fare;
  const items=data.items.filter(x=>!heldPlaceIds.has(x.id)).sort(comparePlaces);
  const action=(text,fn)=>{
    const b=node('button',text,'place-action'); b.type='button'; b.onclick=fn; return b;
  };
  const top=node('div',undefined,'route-summary');
  top.append(node('strong',route.origin.name+' → '+route.destination.name+'周邊'),
    node('div',[q.departure_at.replace('T',' '),q.kind,q.keyword,q.budget_min+' 分鐘','步行 ≤ '+q.walk+' m',q.back,q.cost && '車資 ≤ '+q.cost+' 元'].filter(Boolean).join(' · ')),
    node('div',q.preferred ? '偏好 '+q.preferred+' '+q.weight+'% · 少走路 '+(100-q.weight)+'% · 同分優先省時' : '依總時間排序'),
    node('div','限最近出口索引對應本站的地點，步速每秒 1 公尺。紫色數字為前三名，藍點為其餘結果，問號為待確認。'));
  const controls=node('div',undefined,'chips');
  controls.append(action('修改搜尋條件',()=>{el('advanced').open=true;el('advanced').scrollIntoView();}),
    action('重新搜尋',()=>form.requestSubmit()));
  const filter=node('select'); filter.setAttribute('aria-label','結果分類');
  for (const k of ['全部結果',...new Set(items.map(x=>x.kind))]) filter.add(new Option(k,k));
  const pending=node('input'); pending.type='checkbox';
  if (q.kind==='找廁所') {
    pending.checked=true;
    top.append(node('div','加油站及大型商場一律標為有廁所，便利商店僅列原標示有的門市。實際開放以現場為準。'));
  }
  const toiletText=x=>x.toilet?.status ? ' · 廁所：'+x.toilet.status : '';
  const toggle=node('label',undefined,'holiday-option');toggle.append(pending,' 顯示待確認地點');
  const list=node('div'), detail=node('div'), count=node('p',undefined,'route-note');
  results.replaceChildren(top,controls,filter,count,toggle,detail,list); results.hidden=false;
  el('advanced').open=false;
  feedback.textContent=route.timetable_estimated?'班次含估算時間。':'依班表估算，非即時到站。';
  function card(x,rank) {
    const box=node('section',undefined,'itinerary-card');
    box.append(node('h3',(x.pending?'待確認 · ':'#'+rank+' ')+x.name),
      node('div',x.kind+toiletText(x)+' · '+x.access.origin+' · '+x.access.meters+' m'),
      node('div','前往 '+minutes(x.total-q.stay*60)+' · '+x.arrival.replace('T',' ')+' 抵達'),
      node('div','候車 '+minutes(route.wait_s)+' · 搭乘 '+minutes(route.ride_s)+' · 轉乘步行 '+minutes(route.walk_s)),
      node('div','出站 '+q.exit_min+' 分 · 步行 '+minutes(x.walk_s)+' · 停留 '+q.stay+' 分'),
      node('strong','共 '+minutes(x.total)+' · 捷運 '+price),
      node('div',(x.hours_status==='unknown'?'時段待確認 ':'時段可安排 ')+x.hours),
      node('div',x.pending?'資料不全，未計入排名。':x.score==null?'符合時間及步行限制，依預估總時間排序。':
        '綜合 '+x.score.toFixed(2)+' 分 · '+(x.kind===q.preferred?'符合偏好':'其他類別')+' · 步行 '+x.access.meters+' 公尺','route-note'));
    const tools=node('div',undefined,'chips');
    tools.append(action('查看詳情',()=>select(x)),action('規劃路線',()=>select(x,true)));
    box.append(tools);return box;
  }
  const {map,routeUI,overlay}=ctx;
  const markers=new Map();
  let visible, ranked, selected, path;
  const latlng=x=>[x.xy[1],x.xy[0]];
  function icon(cls, label, size=26) {
    return L.divIcon({className:'search-dot '+cls,html:label,iconSize:[size,size]});
  }
  function normalIcon(x) {
    const rank=ranked.indexOf(x)+1;
    if(x.pending) return icon('pending','?',20);
    return rank<=3 ? icon('rank',String(rank),30) : icon('other','•',19);
  }
  function resetPath() {
    routeUI.clearRoute();
    if(path) overlay.removeLayer(path);
    path=null;
  }
  function drawMarkers() {
    resetPath(); overlay.clearLayers(); markers.clear(); selected=null;
    L.marker([route.origin.lat,route.origin.lon],{icon:icon('start','起'),title:route.origin.name})
      .bindPopup(node('strong','起點 · '+route.origin.name)).addTo(overlay);
    for(const x of visible) {
      const label=(x.pending?'待確認 · ':'第 '+(ranked.indexOf(x)+1)+' 名 · ')+x.name;
      const marker=L.marker(latlng(x),{icon:normalIcon(x),title:label,zIndexOffset:ranked.slice(0,3).includes(x)?1000:0})
        .bindPopup(node('strong',label+' · '+x.kind+' · '+minutes(x.total)))
        .on('click',()=>select(x)).addTo(overlay);
      markers.set(x,marker);
    }
    map.stop(); map.fitBounds(overlay.getBounds(),{padding:[35,35],maxZoom:16,animate:false});
  }
  async function planWalk(x,panel) {
    const msg=node('div','正在取得出口步行路徑…','route-note');
    panel.append(msg);
    const schematic=routeUI.drawRoute(route,false);
    const bounds=L.latLngBounds([latlng(x),[route.origin.lat,route.origin.lon],[route.destination.lat,route.destination.lon]]);
    for(const step of route.steps) for(const stop of step.stops||[]) bounds.extend([stop.lat,stop.lon]);
    if(schematic) panel.append(node('p','部分捷運路段以站點連線示意。','route-note'));
    const fit=()=>map.fitBounds(bounds,{padding:[45,45],maxZoom:17,animate:false});
    fit();
    try {
      const response=await fetch('/api/place-walk?'+new URLSearchParams({file:x.file,id:x.id}));
      const walk=await response.json();
      if(!panel.isConnected) return;
      if(!response.ok) throw Error();
      path=L.featureGroup().addTo(overlay);
      L.geoJSON(walk.geometry,{style:{pane:'itinerary',color:'#1463bd',weight:5,dashArray:'7 5'}}).addTo(path);
      L.marker([walk.exit[1],walk.exit[0]],{icon:icon('start','出')}).bindPopup(node('strong',x.access.origin)).addTo(path);
      bounds.extend(path.getBounds());fit();
      const over=walk.meters>q.walk || route.total_s+q.exit_min*60+walk.meters+q.stay*60>q.budget_min*60;
      msg.textContent='藍色虛線 · 路由服務 '+walk.meters+' 公尺，卡片採原索引估算。'+(over?'路由已超過限制，請另選地點。':'');
    } catch { msg.textContent='步行路由暫無法取得，僅顯示捷運資訊及原步行距離。'; }
  }
  function select(x,plan=false) {
    resetPath();
    if(selected) markers.get(selected).setIcon(normalIcon(selected));
    selected=x;
    map.setView(latlng(x),Math.max(16,map.getZoom()),{animate:false});
    markers.get(x).setIcon(icon('selected','選',31)).openPopup();
    const panel=card(x,ranked.indexOf(x)+1);
    panel.append(node('strong',route.origin.name+' → '+route.destination.name));
    for(const step of route.steps) panel.append(node('div',step.type==='walk'
      ? step.from_stop.name+' → '+step.to_stop.name+' 轉乘步行 '+minutes(step.duration_s)
      : step.line_name+' 往'+step.direction_name+' · '+step.from_stop.name+' '+step.departure_at.slice(11)+' 上車 → '+step.to_stop.name+' '+step.arrival_at.slice(11)+' 下車 · 候車 '+minutes(step.wait_s)+(step.branch_walk_s?' · 換月台 '+minutes(step.branch_walk_s):'')));
    panel.append(node('div',x.access.origin+' → '+x.name));
    if (plan) planWalk(x,panel);
    panel.querySelector('button').remove();
    panel.querySelector('h3').textContent='已選 · '+x.name;
    panel.append(node('div','經緯度 '+x.xy.join(', '),'route-note'));
    detail.replaceChildren(panel);
    if(!el('sidebar').getBoundingClientRect().width) el('sidebar-toggle')?.click();
    detail.scrollIntoView({block:'nearest'});
  }
  function draw() {
    const subset=items.filter(x=>filter.selectedIndex===0||filter.value===x.kind);
    ranked=subset.filter(x=>!x.pending);
    const unknown=subset.filter(x=>x.pending);
    visible=ranked.concat(pending.checked?unknown:[]);
    drawMarkers();
    count.textContent='符合 '+ranked.length+' 筆 · 待確認 '+unknown.length+' 筆';
    detail.replaceChildren();list.replaceChildren();
    if (!ranked.length) list.append(node('p','沒有可確認的結果，可調整時間、類別或查看待確認地點。','route-note'));
    for(const [i,x] of ranked.slice(0,3).entries()) list.append(card(x,i+1));
    for (const [title,group] of [['其他符合地點',ranked.slice(3)],['待確認',pending.checked?unknown:[]]]) {
      if(!group.length) continue;
      list.append(node('h3',title));
      for(const x of group) list.append(action(x.name+' · '+x.kind+toiletText(x)+' · '+minutes(x.total),()=>select(x)));
    }
  }
  filter.onchange=pending.onchange=draw;draw();
}

