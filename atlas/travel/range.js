function useAtlasDays(venue,revision){
  const [info,set]=k.useState(null)
  k.useEffect(()=>{
    let active=true
    const refresh=()=>window.AtlasDates.read(venue).then(d=>{if(active)set(d)}).catch(()=>{if(active)set(null)})
    refresh()
    const timer=setInterval(refresh,120000)
    return ()=>{active=false;clearInterval(timer)}
  },[venue,revision])
  return info
}

function AtlasHome(props){
  const data=useAtlasDays(props.venue,props.dates[0])
  const h=k.createElement,{fmt}=window.AtlasDates
  const summary=data&&Object.entries(data.venues).filter(([ex])=>!props.venue||ex===props.venue).map(([ex,v])=>{
    const last=v.days.at(-1),missing=v.due.filter(d=>d>last)
    return ex+' · '+(last?'Latest imported '+fmt(last):'No imports')+
      (missing.length?' · Missing '+fmt(missing[0])+' – '+fmt(missing.at(-1)):'')+
      (!v.configured?' · Source setup required':'')
  })
  if(!data)return h(Al,props)
  const last=data.days.at(-1)
  const selected=props.value||last
  const button=h('button',{className:'at-date',disabled:!last,'aria-haspopup':'dialog',
    'aria-label':'Trade date · '+(selected?fmt(selected):'Choose date'),
    onClick:()=>window.AtlasDates.pick(data,selected,d=>props.onChange(d===last?'':d),true)},
    h('svg',{width:16,height:16,viewBox:'0 0 24 24',fill:'none',stroke:'currentColor',strokeWidth:1.8,'aria-hidden':true},
      h('rect',{x:3,y:5,width:18,height:16,rx:3}),h('path',{d:'M7 2v6m10-6v6M3 11h18'})),
    selected?fmt(selected):'No imported dates')
  return h('div',null,h('div',{className:'at-home-date'},'Trade date',button,h(AtlasBoard,{venue:props.venue,home:true})),
    data&&h('div',{className:'at-summary'},summary.map(t=>h('div',{key:t},t)),
    h('a',{href:'/stock-time-travel#coverage'},'Coverage & setup')))
}

function AtlasFocus({bars,span,frame}){
  const days=bars.map(b=>b.day)
  const c=window.AtlasDates.coverage(span?.key||'All',span?.from||frame.start_time,span?.to||frame.end_time,days)
  return k.createElement('p',{className:'at-coverage','data-partial':c.partial},c.text)
}

function AtlasRange({venue,span,day,mode,frame,apply,revision}){
  const h=k.createElement,{pick,fmt,presets,since,coverage}=window.AtlasDates
  const info=useAtlasDays(venue,revision)
  const [draft,edit]=k.useState(null),[error,warn]=k.useState('')
  const days=info?.days||[],last=days.at(-1)
  const key=mode==='single'?'1D':span?.key||'All'
  const choice=draft?'Custom':key
  function change(next){
    warn('')
    if(next==='Custom'){
      edit({from:span?.from||days[0],to:span?.to||day||last})
      return
    }
    edit(null)
    if(next==='All')apply('period',null)
    else if(next==='1D')apply('single',null,last)
    else apply('period',{from:since(last,next),to:last,key:next})
  }
  function submit(){
    if(draft.from>draft.to)return warn('From must precede To')
    if(!days.some(d=>d>=draft.from&&d<=draft.to))return warn('No imported sessions in this range')
    apply('period',{...draft,key:'Custom'});edit(null);warn('')
  }
  const axis=mode==='single'?(frame?.day?[frame.day]:[]):frame?.axis_days||[]
  const from=span?.from||axis[0],to=span?.to||axis.at(-1)
  const gaps=info&&Object.entries(info.venues).filter(([ex])=>!venue||venue===ex).map(([ex,v])=>{
    const missing=v.due.filter(d=>d>=from&&d<=to&&!v.days.includes(d))
    return missing.length?ex+' '+missing.length+' known gaps':''
  }).filter(Boolean)
  const c=coverage(key,from,to,axis)
  function field(label,value,onPick,only=false){
    return h('button',{className:'at-date','aria-label':label,'aria-haspopup':'dialog',disabled:!info,
      onClick:()=>pick(info,value,onPick,only)},label+' · '+fmt(value))
  }
  return h('div',{className:'at-period'},
    h(AtlasBoard,{venue}),
    h('div',{className:'at-pills',role:'group','aria-label':'Daily view'},
      Object.keys(presets).map(v=>h('button',{key:v,disabled:!last,'aria-pressed':choice===v,onClick:()=>change(v)},v))),
    h('small',{className:'at-coverage'},(window.atlasPrefs.adjusted?'Reviewed splits & bonuses applied where available':'Raw exchange prices')+' · Price return only · ',h('a',{href:'/settings'},'Settings')),
    choice==='1D'&&field('Trade date',day||last,d=>apply('single',null,d),true),
    choice==='Custom'&&h('div',{className:'at-fields'},
      field('From',(draft||span).from,d=>edit({...draft||span,from:d})),
      field('To',(draft||span).to,d=>edit({...draft||span,to:d})),
      h('button',{onClick:submit,disabled:!draft,className:'at-go'},'Apply'),
      h('button',{onClick:()=>change('All')},'Reset')),
    h('small',{className:'at-coverage','data-partial':c.partial||!!gaps?.length,'aria-live':'polite'},
      error||(draft?'Apply to update · ':'')+[c.text,...(gaps||[])].join(' · ')))
}

