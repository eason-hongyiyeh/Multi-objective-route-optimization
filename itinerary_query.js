window.setupItineraryQuery = async function (map, routeUI, heldPlaceIds = new Set()) {
  const el = id => document.getElementById(id);
  const node = (tag, text, cls) => {
    const item = document.createElement(tag);
    if (text !== undefined) item.textContent = text;
    if (cls) item.className = cls;
    return item;
  };
  const form = el('itinerary-form'), feedback = el('itinerary-feedback'), results = el('itinerary-results');
  const submit = el('itinerary-submit');
  const minutes = seconds => {
    const whole = Math.round(seconds);
    return `${Math.floor(whole / 60)} 分${whole % 60 ? ` ${whole % 60} 秒` : ''}`;
  };
  const clock = value => value.replace('T', ' ');
  const hoursText = status => status === 'open_per_data' ? '依來源時段可安排，仍請出發前核對' : '營業／開放時段待確認';
  const pane = map.createPane('itinerary'); pane.style.zIndex = 520;
  const overlay = L.featureGroup().addTo(map);
  let controller = null, number = 0;
  function clear() {
    number++; controller?.abort(); controller = null;
    overlay.clearLayers(); results.replaceChildren(); results.hidden = true;
    routeUI.clearRoute();
    feedback.textContent = ''; feedback.className = ''; submit.disabled = false;
  }
  function render(result) {
    routeUI.clearRoute();
    const schematic = routeUI.drawRoute(result.transit, false);
    results.replaceChildren(); results.hidden = false;
    const fare = result.transit.fare;
    const fareLabel = fare.ticket_type === 'stored_value' ? '捷運票價（一般電子票證）' : '捷運全票';
    const summary = node('div', undefined, 'route-summary');
    summary.append(node('strong', `全程預估 ${minutes(result.total_s)}`),
      node('div', `遊玩區域：${result.destination.name}周邊`),
      node('div', `交通 ${minutes(result.transit.total_s + result.exit_buffer_s + result.walk_s)} · 景點 ${minutes(result.visit_s)} · 用餐 ${minutes(result.meal_s)}`),
      node('div', `預估結束：${clock(result.end_at)}`),
      node('div', fare.total_twd === null ? `${fareLabel}：資料／轉乘條件待確認` : `${fareLabel}：NT$ ${fare.total_twd}（不含餐費、門票）`));
    if (fare.ticket_type === 'stored_value') {
      summary.append(node('div', `全票合計：${fare.base_total_twd === null ? '待補' : `NT$ ${fare.base_total_twd}`} · 轉乘優惠：${fare.discount_twd === null ? '待確認' : `減 NT$ ${fare.discount_twd}`}`));
    }
    if (result.transit.timetable_estimated) summary.append(node('div', '交通時間包含文湖線班距估算，非官方逐班時刻。'));
    results.append(summary, node('p', result.reason, 'route-note'));
    const fareDetails = node('details');
    fareDetails.append(node('summary', fare.ticket_type === 'stored_value' ? '票價與轉乘優惠明細' : '全票計算明細'));
    for (const part of fare.parts) {
      fareDetails.append(node('div', `${part.system_name}：${part.from_name} ${part.from_id} → ${part.to_name} ${part.to_id}：${part.fare_twd === null ? part.reason : `NT$ ${part.fare_twd}`}`, 'route-note'));
    }
    for (const transfer of fare.transfers || []) {
      if (transfer.rule === 'in_station') continue;
      fareDetails.append(node('div', `${transfer.from_id} → ${transfer.to_id}：${transfer.reason}`, 'route-note'));
    }
    for (const discount of fare.discounts || []) {
      fareDetails.append(node('div', `${discount.from_id} → ${discount.to_id}：${discount.reason}${discount.status === 'applied' ? `（減 NT$ ${discount.amount_twd}）` : ''}`, 'route-note'));
    }
    fareDetails.append(node('p', fare.note, 'route-note'));
    results.append(fareDetails);
    for (const assumption of fare.assumptions || []) results.append(node('p', assumption, 'route-note'));
    const transit = node('details'); transit.open = true;
    transit.append(node('summary', `${result.transit.origin.name} → ${result.transit.destination.name}：搭乘方式`));
    const steps = node('ol', undefined, 'route-itinerary');
    for (const step of result.transit.steps) {
      const item = node('li');
      if (step.type === 'walk') {
        item.append(node('div', `${step.from_stop.name} ${step.from_id} → ${step.to_stop.name} ${step.to_id}`),
          node('div', `轉乘步行 ${minutes(step.duration_s)}`));
      } else {
        item.append(node('div', `${step.line_name}${step.timetable_estimated ? '（班距估算）' : ''} · 往 ${step.direction_name}`),
          node('div', `${step.from_stop.name} 上車 → ${step.to_stop.name} 下車`),
          node('div', `${clock(step.departure_at)} 發車 · ${clock(step.arrival_at)} 抵達`),
          node('div', `候車 ${minutes(step.wait_s)} · 搭車 ${minutes(step.ride_s)}`));
        if (step.branch_walk_s) item.append(node('div', `換月台步行 ${minutes(step.branch_walk_s)}`));
      }
      steps.append(item);
    }
    if (!result.transit.steps.length) steps.append(node('li', `已在${result.transit.destination.name}，不需搭乘捷運。`));
    transit.append(steps, node('p', `由 ${result.exit.name} 開始地面步行；出站預留 ${minutes(result.exit_buffer_s)}（估計）。`, 'route-note'));
    if (result.exit.station_match_method === 'nearest_station') {
      transit.append(node('p', `出口所屬站依座標配對（距站點 ${result.exit.station_distance_m} 公尺），尚非官方歸屬確認。`, 'route-note'));
    }
    results.append(transit);
    const places = [result.exit, result.attraction, result.restaurant];
    const labels = [result.exit.name, `① ${result.attraction.name}`, `② ${result.restaurant.name}`];
    for (let i = 0; i < places.length; i++) {
      const place = places[i];
      if (i > 0 && heldPlaceIds.has(place.id)) continue;
      const popup = node('div');
      popup.append(node('strong', labels[i]));
      if (place.hours_status) popup.append(node('p', hoursText(place.hours_status)));
      L.circleMarker([place.lat, place.lon], { pane: 'itinerary', radius: 8,
        color: '#fff', weight: 2, fillColor: ['#0075BE', '#0F766E', '#EA580C'][i], fillOpacity: 1 })
        .bindTooltip(node('span', labels[i]), { permanent: true, direction: 'top' }).bindPopup(popup).addTo(overlay);
    }
    for (const [index, walk] of result.walks.entries()) {
      const description = `${walk.from_name} → ${walk.to_name}：${walk.distance_m.toLocaleString()} 公尺 · ${minutes(walk.duration_s)}${walk.floor_s ? '（含樓層移動 ' + minutes(walk.floor_s) + '）' : ''}`;
      L.geoJSON(walk.geometry, { style: { pane: 'itinerary', color: '#0891B2', weight: 5, dashArray: '7 5' } })
        .bindTooltip(node('span', description)).addTo(overlay);
      const place = index === 0 ? result.attraction : result.restaurant;
      const card = node('section', undefined, 'itinerary-card');
      card.append(node('h3', `${index + 1}. ${place.name}`), node('div', description),
        node('div', `${clock(place.arrival_at)} ～ ${clock(place.departure_at)}`),
        node('div', hoursText(place.hours_status)), node('div', `來源時段：${place.hours || '未提供'}`));
      if (/^https:\/\/www\.openstreetmap\.org\/(node|way|relation)\/\d+$/.test(place.source_url || '')) {
        const link = node('a', '查看地點來源'); link.href = place.source_url; link.target = '_blank'; link.rel = 'noopener noreferrer'; card.append(link);
      }
      if (!heldPlaceIds.has(place.id)) {
        const focus = node('button', '在地圖查看', 'route-focus'); focus.type = 'button';
        focus.addEventListener('click', () => map.setView([place.lat, place.lon], 17));
        card.append(node('br'), focus);
      }
      results.append(card);
    }
    const bounds = L.latLngBounds(overlay.getBounds());
    const allBounds = L.latLngBounds(bounds.getSouthWest(), bounds.getNorthEast());
    allBounds.extend([result.transit.origin.lat, result.transit.origin.lon]);
    for (const step of result.transit.steps) for (const stop of step.stops || [step.from_stop, step.to_stop]) allBounds.extend([stop.lat, stop.lon]);
    const actions = node('div', undefined, 'route-actions');
    for (const [title, area] of [['查看遊玩範圍', bounds], ['查看全程', allBounds]]) {
      const button = node('button', title); button.type = 'button';
      button.addEventListener('click', () => map.fitBounds(area, { padding: [45, 45], maxZoom: 16 })); actions.append(button);
    }
    results.append(actions);
    const notes = node('details'); notes.append(node('summary', '計算條件與待確認資料'));
    const warnings = node('ul', undefined, 'route-warnings');
    for (const warning of result.warnings) warnings.append(node('li', warning));
    for (const walk of result.walks) {
      warnings.append(node('li', `${walk.from_name} → ${walk.to_name}：接路偏移 ${walk.snap_offsets_m?.join('／') || '未提供'} 公尺。`));
      if (walk.note) warnings.append(node('li', walk.note));
    }
    if (schematic) warnings.append(node('li', '部分捷運路段缺少線形，捷運虛線為示意；藍色步行線使用道路路徑。'));
    notes.append(warnings); results.append(notes);
    map.stop(); map.fitBounds(bounds, { padding: [50, 50], maxZoom: 16, animate: false });
  }
  try {
    const [catalog, options] = await Promise.all(['/api/stations', '/api/itinerary-options'].map(async url => {
      const response = await fetch(url); const data = await response.json();
      if (!response.ok || data.error) throw new Error(data.error || '資料載入失敗');
      return data;
    }));
    const labels = new Map(catalog.stops.map(s => [`${s.name} · ${s.id} · ${s.line_name}`, s.id]));
    const stationList = el('itinerary-stations'); stationList.replaceChildren();
    for (const label of labels.keys()) {
      const option = node('option'); option.value = label; stationList.append(option);
    }
    const origin = catalog.stops.find(s => s.id === 'BL07') || catalog.stops[0];
    el('itinerary-origin').value = `${origin.name} · ${origin.id} · ${origin.line_name}`;
    const destinations = new Map(options.destinations.map(s => [s.id, s]));
    const kind = el('kind');
    let check;
    if (kind.options) {
      const groups = [...kind.options].slice(1,11).map(o => [o.text, o.value]);
      const quick = [['附近景點','景點'],['美食推薦','圈外餐飲'],['住宿推薦','住宿'],['逛街購物','大型商場'],['夜市美食','夜市'],['找廁所','找廁所'],['寄放行李','寄放行李']];
      for (const [id, items] of [['quick',quick],['categories',groups]]) {
        for (const [label,value] of items) {
          const button = node('button', label);
          button.type = 'button'; button.dataset.kind = value;
          button.onclick = () => { kind.value = value; kind.dispatchEvent(new Event('input',{bubbles:true})); };
          el(id).append(button);
        }
      }
      function syncMode() {
        const combo = kind.value === '景點＋餐廳';
        for (const id of ['combo','combo-time','single']) {
          const section = el(id);
          section.hidden = (id !== 'single') !== combo;
          section.querySelectorAll('input,select').forEach(field => field.disabled = section.hidden);
        }
        form.querySelectorAll('[data-kind]').forEach(b => b.setAttribute('aria-pressed', b.dataset.kind === kind.value));
        el('conditions').textContent = ['寄放行李'].includes(kind.value) ? '資料待補齊' : '';
      }
      kind.addEventListener('input', syncMode); syncMode();
      check=setupSearch({el, form, catalog, submit, syncMode, labels, updateArea});
    }
    const normalize = value => value.trim().replaceAll('臺', '台').toUpperCase();
    function updateArea() {
      const hint = el('itinerary-area');
      const value = el('itinerary-destination').value.trim();
      let stop = destinations.get(labels.get(value) || normalize(value));
      if (!value || kind.value !== '景點＋餐廳') { hint.textContent = '限指定站或出發站周邊，尚未支援全路網搜尋。'; return; }
      if (!stop) {
        const matches = options.destinations.filter(s => normalize(s.name) === normalize(value));
        if (matches.length && new Set(matches.map(s => s.station_codes.join('/'))).size === 1) stop = matches[0];
      }

      if (!stop) {
        hint.textContent = '請輸入站名或站碼，也可以從清單選擇。機捷與一般捷運同名時，請指定站碼。';
        return;
      }
      const counts = `出口 ${stop.exit_count} 個、景點 ${stop.attraction_count} 個、餐廳 ${stop.restaurant_count} 間`;
      const missing = [!stop.exit_count && '可用出口', !stop.attraction_count && '景點', !stop.restaurant_count && '餐廳'].filter(Boolean);
      hint.textContent = `${stop.name}周邊候選：${counts}。${missing.length
        ? `目前缺少${missing.join('、')}資料，尚無法安排完整行程。`
        : '實際步行距離與營業時間會在查詢時檢查。'}`;
    }
    updateArea();
    const timeParts = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Taipei', year: 'numeric',
      month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(new Date());
    const current = Object.fromEntries(timeParts.map(part => [part.type, part.value]));
    el('itinerary-departure').value = `${current.year}-${current.month}-${current.day}T${current.hour}:${current.minute}`;
    feedback.textContent = `可開始推薦。每段道路步行上限 ${options.max_walk_m.toLocaleString()} 公尺，時段缺漏會標示待確認。`;
    submit.disabled = false; form.dataset.ready = 'true';
    el('itinerary-clear').addEventListener('click', () => clear());
    form.addEventListener('input', () => { clear(); updateArea(); });
    form.addEventListener('change', updateArea);
    form.addEventListener('submit', async event => {
      event.preventDefault(); clear();
      let q;
      if (check) {
        const attempt=number;
        submit.disabled=true;
        try { q=await check(); }
        catch(error) { if (attempt===number) { feedback.textContent=error.message; feedback.className='error'; } }
        finally { if (attempt===number) submit.disabled=false; }
        if (attempt!==number) return;
        if (!q) return;
      }
      const current = ++number, request = new AbortController(); controller = request;
      const timer = setTimeout(() => request.abort(), 65000);
      submit.disabled = true; feedback.textContent = '正在比對景點、餐廳、捷運班表與道路步行路徑，首次查詢可能需要約 40 秒…';
      try {
        if (q && q.kind !== '景點＋餐廳') {
          feedback.textContent='正在核對捷運、步行距離和營業時間…';
          const response=await fetch('/api/places?'+new URLSearchParams(q),{signal:request.signal});
          const data=await response.json();
          if(current!==number) return;
          if(!response.ok || data.error) throw Error(data.error || '搜尋失敗');
          showPlaces({results, feedback, node, minutes, heldPlaceIds, el, form, map, routeUI, overlay},q,data);
          return;
        }
        const params = new URLSearchParams({ origin: labels.get(el('itinerary-origin').value.trim()) || el('itinerary-origin').value.trim(),
          destination: q ? q.destination || q.origin : el('itinerary-destination').value.trim(),
          departure_at: el('itinerary-departure').value, holiday: el('itinerary-holiday').checked ? '1' : '0',
          stairs: el('itinerary-stairs')?.checked ? '1' : '0',
          fare_mode: 'stored_value',
          preference: el('itinerary-preference').value, food: el('itinerary-food').value,
          budget_min: el('itinerary-budget').value, visit_min: el('itinerary-visit').value,
          meal_min: el('itinerary-meal').value, exit_min: el('itinerary-exit').value });
        const response = await fetch(`/api/itinerary?${params}`, { signal: request.signal }); const data = await response.json();
        if (current !== number) return;
        if (!response.ok || data.error) throw new Error(data.error || '推薦失敗');
        render(data); feedback.textContent = `已推薦${data.destination.name}周邊 1 個景點＋1 間餐廳，藍色虛線為道路步行路徑。`;
      } catch (error) {
        if (current !== number) return;
        feedback.textContent = error.name === 'AbortError' ? '查詢逾時，請稍後重試。' : error.message; feedback.className = 'error';
      } finally {
        clearTimeout(timer); if (current === number) { controller = null; submit.disabled = false; }
      }
    });
  } catch (error) {
    feedback.textContent = `推薦介面載入失敗：${error.message}`; feedback.className = 'error'; submit.disabled = true;
  }
};
