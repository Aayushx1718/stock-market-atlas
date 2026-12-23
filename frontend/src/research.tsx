import { useEffect, useState } from 'react'
import { Download, Pause, Play, Search } from 'lucide-react'
import { Forecast } from './investment'
import { useApi, type Dataset } from './api'

type Listing = {id:number; exchange:string; key:string; isin:string|null; company:string; symbol:string; segment:string; status:string}
export type Bar = {open:number; high:number; low:number; close:number; volume:number; day:string; timestamp?:string}
type Breadth = {up:number; down:number; flat:number}
type Mover = {id:number; symbol:string; exchange:string; sector:string|null; return:number}
type OverviewData = {dates:string[]; movers:Mover[]; sectors:{name:string; return:number; count:number; relative:number|null}[]; sector_indices:{name:string;return:number|null;relative:number|null}[]; breadth:Breadth|null; benchmark:number|null; classification:boolean}
type ReplayData = {days:string[]; clock:string|null; steps:number; symbols:string[]; bars:Bar[]; rankings:{symbol:string; return:number}[]; breadth:Breadth|null}
type Trade = {signal:string; entry_day:string; entry:number; quantity:number; stop:number; exit_day:string; exit:number; pnl:number}
type SwingData = {available:boolean; sessions?:number; trades?:Trade[]; curve?:{day:string; equity:number; nifty?:number|null}[]; open_position?:boolean; net_return?:number|null; drawdown?:number; benchmark_return?:number|null}
const number = new Intl.NumberFormat('en-IN', {maximumFractionDigits:2})
const money = new Intl.NumberFormat('en-IN', {style:'currency',currency:'INR',maximumFractionDigits:2})
const percent = (value?:number|null) => value == null ? '—' : value.toLocaleString('en-IN',{style:'percent',maximumFractionDigits:2})
const tone = (value:number) => value > 0 ? 'good' : value < 0 ? 'negative' : 'muted'

function Heading({title, children}: {title:string; children:string}) {
  return <div className="page-heading"><h1>{title}</h1><p>{children}</p></div>
}

function Message({children}: {children:string}) {
  return <section className="panel empty" role="status">{children}</section>
}

function BreadthCards({breadth}: {breadth:Breadth}) {
  return <div className="breadth">
    <div className="stat"><span>Advancing</span><strong className="good">{breadth.up}</strong></div>
    <div className="stat"><span>Declining</span><strong className="negative">{breadth.down}</strong></div>
    <div className="stat"><span>Unchanged</span><strong>{breadth.flat}</strong></div>
  </div>
}