function AtlasActions({listing,until,adjusted,toggle}){
 const h=k.createElement
 const [filter,set]=k.useState('')
 const [events,update]=k.useState(null)
 k.useEffect(()=>{
   let live=true
   update(null)
   if(until)fetch('/api/time-travel/evidence/'+listing.id+'?since=1900-01-01&until='+until)
    .then(r=>r.ok?r.json():Promise.reject()).then(d=>{if(live)update(d.events)})
    .catch(()=>{if(live)update(false)})
   return ()=>{live=false}
 },[listing.id,until])
 const hits=events&&events.filter(e=>[e.day,e.kind,e.source,e.title,e.summary].join(' ').toLowerCase().includes(filter.toLowerCase()))
 return h('section',{className:'atlas-reader'},
  h('div',{className:'fields'},h('strong',null,'Daily chart'),
   ...[true,false].map(v=>h('button',{key:String(v),'aria-pressed':v===adjusted,onClick:()=>toggle(v)},v?'Split & bonus adjusted':'Raw'))),
  h('small',null,'Only reviewed actions apply. Price returns exclude dividends. Portfolio and quote table stay raw.'),
  h('details',null,h('summary',null,'Dated events · '+(events?events.length:events===false?'Unavailable':'Checking')),
   h('input',{type:'search',placeholder:'Search event or date','aria-label':'Search event or date',value:filter,onChange:e=>set(e.target.value)}),
   hits&&hits.length?hits.slice(0,80).map((e,i)=>h('article',{key:i},h('small',null,'● '+e.day+' · '+e.kind+' · '+e.source+(e.record?' · Record '+e.record:'')),
     h('a',{href:e.url,target:'_blank',rel:'noopener noreferrer'},e.title),e.summary&&h('p',null,e.summary))):' No matching events'))
}

function AtlasBoard({venue,home}){
  const h=k.createElement, [access,set]=k.useState(null), [open,show]=k.useState(false)
  k.useEffect(()=>{
    fetch('/api/private-history/access',{cache:'no-store'}).then(r=>r.json()).then(set).catch(()=>set(null))
  },[])
  if(!access?.owner)return null
  return h(k.Fragment,null,h('button',{type:'button',className:'at-date','aria-haspopup':'dialog',
    onClick:()=>show(true)},'Private archive'),
    open&&h(AtlasResearch,{venue,home,ready:access.ready,close:()=>show(false)}))
}

