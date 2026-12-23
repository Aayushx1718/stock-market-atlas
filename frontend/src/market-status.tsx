import { useEffect, useState } from 'react'

type ScheduledStatus = {exchange:string; status:'Open'|'Pre-open'|'Closed'|'Unknown'; next:string|null; next_event:string|null}
const clock = new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'})
const eventTime = new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',weekday:'short',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',hourCycle:'h23'})

export function MarketStatus() {
  const [exchange,setExchange]=useState('NSE')
  const [now,setNow]=useState(()=>new Date())
  const [market,setMarket]=useState<ScheduledStatus>()
  useEffect(()=>{
    const tick=window.setInterval(()=>setNow(new Date()),1000)
    return ()=>window.clearInterval(tick)
  },[])
  useEffect(()=>{
    const controller=new AbortController()
    const refresh=async()=>{
      try {
        const at=new Date().toISOString()
        const res=await fetch('/api/market-status?'+new URLSearchParams({exchange,at}),{signal:controller.signal})
        if(!res.ok) throw new Error('Schedule unavailable')
        const status=await res.json() as ScheduledStatus
        if(!controller.signal.aborted) setMarket(status)
      } catch {
        if(!controller.signal.aborted) setMarket(undefined)
      }
    }
    void refresh()
    const timer=window.setInterval(refresh,10000)
    return ()=>{controller.abort();window.clearInterval(timer)}
  },[exchange])
  const state=market?.exchange===exchange ? market : undefined
  return <div className="market-status-now" title="Atlas shows market hours; trades are placed through your broker.">
    <div className="market-status-row">
      <span>Market status now</span>
      <time dateTime={now.toISOString()} aria-label="Live IST clock">{clock.format(now)} IST</time>
    </div>
    <div className="market-status-row">
      <select aria-label="Market status exchange" value={exchange} onChange={event=>setExchange(event.target.value)}>
        <option>NSE</option><option>BSE</option>
      </select>
      <span className={'scheduled-status '+(state?.status==='Open'?'scheduled-open':'')}>Scheduled · {state?.status ?? 'Unknown'}</span>
      {state?.next && <small>{state.next_event} {eventTime.format(new Date(state.next))} IST</small>}
    </div>
  </div>
}