export function SectorMap({dataset}: {dataset:Dataset}) {
  const [nifty,setNifty]=useState(false)
  const [picked,setPicked]=useState('')
  const {data,error}=useApi<OverviewData>('/api/research/overview?nifty_only='+nifty,dataset)
  const ranked=[...(data?.sectors ?? [])].sort((a,b)=>(b.relative ?? b.return)-(a.relative ?? a.return))
  const points=ranked.filter(item=>item.relative!==null)
  const limit=Math.max(1,Math.ceil(Math.max(0,...points.map(item=>Math.abs(item.relative!)))))
  const count=Math.max(1,...points.map(item=>item.count))
  const width=Math.max(580,points.length*100+75), height=350
  const y=(value:number)=>42+(limit-value)/(limit*2)*(height-120)
  const pp=(value:number|null)=>value===null?'Unavailable':(value>0?'+':'')+number.format(value)+' pp'
  return <>
    <div className="page-heading compact"><div><h1>Sector Map</h1><p>Sector performance relative to Nifty over matching session dates.</p></div>
      <span className={'dataset-badge '+(dataset==='demo'?'demo':'')}>{dataset==='demo'?'Demo':'Official EOD'}</span></div>
    <section className="panel research-card compact">
      <div><h2>Matched period</h2><p>{data?.dates.length===2 ? data.dates[1]+' → '+data.dates[0] : 'Two imported sessions needed'} · {dataset==='demo'?'Demo Nifty':'Nifty'} {percent(data?.benchmark)}</p></div>
      <label><input type="checkbox" checked={nifty} onChange={event=>{setNifty(event.target.checked);setPicked('')}}/> Nifty 50 only</label>
    </section>
    {error && <Message>{error}</Message>}
    {!error && !data && <Message>Loading sector data…</Message>}
    {data && !points.length && <Message>{!data.breadth ? 'Import at least two daily sessions to calculate sector returns.' : !data.classification ? 'Supply sector classifications to calculate sector baskets.' : data.benchmark===null ? 'Matching Nifty closes are needed for relative returns.' : 'No matched sector baskets in this selection.'}</Message>}
    {!!ranked.length && <div className="sector-layout">
      <section className="panel research-card"><h2>Calculated sector baskets</h2><p>Equal-weight matched shares, one per ISIN. Bubble area represents the number of matched equities.</p>
        {!!points.length && <div className="scroll sector-scroll"><svg viewBox={`0 0 ${width} ${height}`} role="group" aria-label="Sector relative performance bubble chart">
          {[limit,limit/2,0,-limit/2,-limit].map(value=><g key={value}><line x1="64" x2={width-20} y1={y(value)} y2={y(value)} className={value?'trace-grid':'trace-zero'}/>
            <text x="55" y={y(value)+4} textAnchor="end">{pp(value)}</text></g>)}
          {points.map((item,index)=>{
            const x=70+(width-85)*(index+.5)/points.length
            const value=item.relative!, radius=30*Math.sqrt(item.count/count), color=value>=0?'#378772':'#ad6167'
            return <g key={item.name}><g role="button" tabIndex={0} aria-label={item.name+' bubble'} aria-pressed={picked===item.name}
              onClick={()=>setPicked(item.name)} onKeyDown={event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();setPicked(item.name)}}}>
              <title>{item.name} · {pp(value)} · {item.count} equities</title>
              <circle cx={x} cy={y(value)} r={radius} fill={color} fillOpacity={picked===item.name?'.4':'.2'} stroke={color} strokeWidth={picked===item.name?2.5:1.5}/>
              <text x={x} y={y(value)+4} textAnchor="middle" className="sector-value">{pp(value)}</text></g>
              <text x={x} y={height-27} textAnchor="middle">{item.name}</text></g>
          })}
        </svg></div>}
      </section>
      <section className="panel research-card"><h2>Ranked sectors</h2><div className="sector-ranking">
        {ranked.map(item=><button key={item.name} aria-pressed={picked===item.name} onClick={()=>setPicked(item.name)}>
          <span><strong>{item.name}</strong><small>{item.count} matched {item.count===1?'equity':'equities'}</small></span>
          <span><strong className={tone(item.relative ?? 0)}>{pp(item.relative)}</strong><small>{percent(item.return)} return</small></span>
        </button>)}</div></section>
    </div>}
    {picked && <section className="panel research-card"><h2>{picked} listings</h2><p>Matched closes over the selected period. Exchange listings are shown individually.</p>
      <div className="scroll"><table><thead><tr><th>Symbol</th><th>Exchange</th><th>Return</th></tr></thead><tbody>
        {data?.movers.filter(item=>item.sector===picked).map(item=><tr key={item.id}><td>{item.symbol}</td><td>{item.exchange}</td><td className={tone(item.return)}>{percent(item.return)}</td></tr>)}
      </tbody></table></div></section>}
    <section className="panel research-card sector-indices"><h2>Official sector indices</h2>
      {data?.sector_indices.length ? <div className="scroll"><table><thead><tr><th>Index</th><th>Matched return</th><th>Relative to Nifty</th></tr></thead>
        <tbody>{data.sector_indices.map(index=><tr key={index.name}><td>{index.name}</td><td>{percent(index.return)}</td><td>{pp(index.relative)}</td></tr>)}</tbody></table></div>
        : <p>No supplied official sector index closes for this period.</p>}
    </section>
  </>
}

function Picker({dataset,picked,choose}: {dataset:Dataset; picked:Listing|null; choose:(item:Listing)=>void}) {
  const [query,setQuery]=useState('')
  const {data,error}=useApi<{items:Listing[]}>('/api/listings?size=8&q='+encodeURIComponent(query),dataset)
  return <section className="panel research-card picker">
    <label className="search"><Search size={16}/><input aria-label="Search for a listing" placeholder={picked?.company ?? 'Search for a listing'} value={query} onChange={event=>setQuery(event.target.value)}/></label>
    {(query || !picked) && <div className="listing-options">
      {data?.items.map(item=><button key={item.id} onClick={()=>{choose(item);setQuery('')}}>{item.company} <small>{item.exchange} · {item.symbol}</small></button>)}
      {!data?.items.length && <p>{error ?? (data ? 'No matching listings.' : 'Loading listings…')}</p>}
    </div>}
  </section>
}