function AtlasResearch({venue,home,ready,close}){
  const h=k.createElement, box=k.useRef(null), {pick,fmt,since}=window.AtlasDates
  const [params,update]=k.useState({exchange:venue==='BSE'?'BSE':'NSE'})
  const [info,set]=k.useState(null), [error,warn]=k.useState(''), [busy,wait]=k.useState(true)
  const [key,select]=k.useState(home?'1D':'All'), [term,type]=k.useState('')
  const [draft,edit]=k.useState(null)
  k.useEffect(()=>{box.current.showModal()},[])
  k.useEffect(()=>{
    if(!ready)return
    const ctl=new AbortController()
    wait(true);warn('')
    const query=new URLSearchParams(params)
    if(key==='All'){query.set('since','2026-01-01');query.set('until','2026-12-24')}
    fetch('/api/private-history/board?'+query,{signal:ctl.signal,cache:'no-store'})
      .then(async r=>{
        const data=await r.json()
        if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:'Cannot read this range')
        if(!ctl.signal.aborted)set({...data,closed:[]})
      }).catch(e=>{if(!ctl.signal.aborted)warn(e.message)})
      .finally(()=>{if(!ctl.signal.aborted)wait(false)})
    return ()=>ctl.abort()
  },[params,key,ready])
  const btn=(label,fn,attrs={})=>h('button',{type:'button',onClick:fn,...attrs},label)
  function reset(ex,provider=''){
    update({exchange:ex,provider});type('');edit(null);set(null);select(home?'1D':'All')
  }
  function choose(period,start,end){
    select(period);edit(null)
    update({...params,since:start,until:end,offset:0})
  }
  const latest=info?.days.at(-1)
  const within=d=>d>=info.first&&d<=info.last
  const dates=info?.days.filter(within)||[], expected=info?.opened.filter(within)||[]
  const gaps=expected.filter(d=>!dates.includes(d))
  const offset=params.offset||0
  function tile(item){
    const pts=item.points, last=pts.at(-1), values=pts.map(p=>p[1])
    const lo=Math.min(...values), hi=Math.max(...values)
    const source=p=>p[2]==='Atlas original'?'Official':p[2]
    return h('details',{key:item.code+item.tag},
      h('summary',null,h('strong',null,item.code+' · '+item.tag),
        h('span',null,'₹'+last[1].toLocaleString('en-IN',{maximumFractionDigits:2})+' · '+source(last)),
        h('small',null,fmt(pts[0][0])+(pts.length>1?' – '+fmt(last[0]):'')+' · '+pts.length+'/'+expected.length+' sessions · '+item.originals+' official'),
        pts.length>1&&h('svg',{viewBox:'0 0 240 44',role:'img','aria-label':'Observed closes, green dots indicate originals'},
          pts.map(p=>h('circle',{key:p[0],cx:3+234*expected.indexOf(p[0])/Math.max(1,expected.length-1),
            cy:41-38*(p[1]-lo)/(hi-lo||1),r:pts.length>60?1.4:2.8,fill:p[2]==='Atlas original'?'var(--gain,#46e994)':'currentColor'})))),
      h('div',{className:'ar-log'},pts.slice().reverse().map(p=>h('div',{key:p[0]},fmt(p[0])+' · ₹'+p[1].toFixed(2)+' · '+source(p)))))
  }
  return h('dialog',{ref:box,className:'ar-board','aria-label':'Private archive',onClose:close},
    h('div',{className:'at-fields'},h('strong',null,(home?'Home':'Market View')+' / Private research'),
      btn('Back to official',()=>box.current.close(),{style:{marginLeft:'auto'}})),
    h('p',null,'Local owner only · Third-party closes may be adjusted. Historical identity is unverified. Official quotes take priority. No returns or breadth.'),
    !ready?h('p',null,'Archive not applied yet. Run atlas.private_history for each exchange with --apply using your downloaded cache.'):
    h(k.Fragment,null,h('div',{className:'at-fields'},['NSE','BSE'].map(ex=>btn(ex,()=>reset(ex),{key:ex,'aria-pressed':params.exchange===ex})),
      info?.providers.map(p=>btn(p,()=>reset(params.exchange,p),{key:p,'aria-pressed':info.provider===p}))),
    error&&h('p',{role:'alert'},error),
    busy&&h('p',{role:'status'},'Checking original quotes and archive dates…'),
    info&&!error&&h(k.Fragment,null,
      h('p',null,info.provider+' · Latest '+fmt(latest)+' · '+info.days.length+'/'+info.opened.length+' sessions · '+info.total+' screened listings'),
      h('details',{className:'ar-days'},h('summary',null,'Daily coverage · listings per session'),
        h('div',{className:'at-fields'},info.opened.map(d=>btn(fmt(d)+' · '+(info.daily[d]||'Missing'),()=>choose('1D',d,d),{key:d,disabled:!info.daily[d]})))),
      h('div',{className:'at-pills'},['Latest','1D','1M','3M','6M','YTD','All','Custom'].map(v=>
        btn(v,()=>v==='Custom'?edit({from:info.first,to:info.last}):choose(v==='Latest'?'1D':v,v==='YTD'?'2026-01-01':v==='Latest'?latest:since(latest,v,info.days[0]),latest),
          {key:v,'aria-pressed':(draft?'Custom':key)===v}))),
      h('div',{className:'at-fields'},
        key==='1D'&&!draft&&btn('Trade date · '+fmt(info.last),()=>pick(info,info.last,d=>choose('1D',d,d),true)),
        draft&&['from','to'].map(f=>btn((f==='from'?'From':'To')+' · '+fmt(draft[f]),()=>pick(info,draft[f],d=>edit({...draft,[f]:d})),{key:f})),
        draft&&btn('Apply',()=>choose('Custom',draft.from,draft.to),{disabled:draft.from>draft.to}),
        draft&&btn('Cancel',()=>edit(null)),
        h('form',{onSubmit:e=>{e.preventDefault();update({...params,q:term.trim(),offset:0})}},
          h('input',{value:term,maxLength:64,placeholder:'Ticker or code','aria-label':'Ticker or code',onChange:e=>type(e.target.value)}),
          h('button',{type:'submit'},'Search'))),
      !busy&&h(k.Fragment,null,
        h('p',{'aria-live':'polite'},fmt(info.first)+' – '+fmt(info.last)+' · '+dates.length+'/'+expected.length+' sessions · '+info.listings+' listings · '+info.matched+' matches',
          info.first<'2026-01-01'&&' · Partial, starts in January 2026',
          gaps.length>0&&' · Missing '+gaps.slice(0,4).map(fmt).join(', ')+(gaps.length>4?' …':'')),
        h('div',{className:'ar-tiles'},info.items.map(tile)),
        !info.items.length&&h('p',null,'No observations for this selection.'),
        h('div',{className:'at-fields'},btn('Previous',()=>update({...params,offset:offset-12}),{disabled:!offset}),
          btn('Next',()=>update({...params,offset:offset+12}),{disabled:offset+12>=info.matched}),
          h('a',{href:'/private-history'},'Stock Time Travel · archive details'))))))
}
