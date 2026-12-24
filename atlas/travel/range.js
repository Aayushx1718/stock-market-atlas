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
  return h('div',null,h(Al,{...props,dates:props.dates.length?props.dates:data?.days||[]}),data&&h('div',{className:'at-summary'},summary.map(t=>h('div',{key:t},t)),h('a',{href:'/stock-time-travel#coverage'},'Coverage & setup')))
}

function AtlasRange({venue,span,day,mode,frame,apply,revision}){
  const h=k.createElement,{fmt,pick}=window.AtlasDates
  const info=useAtlasDays(venue,revision)
  const [choice,select]=k.useState(mode==='single'?'single':span?'custom':'full'),[from,start]=k.useState(''),[to,end]=k.useState(''),[error,warn]=k.useState('')
  const days=info?.days||[],last=days.at(-1)
  function change(value){
    select(value);warn('')
    start(span?.from||days[0]);end(day||span?.to||last)
    if(value==='full')apply('period',null)
    if(parseInt(value)&&last){
      const d=new Date(last),n=d.getUTCDate()
      d.setUTCDate(1);d.setUTCMonth(d.getUTCMonth()-parseInt(value))
      d.setUTCDate(Math.min(n,new Date(Date.UTC(d.getUTCFullYear(),d.getUTCMonth()+1,0)).getUTCDate()))
      apply('period',{from:d.toISOString().slice(0,10),to:last})
    }
  }
  function submit(){
    if(choice==='single'&&days.includes(to||last))apply('single',null,to||last)
    else if(choice==='custom'&&from<=to&&days.some(d=>d>=from&&d<=to))apply('period',{from,to})
    else return warn(from>to?'From must precede To':'No imported sessions in this range')
    warn('')
  }
  const dateButton=(label,value,set)=>h('button',{className:'at-date','aria-label':label,'aria-haspopup':'dialog',disabled:!info,onClick:()=>pick(info,value,set,choice==='single')},label+' · '+fmt(value))
  const axis=mode==='single'?[frame?.day]:frame?.axis_days||[]
  const gaps=info&&Object.entries(info.venues).filter(([ex])=>!venue||venue===ex).map(([ex,v])=>{
    const missing=v.due.filter(d=>d>=(span?.from||axis[0])&&d<=(span?.to||axis.at(-1))&&!v.days.includes(d))
    return missing.length?ex+' '+missing.length+' missing':''
  }).filter(Boolean)
  return h('div',{className:'at-period'},
    h('select',{'aria-label':'Daily view',value:choice,onChange:e=>change(e.target.value)},
      Object.entries({full:'Full history',single:'Single day',custom:'Custom range','1M':'1M','3M':'3M','6M':'6M','12M':'1Y','60M':'5Y'}).map(([v,t])=>h('option',{key:v,value:v},t))),
    ['single','custom'].includes(choice)&&h('div',{className:'at-fields'},
      choice==='custom'&&dateButton('From',from,start),dateButton(choice==='single'?'Trade date':'To',to||day||last,end),
      h('button',{onClick:submit,className:'at-go'},'Apply')),
    choice!=='full'&&h('button',{onClick:()=>change('full')},'Reset'),
    h('small',{'aria-live':'polite'},error||(axis[0]?[fmt(axis[0]),axis.length>1&&fmt(axis.at(-1)),axis.length+' imported',...(gaps||[])].filter(Boolean).join(' · '):'No sessions loaded')))
}
