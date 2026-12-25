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

function AtlasFilter(){
  const h=k.createElement
  return !window.atlasPrefs.combined?null:h('label',{className:'at-fields'},
    h('input',{type:'checkbox',checked:!window.atlasLocal,onChange:window.atlasSwitch}),'Official only')
}

function atlasSummary(info,venue,day){
  if(!info||!window.atlasLocal)return ''
  return Object.entries(info.venues).filter(([ex])=>!venue||ex===venue).map(([ex,v])=>{
    const counts=Object.entries(v.sources?.[day]||{}).map(([s,n])=>s+' '+n.toLocaleString('en-IN'))
    const missing=v.due.filter(d=>!v.days.includes(d))
    return ex+' · '+(counts.join(' + ')||'No quotes')+' · Latest '+window.AtlasDates.fmt(v.days.at(-1))+' · '+v.days.length+' sessions'+
      (missing.length?' · '+missing.length+' gaps incl. '+window.AtlasDates.fmt(missing.at(-1)):'')
  }).join('   |   ')
}

function AtlasHome(props){
  const data=useAtlasDays(props.venue,props.dates[0])
  const h=k.createElement,{fmt,pick,since}=window.AtlasDates
  const [period,change]=k.useState(props.value?'1D':'Latest'),[custom,edit]=k.useState(null)
  if(!data)return h(Al,props)
  const last=data.days.at(-1),selected=props.value||last
  const start=period==='Custom'?custom.from:period==='Latest'?last:since(last,period,data.days[0])
  const end=period==='Custom'?custom.to:last
  const dates=data.days.filter(d=>d>=start&&d<=end)
  const set=d=>props.onChange(d===last?'':d)
  const field=(name,value,fn,only=false)=>h('button',{className:'at-date',disabled:!last,'aria-haspopup':'dialog',
    'aria-label':name+' · '+fmt(value),onClick:()=>pick(data,value,fn,only)},name+' · '+fmt(value))
  const local=window.atlasLocal
  const summary=local?atlasSummary(data,props.venue,selected):Object.entries(data.venues)
    .filter(([ex])=>!props.venue||ex===props.venue).map(([ex,v])=>{
      const last=v.days.at(-1),missing=v.due.filter(d=>d>last)
      return ex+' · '+(last?'Latest imported '+fmt(last):'No imports')+
        (missing.length?' · Missing '+fmt(missing[0])+' – '+fmt(missing.at(-1)):'')+
        (!v.configured?' · Source setup required':'')
    }).join(' | ')
  const select=d=>{change('1D');set(d)}
  return h('div',{style:{minWidth:0}},h('div',{className:'at-home-date'},
    field('Trade date',selected,select,true),h(AtlasFilter)),
    last&&h('div',{className:'at-pills','aria-label':'Home sessions'},['Latest','1D','1M','3M','6M','YTD','1Y','All','Custom'].map(v=>
      h('button',{key:v,'aria-pressed':period===v,onClick:()=>{
        if(v==='1D')return pick(data,selected,select,true)
        if(v==='Custom')edit({from:data.days[0],to:last})
        change(v);set(last)
      }},v))),
    period==='Custom'&&h('div',{className:'at-fields'},...['from','to'].map(f=>field(f,custom[f],d=>{
      const next={...custom,[f]:d};edit(next)
      const newest=data.days.filter(s=>s>=next.from&&s<=next.to).at(-1)
      if(newest)set(newest)
    }))),
    !['Latest','1D'].includes(period)&&h('div',{className:'at-summary'},dates.length?
      h(k.Fragment,null,fmt(dates[0])+' – '+fmt(dates.at(-1))+' · '+dates.length+' sessions · Slide to inspect a day',
        h('input',{type:'range',style:{width:'100%'},'aria-label':'Session in selected range',min:0,max:dates.length-1,
          value:Math.max(0,dates.indexOf(selected)),onChange:e=>set(dates[+e.target.value])})):
      'No sessions in range. Showing previous selection.'),
    h('div',{className:'at-summary'},summary,
      local&&h('div',null,'Partial · Official first. Screened ticker matches may be adjusted. Historical identity unverified.'),
      h('a',{href:'/stock-time-travel#coverage'},'Coverage & setup')))
}
function AtlasFocus({bars,span,frame}){
  const days=bars.map(b=>b.day)
  const c=window.AtlasDates.coverage(span?.key||'All',span?.from||frame.start_time,span?.to||frame.end_time,days)
  return k.createElement('p',{className:'at-coverage','data-partial':c.partial},c.text+' · '+[...new Set(bars.map(b=>b.origin))].join(' + '))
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
    h(AtlasFilter),
    window.atlasLocal&&h('small',{className:'at-summary'},'Partial · '+fmt(to)+' · '+atlasSummary(info,venue,to)+' · Ticker matches may be adjusted.'),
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
      error||(!frame?'Loading observations…':(draft?'Apply to update · ':'')+[c.text,...(gaps||[])].join(' · '))))
}

function AtlasActions({listing,until,adjusted,toggle,bars}){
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
  h('div',{className:'fields'},h('strong',null,'Daily chart'),h(AtlasFilter),window.atlasLocal&&h('small',null,'Partial · '+[...new Set(bars.map(b=>b.origin))].join(' + ')+' · Screened prices may be adjusted.'),
   ...[true,false].map(v=>h('button',{key:String(v),'aria-pressed':v===adjusted,onClick:()=>toggle(v)},v?'Split & bonus adjusted':'Raw'))),
  h('small',null,'Only reviewed actions apply. Price returns exclude dividends. Portfolio and quote table stay raw.'),
  h('details',null,h('summary',null,'Dated events · '+(events?events.length:events===false?'Unavailable':'Checking')),
   h('input',{type:'search',placeholder:'Search event or date','aria-label':'Search event or date',value:filter,onChange:e=>set(e.target.value)}),
   hits&&hits.length?hits.slice(0,80).map((e,i)=>h('article',{key:i},h('small',null,'● '+e.day+' · '+e.kind+' · '+e.source+(e.record?' · Record '+e.record:'')),
     h('a',{href:e.url,target:'_blank',rel:'noopener noreferrer'},e.title),e.summary&&h('p',null,e.summary))):' No matching events'))
}