export function Candles({bars,marketPopup=false}: {bars:Bar[]; marketPopup?:boolean}) {
  const [hovered,setHovered]=useState<string|null>(null)
  const visible=marketPopup ? bars : bars.slice(-80)
  const current=marketPopup ? visible.find(bar=>(bar.timestamp ?? bar.day)===hovered) : undefined
  const rupees=(value:number)=>'₹'+value.toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2})
  const candleLabel=(bar:Bar)=>`${bar.timestamp ? bar.timestamp.slice(0,10)+' '+bar.timestamp.slice(11,16)+' IST' : bar.day}
    · Open ${rupees(bar.open)} · High ${rupees(bar.high)} · Low ${rupees(bar.low)} · Close ${rupees(bar.close)} · Volume ${number.format(bar.volume)}`
  const width=750, height=300, margin=64, chartHeight=188, volumeTop=206
  const min=Math.min(...visible.map(bar=>bar.low)), max=Math.max(...visible.map(bar=>bar.high))
  const maximumVolume=Math.max(1,...visible.map(bar=>bar.volume))
  const spacing=(width-margin-18)/visible.length
  const y=(value:number)=>12+(max-value)/(max-min || 1)*chartHeight
  return <div className="chart-wrap">
    {marketPopup && <p className="market-candle-tooltip" role="status">{current ? candleLabel(current) : 'Hover a candle or volume bar for its OHLC and volume.'}</p>}
    <svg role="img" aria-label={'OHLC candlestick and volume chart for '+visible.length+' bars'} viewBox={`0 0 ${width} ${height}`}>
      {[0,1,2,3,4].map(index=>{const value=max-(max-min)*index/4; return <g key={index}>
        <line x1={margin} x2={width-12} y1={y(value)} y2={y(value)} className="grid-line"/>
        <text x={8} y={y(value)+4}>{number.format(value)}</text>
      </g>})}
      <text x={8} y={volumeTop+32}>Volume</text>
      {visible.map((bar,index)=>{
        const x=margin+spacing*(index+.5), body=Math.min(12,spacing*.65), color=bar.close>=bar.open ? '#218067' : '#a65257'
        const date=bar.timestamp ?? bar.day
        return <g key={date} fill={color} stroke={color}>
          <title>{marketPopup ? candleLabel(bar) : `${date} · Open ${bar.open} · High ${bar.high} · Low ${bar.low} · Close ${bar.close} · Volume ${bar.volume}`}</title>
          {marketPopup && <rect data-candle={date} x={x-spacing/2} width={spacing} y={0} height={volumeTop+60}
            fill="transparent" stroke="none" onPointerEnter={()=>setHovered(date)} onPointerLeave={()=>setHovered(null)}/>}
          <line x1={x} x2={x} y1={y(bar.high)} y2={y(bar.low)} pointerEvents={marketPopup?"none":undefined}/>
          <rect x={x-body/2} y={Math.min(y(bar.open),y(bar.close))} width={body} height={Math.max(1,Math.abs(y(bar.open)-y(bar.close)))} pointerEvents={marketPopup?"none":undefined}/>
          <rect x={x-body/2} y={volumeTop+60-bar.volume/maximumVolume*52} width={body} height={bar.volume/maximumVolume*52} opacity=".55" pointerEvents={marketPopup?"none":undefined}/>
        </g>
      })}
      <text x={margin} y={height-10}>{visible[0]?.timestamp?.slice(11,16) ?? visible[0]?.day}</text>
      <text x={width-12} y={height-10} textAnchor="end">{visible.at(-1)?.timestamp?.slice(11,16) ?? visible.at(-1)?.day}</text>
    </svg>
  </div>
}

function MonthTrend({bars,start,end,gaps}: {bars:Bar[]; start:string; end:string; gaps:string[]}) {
  const width=780,height=150
  const closes=bars.map(bar=>bar.close)
  const low=Math.min(...closes), high=Math.max(...closes)
  const span=Date.parse(end)-Date.parse(start) || 1
  const x=(day:string)=>12+(Date.parse(day)-Date.parse(start))*(width-24)/span
  const y=(close:number)=>high===low?height/2:12+(high-close)*(height-24)/(high-low)
  const path=bars.map((bar,index)=>{
    const previous=bars[index-1]?.day
    const missing=previous && gaps.some(gap=>gap>previous && gap<bar.day)
    return `${index && !missing?'L':'M'} ${x(bar.day)} ${y(bar.close)}`
  }).join(' ')
  return <svg role="img" aria-label="Past one month observed close trend" viewBox={`0 0 ${width} ${height}`}>
    <path d={path} fill="none" stroke="currentColor" strokeWidth="2"/>
    {bars.map(bar=><circle key={bar.day} cx={x(bar.day)} cy={y(bar.close)} r="3"><title>{bar.day} · ₹{bar.close.toFixed(2)}</title></circle>)}
  </svg>
}

