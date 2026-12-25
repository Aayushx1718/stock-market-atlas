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
  return h('div',null,h('div',{className:'at-home-date'},'Trade date',button),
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
