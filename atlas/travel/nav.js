(() => {
  function mount() {
    const nav = document.querySelector('aside nav,nav[aria-label="Main navigation"]')
    if (!nav || nav.querySelector('[data-travel]')) return
    const button = document.createElement('button')
    button.type = 'button'
    button.dataset.travel = 'yes'
    button.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l4 2"/></svg><span>Stock Time Travel</span>'
    button.onclick = () => location.assign('/stock-time-travel')
    const next = [...nav.querySelectorAll('button')].find(b => b.textContent.trim() === 'Stock Detail')
    if (next) next.after(button)
    else nav.append(button)
  }
  mount()
  new MutationObserver(mount).observe(document.body,{childList:true,subtree:true})
})()
;(() => {
  let chosen = new WeakSet()
  function controls(){
    const current = document.querySelector('nav [aria-current="page"]')
    const main = document.querySelector('main')
    if (!current || !main || current.textContent.trim() !== 'Market View') {
      document.querySelector('#atlas-range')?.remove()
      return
    }
    if (!main.querySelector('#atlas-range')) {
      const box = document.createElement('div')
      box.id = 'atlas-range'
      box.style.cssText = 'display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:14px;margin-bottom:14px;background:#142729;border-radius:12px;color:#eef9f7;font-size:13px'
      box.innerHTML = '<b>Imported EOD range</b><label>From <input required name="from" type="date"></label><label>To <input required name="to" type="date"></label><select aria-label="Range exchange"><option>NSE</option><option>BSE</option></select><button type="button">Explore range →</button><a style="color:#72dfc6" href="/stock-time-travel?session=1">Intraday · 9:30–3:30</a>'
      box.querySelectorAll('input,button,select').forEach(el=>el.style.cssText='padding:7px;background:#203e40;color:white;border:1px solid #477472;border-radius:6px;color-scheme:dark')
      const [from,to] = box.querySelectorAll('input'),venue=box.querySelector('select')
      const apply=box.querySelector('button')
      apply.disabled=true
      fetch('/api/time-travel/coverage').then(r=>r.json()).then(rows=>{
        function fill(){const c=rows.find(r=>r.exchange===venue.value); from.value=c.first||'';to.value=c.latest||''}
        venue.onchange=fill
        if(!from.value&&!to.value)fill()
      }).catch(()=>{}).finally(()=>{apply.disabled=false})
      box.querySelector('button').onclick=()=>{
        if(from.reportValidity() && to.reportValidity())location.assign('/stock-time-travel?'+new URLSearchParams({from:from.value,to:to.value,exchange:venue.value}))
      }
      main.prepend(box)
    }
    const toggle=main.querySelector('[aria-label="Intraday chart window"]')
    if(toggle&&!chosen.has(toggle)){
      chosen.add(toggle)
      toggle.querySelectorAll('button')[1]?.click()
    }
  }
  new MutationObserver(controls).observe(document.body,{childList:true,subtree:true})
  controls()
})()