export function StockDetail({dataset,picked,choose,compare}: {dataset:Dataset; picked:Listing|null; choose:(item:Listing)=>void; compare:()=>void}) {
  const [selectedDay,setSelectedDay]=useState('')
  const catalog=useApi<{days:string[]}>('/api/dashboard?size=1',dataset)
  const days=catalog.data?.days ?? []
  const query=selectedDay ? '?through='+selectedDay : ''
  const {data,error}=useApi<{bars:Bar[]; month:Bar[]; missing_sessions:string[]; through:string|null; month_start:string|null;
    sector:string|null; nifty50:boolean|null}>(picked ? '/api/research/history/'+picked.id+query : '',dataset)
  return <>
    <Heading title="Stock Detail">Exchange-specific daily price history and volume.</Heading>
    <Picker dataset={dataset} picked={picked} choose={choose}/>
    {picked && <section className="panel research-card">
      <div className="compact"><div><h2>{picked.company}</h2>
        <p>{picked.exchange} · {picked.symbol} · {picked.isin ?? 'ISIN unavailable'}{data?.sector ? ' · '+data.sector : ''}{data?.nifty50 ? ' · Nifty 50' : ''}</p></div>
        <button className="research-button secondary" onClick={compare}>Listing Compare</button></div>
      <label>Trade date <select aria-label="Stock history date" value={selectedDay || days[0] || ''} onChange={event=>setSelectedDay(event.target.value)}>
        {days.length ? days.map(day=><option key={day}>{day}</option>) : <option value="">No imported sessions</option>}
      </select></label>
      <section className="monthly-stock-trend">
        <h3>Past 1 month</h3>
        {data && <p>{data.month_start ?? '—'} to {data.through ?? '—'} · Observed daily closes</p>}
        {data?.month.length ? <MonthTrend bars={data.month} start={data.month_start!} end={data.through!} gaps={data.missing_sessions}/>
          : <p>No data</p>}
        {!!data?.missing_sessions.length && <p>No data for {data.missing_sessions.length} scheduled sessions.</p>}
      </section>
      {data?.bars.length ? <Candles bars={data.bars}/> : <p role="status">{error ?? (data ? 'Prices not imported for this listing.' : 'Loading price history…')}</p>}
      {data?.bars.length ? <p className="muted">VWAP unavailable from daily OHLCV alone.</p> : null}
    </section>}
    {picked && <Forecast id={picked.id} dataset={dataset}/>}
  </>
}

