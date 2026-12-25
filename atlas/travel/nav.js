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
    const settings=document.createElement('button')
    settings.type='button'
    settings.innerHTML='<span aria-hidden="true">⚙</span><span>Settings</span>'
    settings.onclick=()=>location.assign('/settings')
    nav.append(settings)
    const target=new URLSearchParams(location.search).get('open')
    const label={alerts:'Price Alerts',help:'Help'}[target]
    if(target==='inbox'||label){
      const item=target==='inbox'?document.querySelector('.notification-bell'):[...nav.querySelectorAll('button')].find(b=>b.textContent.trim()===label)
      if(item){history.replaceState(null,'','/');item.click()}
    }
  }
  mount()
  new MutationObserver(mount).observe(document.body,{childList:true,subtree:true})
})()

;(()=>{
 const day=new Date(Date.now()+19800000).toISOString().slice(0,10)
 function add(){
  const heading=document.querySelector('main .route-news')
  if(!heading){document.getElementById('atlasArchive')?.remove();return}
  if(document.getElementById('atlasArchive'))return
  const panel=document.createElement('section')
  panel.id='atlasArchive';panel.className='atlas-reader'
  panel.innerHTML=`<div class="fields"><strong>Sources and archive</strong>
    <button id="runFeeds">Check sources</button><a href="/settings">Source settings</a></div>
    <div id="feedStatus" role="status"></div>
    <details><summary>Search news, filings and corporate actions</summary>
     <form class="fields">
      <input name="q" aria-label="Headline" placeholder="Headline">
      <input name="company" aria-label="Company" placeholder="Company, ticker or ISIN">
      <input name="source" aria-label="Source" placeholder="Source">
      <label>From <button type="button" data-date="since"></button></label>
      <label>To <button type="button" data-date="until"></button></label>
      <label><input type="checkbox" name="watch"> Watchlist</label>
      <button>Search archive</button>
     </form><small id="newsCounts"></small><div id="newsRows"></div>
     <button id="prevNews">Previous</button> <button id="nextNews">Next</button>
    </details>`
  heading.after(panel)
  let available=[]
  const find=q=>panel.querySelector(q),form=find('form'),dates={since:day.slice(0,4)+'-01-01',until:day}
  let offset=0,seq=0
  const node=(tag,text)=>Object.assign(document.createElement(tag),{textContent:text})
  for(const b of panel.querySelectorAll('[data-date]')){
   const id=b.dataset.date
   b.textContent=AtlasDates.fmt(dates[id])
   b.onclick=()=>{
    AtlasDates.pick({today:day,days:available,closed:[],opened:[]},dates[id],d=>{dates[id]=d;b.textContent=AtlasDates.fmt(d)})
    document.querySelector('dialog.at-calendar p').textContent='Green · dates in current results. Weekends are selectable.'
   }
  }
  async function render(){
   const ticket=++seq,params=new URLSearchParams(new FormData(form))
   for(const [key,v] of Object.entries({...dates,offset}))params.set(key,v)
   try{
    const r=await fetch('/api/readers?'+params)
    if(!r.ok)throw Error()
    const data=await r.json()
    if(ticket!==seq)return
    find('#feedStatus').replaceChildren(...Object.entries(data.status).map(([name,s])=>node('small',
     name+' · '+(s.enabled?'Last success '+atlasTime(s.last)+' · Latest '+(name==='GDELT'?'indexed ':'published ')+atlasTime(s.latest)+(s.error?' · '+s.error:'')+' · Next eligible '+atlasTime(s.next):'Disabled'))))
    available=data.dates
    find('#newsCounts').textContent=data.count+' results · '+data.dates.length+' dates'+(data.dates.length?' · '+data.dates[0]+' to '+data.dates.at(-1):'')+' · Partial archive. Indexed times can differ from publication.'
    find('#newsRows').replaceChildren(...data.items.map(row=>{
     const el=node('article',''),a=node('a',row.title)
     a.href=row.url;a.target='_blank';a.rel='noopener noreferrer'
     el.append(node('small',row.source+' · '+row.kind+' · '+atlasTime(row.stamp)+(row.published?' · Notice '+atlasTime(row.published):'')),a)
     return el
    }))
    find('#prevNews').disabled=!offset;find('#nextNews').disabled=offset+40>=data.count
   }catch{find('#feedStatus').textContent='Archive unavailable. Check dates and sign-in.';find('#newsRows').replaceChildren();find('#newsCounts').textContent=''}
  }
  form.onsubmit=e=>{e.preventDefault();offset=0;render()}
  find('#prevNews').onclick=()=>{offset=Math.max(0,offset-40);render()}
  find('#nextNews').onclick=()=>{offset+=40;render()}
  find('#runFeeds').onclick=async e=>{
   const b=e.target;b.disabled=true;b.textContent='Checking…'
   try{
    const r=await fetch('/api/readers',{method:'POST',headers:{'x-atlas-auth':'1'}})
    if(!r.ok)throw Error()
    await render();find('details').open=true
   }catch{find('#feedStatus').textContent='Source check unavailable.'}
   finally{b.disabled=false;b.textContent='Check sources'}
  }
  render()
 }
 new MutationObserver(add).observe(document.body,{childList:true,subtree:true})
 add()
})()
