window.AtlasDates = (() => {
  const css = document.createElement('style')
  css.textContent = `
  .at-pills{display:flex;flex-wrap:wrap;gap:4px;max-width:100%;min-width:0}
  .at-pills button,.at-period .at-pills button{border:1px solid #32474d;border-radius:20px;background:#111e25;color:#c4d6da;font:600 13px system-ui;min-height:36px;padding:7px 12px;cursor:pointer}
  .at-pills button[aria-pressed=true],.at-period .at-pills button[aria-pressed=true]{background:#63e2c4;border-color:#63e2c4;color:#082725}
  .at-pills button:focus-visible,.at-pills button:hover{outline:2px solid #7ee7d1;outline-offset:1px}
  .at-pills button:disabled{opacity:.5;cursor:default}
  .at-coverage,.at-period small.at-coverage{display:block;flex-basis:100%;font:13px/1.6 system-ui;color:#b8d4d6;white-space:normal;overflow-wrap:anywhere}
  .at-coverage[data-partial=true],.at-period small.at-coverage[data-partial=true]{color:#ffce8b}
  @media(max-width:600px){.at-pills{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));width:100%}.at-pills button,.at-period .at-pills button{padding:6px 3px;min-height:40px}}
  .at-period,.at-fields{display:flex;flex-wrap:wrap;gap:6px;align-items:center;max-width:100%;min-width:0}
  .at-period{font:13px system-ui;flex:1 1 350px}
  .at-period small,.at-summary{flex-basis:100%;color:#a6b9bd;font:12px/1.5 system-ui}
  .at-summary a,.at-period a{color:#66dabf}
  .at-period button,.at-period select,button.at-date,dialog.at-calendar :is(button,select){font:13px system-ui;background:#182428;color:#eef6f5;border:1px solid #354548;border-radius:8px;padding:7px 9px;cursor:pointer;min-height:34px;width:auto}
  .at-period button.at-go,dialog.at-calendar button[aria-pressed=true]{background:#61dfbe;color:#082722;font-weight:bold}
  dialog.at-calendar{position:fixed;margin:auto;width:min(335px,96vw);max-height:94dvh;background:#111b1e;color:#eef6f5;border:1px solid #38484b;padding:14px;border-radius:16px;box-shadow:0 16px 70px #0009;font:14px system-ui;color-scheme:dark}
  dialog.at-calendar::backdrop{background:#0006}
  .at-calendar header,.at-calendar footer{display:flex;gap:5px;justify-content:space-between;align-items:center;padding:0;border:0;margin:0}
  .at-grid{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:3px;text-align:center;margin:12px 0}
  .at-grid span,.at-calendar p{color:#b0c2c4;font-size:12px}
  dialog.at-calendar .at-grid button{padding:0;border:0;background:transparent;color:#87989a}
  dialog.at-calendar button[data-state=available]{background:#20443e;color:#85efd1}
  dialog.at-calendar button[data-state=missing]{color:#ffcb81}
  dialog.at-calendar button:disabled{opacity:.38;cursor:default}
  dialog.at-calendar .at-grid button[aria-pressed=true]{background:#61dfbe;color:#082722}
  dialog.at-calendar button:is(:hover,:focus-visible):enabled{outline:2px solid #87ebd8}
  @media(max-width:540px){.at-period{flex-basis:100%}.at-period .at-fields{width:100%}}
  `
  document.head.append(css)
  const fmt = day => day ? new Date(day+'T00:00:00Z').toLocaleDateString('en-GB',{day:'2-digit',month:'short',year:'numeric',timeZone:'UTC'}) : 'Choose date'
  async function read(venue='',id,live=false){
    const res=await fetch('/api/time-travel/dates?'+(live?'':window.atlasQuery||'')+'live='+live+(id?'&listing_id='+id:''))
    if(!res.ok)throw Error('Coverage unavailable')
    const {venues,today}=await res.json()
    const entries=venue?[venues[venue]]:Object.values(venues)
    const union=key=>[...new Set(entries.flatMap(x=>x[key]))].sort()
    return {today,venues,days:union('days'),opened:union('opened'),closed:union('closed'),live}
  }
  function pick(data,value,choose,only=false){
    const box=document.createElement('dialog')
    box.className='at-calendar'
    box.setAttribute('aria-label','Choose date')
    box.innerHTML='<header><button aria-label="Previous month">‹</button><select aria-label="Month"></select><select aria-label="Year"></select><button aria-label="Next month">›</button></header><div class="at-grid"></div><p>Green · imported &nbsp; Gold · unavailable<br>Dim · closed or future &nbsp; Grey · unverified</p><footer><button>Latest available</button><button>Cancel</button></footer>'
    document.body.append(box)
    const [prev,next,latest,cancel]=box.querySelectorAll('button')
    const [month,year]=box.querySelectorAll('select')
    const grid=box.querySelector('.at-grid')
    const day=d=>d.toISOString().slice(0,10)
    const current=data.days.at(-1)
    const start=Math.min(+data.today.slice(0,4)-6,+(data.days[0]||data.today).slice(0,4))
    for(let m=0;m<12;m++)month.add(new Option(new Date(2000,m).toLocaleString('en',{month:'long'}),m))
    for(let y=+data.today.slice(0,4);y>=start;y--)year.add(new Option(y,y))
    function finish(d){box.close();choose(d)}
    latest.disabled=!current
    latest.onclick=()=>finish(current)
    cancel.onclick=()=>box.close()
    box.onclose=()=>box.remove()
    box.onclick=e=>{if(e.target===box)box.close()}
    function render(date,focus=false){
      const y=date.getUTCFullYear(),m=date.getUTCMonth()
      if(y<start||day(new Date(Date.UTC(y,m,1)))>data.today)return
      year.value=y;month.value=m
      prev.disabled=y===start&&!m;next.disabled=day(date).slice(0,7)===data.today.slice(0,7)
      const at=(d,delta=0)=>new Date(Date.UTC(y,m+delta,d))
      prev.onclick=()=>render(at(1,-1));next.onclick=()=>render(at(1,1))
      month.onchange=year.onchange=()=>render(new Date(Math.min(Date.parse(data.today),Date.UTC(+year.value,+month.value,1))))
      grid.innerHTML='Su Mo Tu We Th Fr Sa'.split(' ').map(s=>'<span>'+s+'</span>').join('')
      for(let d=1;d<=at(0,1).getUTCDate();d++){
        const key=day(at(d)),b=document.createElement('button')
        if(d===1)b.style.gridColumnStart=1+at(1).getUTCDay()
        const state=key>data.today?'future':data.days.includes(key)?'available':data.opened.includes(key)?'missing':data.closed.includes(key)?'closed':'unknown'
        b.dataset.state=state;b.textContent=d;b.disabled=['future','closed'].includes(state)
        b.setAttribute('aria-pressed',key===value)
        b.setAttribute('aria-label',fmt(key)+' · '+state)
        if(data.venues&&window.atlasLocal){
          const sources=Object.entries(data.venues).flatMap(([ex,v])=>Object.entries(v.sources?.[key]||{}).map(([name,count])=>ex+' '+name+' '+count))
          if(sources.length)b.title=sources.join(' · ')
        }
        b.onclick=()=>{if(only&&state!=='available'){box.querySelector('p').textContent='No imported prices for '+fmt(key);return}finish(key)}
        b.onkeydown=e=>{
          const step={ArrowLeft:-1,ArrowRight:1,ArrowUp:-7,ArrowDown:7}[e.key]
          if(!step&&!['PageUp','PageDown'].includes(e.key))return
          e.preventDefault()
          let target=step?at(d+step):at(1,e.key==='PageUp'?-1:1)
          while(data.closed.includes(day(target))&&!data.opened.includes(day(target)))target.setUTCDate(target.getUTCDate()+(step<0?-1:1))
          if(day(target)<=data.today)render(target,true)
        }
        grid.append(b)
      }
      if(focus)(grid.querySelectorAll('button')[date.getUTCDate()-1])?.focus()
    }
    render(new Date(value||current||data.today))
    box.showModal()
    box.querySelector('[aria-pressed=true]')?.focus()
  }
  const presets={'1D':0,'1M':1,'3M':3,'6M':6,YTD:0,'1Y':12,'5Y':60,All:null,Custom:null}
  function since(end,key,first){
    if(!end)return first
    if(key==='YTD')return end.slice(0,4)+'-01-01'
    if(key==='All')return first
    const d=new Date(end),day=d.getUTCDate()
    d.setUTCDate(1)
    d.setUTCMonth(d.getUTCMonth()-presets[key])
    d.setUTCDate(Math.min(day,new Date(Date.UTC(d.getUTCFullYear(),d.getUTCMonth()+1,0)).getUTCDate()))
    return d.toISOString().slice(0,10)
  }
  function coverage(key,from,to,days){
    const first=days[0],last=days.at(-1)
    const requested=key==='All'?'All imports':key+' requested '+fmt(from)+(from===to?'':' – '+fmt(to))
    const partial=!first||first>from||last<to
    const actual=first?'Actual '+fmt(first)+(first===last?'':' – '+fmt(last))+' · '+days.length+' observations':'No observations'
    return {partial,text:[requested,actual,partial&&'Partial window',key!=='1D'&&first&&'Returns use observed closes only'].filter(Boolean).join(' · ')}
  }
  return {fmt,read,pick,presets,since,coverage}
})()