export function Replay({dataset}: {dataset:Dataset}) {
  const [date,setDate]=useState('')
  const [step,setStep]=useState(0)
  const [running,setRunning]=useState(false)
  const [speed,setSpeed]=useState(1)
  const [selected,setSelected]=useState('')
  const params=new URLSearchParams(date ? {day:date} : {})
  const manifest=useApi<ReplayData>('/api/research/replay?'+params,dataset)
  const length=manifest.data?.steps ?? 0
  params.set('step',String(step))
  if (selected) params.set('symbol',selected)
  const frame=useApi<ReplayData>('/api/research/replay?'+params,dataset)
  useEffect(()=>{
    if (!running || step>=length-1) return
    const timer=window.setTimeout(()=>setStep(step+1),900/speed)
    return ()=>window.clearTimeout(timer)
  },[running,step,length,speed])
  const clock=frame.data?.clock
  const dates=manifest.data?.days ?? []
  const currentDate=date || dates.at(-1) || ''
  return <>
    <Heading title="Session Replay">Play completed intraday bars on a shared market clock.</Heading>
    {manifest.error && <Message>{manifest.error}</Message>}
    {!dates.length && !manifest.error && <Message>{manifest.data ? 'No intraday sessions available. Supply a verified local intraday file or switch to Demo.' : 'Loading replay sessions…'}</Message>}
    {!!dates.length && <>
      <section className="panel research-card">
        <div className="replay-controls"><label>Session <select aria-label="Replay date" value={currentDate} onChange={event=>{setDate(event.target.value);setStep(0);setSelected('');setRunning(false)}}>
          {dates.map(day=><option key={day}>{day}</option>)}</select></label>
        <button className="research-button" onClick={()=>{if(step>=length-1){setStep(0);setRunning(true)}else setRunning(!running)}}>
          {running && step<length-1 ? <><Pause size={15}/> Pause</> : <><Play size={15}/> Play</>}</button>
        <label>Speed <select aria-label="Replay speed" value={speed} onChange={event=>setSpeed(Number(event.target.value))}>{[0.5,1,2,4].map(rate=><option key={rate} value={rate}>{rate}×</option>)}</select></label>
        <output aria-label="Replay clock">{clock ? clock.slice(11,19)+' IST' : 'Loading frame…'}</output></div>
        <label className="scrubber">Replay time <input type="range" min={0} max={Math.max(0,length-1)} value={step} aria-label="Replay time" onChange={event=>{setStep(Number(event.target.value));setRunning(false)}}/></label>
      </section>
      {frame.error && <Message>{frame.error}</Message>}
      {frame.data?.breadth && <BreadthCards breadth={frame.data.breadth}/>}
      {frame.data && <div className="comparison-grid">
        <section className="panel research-card"><div className="compact"><h2>Intraday chart</h2>
          <select aria-label="Replay listing" value={frame.data.symbols.includes(selected) ? selected : ''} onChange={event=>setSelected(event.target.value)}>
            <option value="">First visible listing</option>{frame.data.symbols.map(symbol=><option key={symbol}>{symbol}</option>)}
          </select></div>{frame.data.bars.length ? <Candles bars={frame.data.bars}/> : <p>No completed bars for this listing at the selected time.</p>}</section>
        <section className="panel research-card"><h2>Rankings</h2><p>From each listing’s first bar open to its latest completed close.</p>
          <div className="scroll"><table><thead><tr><th>Listing</th><th>Session return</th></tr></thead><tbody>
            {frame.data.rankings.slice(0,12).map(row=><tr key={row.symbol}><td>{row.symbol}</td><td className={tone(row.return)}>{percent(row.return)}</td></tr>)}
          </tbody></table></div></section>
      </div>}
    </>}
  </>
}

const swingFields = [
  {key:'capital', label:'Starting capital (₹)', value:'100000', min:100, max:1000000000000},
  {key:'risk_pct', label:'Risk per trade (%)', value:'1', min:.01, max:10},
  {key:'stop_pct', label:'Stop distance (%)', value:'5', min:.01, max:99.99},
  {key:'cost_bps', label:'Costs per side (bps)', value:'10', min:0, max:1000},
  {key:'slip_bps', label:'Slippage per side (bps)', value:'10', min:0, max:1000},
]

function EquityCurve({curve}: {curve:NonNullable<SwingData['curve']>}) {
  const width=700, height=200, inset=69
  const values=curve.flatMap(point=>point.nifty==null ? [point.equity] : [point.equity,point.nifty])
  const min=Math.min(...values), max=Math.max(...values)
  const y=(value:number)=>15+(max-value)/(max-min || 1)*(height-47)
  const x=(index:number)=>inset+index/Math.max(1,curve.length-1)*(width-inset-18)
  let hasBenchmark=false, penDown=false, benchmark=''
  curve.forEach((point,index)=>{
    if(point.nifty==null) {penDown=false; return}
    benchmark+=(penDown?'L':'M')+x(index)+' '+y(point.nifty)+' '
    penDown=true
    hasBenchmark=true
  })
  return <div className="chart-wrap"><svg role="img" aria-label="Strategy equity and Nifty benchmark curve" viewBox={`0 0 ${width} ${height}`}>
    {[min,(min+max)/2,max].map((value,index)=><g key={index}><line x1={inset} x2={width-17} y1={y(value)} y2={y(value)} className="grid-line"/>
      <text x={3} y={y(value)+4}>{number.format(value)}</text></g>)}
    {hasBenchmark && <path d={benchmark} stroke="#71879b" strokeDasharray="5 4" fill="none" strokeWidth={2}/>}
    <polyline points={curve.map((point,index)=>x(index)+','+y(point.equity)).join(' ')} fill="none" stroke="#218067" strokeWidth={2.5}/>
    <text x={inset} y={height-6}>{curve[0]?.day}</text><text x={width-17} y={height-6} textAnchor="end">{curve.at(-1)?.day}</text>
  </svg><small><span className="good">━━ Strategy</span>{hasBenchmark && ' · ┄┄ Nifty benchmark'}</small></div>
}

function saveTrades(trades:Trade[]) {
  const fields=['signal','entry_day','entry','quantity','stop','exit_day','exit','pnl'] as const
  const csv=[fields.join(','),...trades.map(trade=>fields.map(field=>trade[field]).join(','))].join('\r\n')
  const url=URL.createObjectURL(new Blob([csv],{type:'text/csv'}))
  const link=document.createElement('a')
  link.href=url
  link.download='stock-market-atlas-trades.csv'
  link.click()
  setTimeout(()=>URL.revokeObjectURL(url),1000)
}

export function Swing({dataset,picked,choose}: {dataset:Dataset; picked:Listing|null; choose:(item:Listing)=>void}) {
  const [request,setRequest]=useState('')
  const [saved] = useState<Record<string,string>>(()=>{
    try { return JSON.parse(localStorage.getItem('atlas.swing.settings.v1') ?? '{}') ?? {} }
    catch { return {} }
  })
  const {data,error}=useApi<SwingData>(request,dataset)
  return <>
    <Heading title="Swing Lab">Test a 20-session breakout on one exchange listing.</Heading>
    <Picker dataset={dataset} picked={picked} choose={item=>{choose(item);setRequest('')}}/>
    <form className="panel research-card" onSubmit={event=>{
      event.preventDefault()
      const settings = Object.fromEntries(new FormData(event.currentTarget)) as Record<string,string>
      try { localStorage.setItem('atlas.swing.settings.v1',JSON.stringify(settings)) } catch { /* Session-only settings. */ }
      if(picked) setRequest('/api/research/swing/'+picked.id+'?'+new URLSearchParams(settings))
    }}>
      <div className="compact"><h2>20-session breakout</h2>{dataset==='demo' && <span className="dataset-badge demo">Demo</span>}</div>
      <p>Signal above the prior 20 highs at close. Fill at the next imported session open. Exit at a fixed stop, with gap fills at the open. Open positions are marked to market.</p>
      <div className="swing-fields">{swingFields.map(field=><label key={field.key}>{field.label}<input name={field.key} type="number" defaultValue={saved[field.key] ?? field.value} min={field.min} max={field.max} step="any" required/></label>)}</div>
      <button className="research-button" disabled={!picked}>Run backtest</button>
    </form>
    {error && <Message>{error}</Message>}
    {request && !error && !data && <Message>Running backtest…</Message>}
    {data && !data.available && <Message>{'At least 22 sessions are required. This listing has '+data.sessions+'.'}</Message>}
    {data?.available && <>
      <section className="panel research-card"><h2>{dataset==='demo' ? 'Demo equity curve' : 'Equity curve'}</h2>
        <div className="breadth"><div className="stat"><span>Net return</span><strong>{percent(data.net_return)}</strong></div>
          <div className="stat"><span>Max drawdown</span><strong>{percent(data.drawdown)}</strong></div>
          <div className="stat"><span>{dataset==='demo' ? 'Demo Nifty' : 'Nifty benchmark'}</span><strong>{percent(data.benchmark_return)}</strong></div></div>
        {data.curve?.length ? <EquityCurve curve={data.curve}/> : null}
        <p>Daily close-marked equity includes open positions. Corporate actions are unadjusted unless already reflected in the input. Current-universe selection can introduce survivorship bias.</p>
      </section>
      <section className="panel research-card"><div className="compact"><h2>Closed trades</h2>
        <button className="research-button secondary" disabled={!data.trades?.length} onClick={()=>saveTrades(data.trades ?? [])}><Download size={15}/> CSV trade log</button></div>
        {data.open_position && <p>A position is still open at the end of the series.</p>}
        {data.trades?.length ? <div className="scroll"><table><thead><tr><th>Signal</th><th>Entry date</th><th>Exit date</th><th>Shares</th><th>Net P&L</th></tr></thead>
        <tbody>{data.trades.map(trade=><tr key={trade.entry_day}><td>{trade.signal}</td><td>{trade.entry_day}</td><td>{trade.exit_day}</td><td>{trade.quantity}</td><td className={tone(trade.pnl)}>{money.format(trade.pnl)}</td></tr>)}</tbody></table></div> : <p>No completed trades.</p>}
      </section>
    </>}
  </>
}
