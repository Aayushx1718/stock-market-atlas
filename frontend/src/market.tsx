import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { KeyboardEvent, RefObject } from 'react'
import { ArrowDownUp, ArrowUpRight, ChevronDown, ChevronLeft, ChevronRight, Maximize2, Minimize2, Pause, Play, Search, SkipBack, SkipForward, X } from 'lucide-react'
import { useApi, type Dataset } from './api'
import { Candles, type Bar } from './research'

type Point = {timestamp:string; value:number; price?:number; gap?:boolean}
export type MarketStock = {id:number; company:string; symbol:string; key:string; exchange:string; isin:string|null; segment:string;
  status:string; sector:string|null; close:number|null; change:number|null; volume:string|null; trace?:Point[]; window_stats?:{start_price:number;start_time:string;high:number;low:number;last_time:string}}
export type Frame = {focus_trace?:Point[];stocks_with_bars?:number; days:string[]; day:string|null; clock:string|null; steps:number; step:number|null; sectors:string[];
  movers:MarketStock[]; items:MarketStock[]; total:number; benchmark:Point[]; detail:(MarketStock & {bars:Bar[]})|null;
  start_time:string|null; end_time:string|null; exchanges_with_imports?:string[]}
const integer = new Intl.NumberFormat('en-IN')
const price = new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:2})
const dayFormat = new Intl.DateTimeFormat('en-IN',{dateStyle:'medium',timeZone:'UTC'})
export const signed = (value:number, digits=2) => (value>0?'+':'')+value.toFixed(digits)
const seriesColor = (change:number) => change>0 ? '#82f59b' : change<0 ? '#ff6482' : '#a1b7bd'
const clockLabel = (stamp:string) => stamp.slice(11,16)
const exactClock = (stamp:string) => stamp.slice(11,19)+' IST'
const columns = [['company','Company'],['symbol','Symbol'],['exchange','Exchange'],['segment','Segment'],['close','Close'],['change','Return'],['volume','Volume']] as const

function activate(event:KeyboardEvent, callback:()=>void) {
  if(event.key==='Enter' || event.key===' ') {event.preventDefault();callback()}
}

type LinkProps = {active:number|null; highlight:(id:number|null)=>void; open:(stock:MarketStock)=>void}

function Traces({frame,daily=false,mixed=false,active,highlight,open}: LinkProps & {frame:Frame; daily?:boolean; mixed?:boolean}) {
  const pointPrices=mixed || daily
  const gradientId=useId()
  const [pointHover,setPointHover]=useState<{id:number;timestamp:string}|null>(null)
  const hoveredStock=frame.movers.find(stock=>stock.id===pointHover?.id)
  const hoveredPoint=hoveredStock?.trace?.find(point=>point.timestamp===pointHover?.timestamp)
  const width=550, height=405, left=52, right=21, top=20, bottom=36
  const input=frame.movers.flatMap(row=>row.trace?.map(point=>Math.abs(point.value)) ?? [])
  const limit=Math.max(.5, Math.ceil(Math.max(0,...input,...frame.benchmark.map(point=>Math.abs(point.value)))*2)/2)
  const start=Date.parse(frame.start_time ?? ''), end=Date.parse(frame.end_time ?? '')
  const x=(time:string)=>left+(end===start ? 1 : (Date.parse(time)-start)/(end-start || 1))*(width-left-right)
  const y=(value:number)=>top+(limit-value)/(2*limit)*(height-top-bottom)
  const path=(points:Point[])=>points.map((point,index)=>(index && !point.gap?'L':'M')+x(point.timestamp)+' '+y(point.value)).join(' ')
  const axis=daily
    ? frame.start_time && frame.end_time
      ? [{fraction:1,label:dayFormat.format(new Date(frame.end_time))},
        ...(start!==end ? [{fraction:0,label:dayFormat.format(new Date(frame.start_time))}] : [])]
      : [] : frame.start_time && frame.end_time
    ? [0,.25,.5,.75,1].map(fraction=>({fraction,label:new Date(start+(end-start)*fraction+19800000).toISOString().slice(11,16)}))
    : []
  return <div className="trace-wrap">
    <div className="trace-legend"><strong>{daily?'Daily close history · Official EOD':'Intraday returns'}</strong><span><i className="legend-dot positive"/> {mixed?"Above 0%":"Gainers"}</span><span><i className="legend-dot negative"/> {mixed?"Below 0%":"Losers"}</span>{!!frame.benchmark.length && <span><i className="legend-dot benchmark"/> Demo Nifty</span>}</div>
    {pointPrices && <p className="trace-point-tip" aria-live="polite">{hoveredStock && hoveredPoint?.price!==undefined
      ? `${hoveredStock.symbol} · ${daily?dayFormat.format(new Date(hoveredPoint.timestamp)):exactClock(hoveredPoint.timestamp)} · ${price.format(hoveredPoint.price)} · ${signed(hoveredPoint.value)}%`
      : daily ? (start===end ? 'One imported session. Markers show the return from the official previous close.' : 'Returns from each stock’s first close in this window. Rank uses the selected day.') : 'Hover a price point for the observed price and time.'}</p>}
    <svg viewBox={`0 0 ${width} ${height}`} role="group" aria-label={daily?"Official daily return lines":"Intraday price-performance traces"}>
      <defs>
        {mixed && <linearGradient id={gradientId+'-sign'} gradientUnits="userSpaceOnUse"
          x1="0" x2="0" y1={top} y2={height-bottom}>
          <stop offset=".5" stopColor={seriesColor(1)}/><stop offset=".5" stopColor={seriesColor(-1)}/>
        </linearGradient>}
        <linearGradient id={gradientId+'-up'} x1="0" y1="1" x2="0" y2="0" gradientUnits="objectBoundingBox">
          <stop offset="0" stopColor="#53ed80" stopOpacity=".12"/><stop offset="1" stopColor="#53ed80" stopOpacity=".015"/>
        </linearGradient>
        <linearGradient id={gradientId+'-down'} x1="0" y1="0" x2="0" y2="1" gradientUnits="objectBoundingBox">
          <stop offset="0" stopColor="#fa4567" stopOpacity=".14"/><stop offset="1" stopColor="#fa4567" stopOpacity=".02"/>
        </linearGradient>
      </defs>
      {!mixed && <><rect x={left} y={top} width={width-left-right} height={y(0)-top} fill={`url(#${gradientId}-up)`}/>
      <rect x={left} y={y(0)} width={width-left-right} height={y(-limit)-y(0)} fill={`url(#${gradientId}-down)`}/></>}
      {[1,.5,0,-.5,-1].map(fraction=><g key={fraction}>
        <line x1={left} x2={width-right} y1={y(fraction*limit)} y2={y(fraction*limit)} className={fraction?'trace-grid':'trace-zero'}/>
        <text x={left-9} y={y(fraction*limit)+4} textAnchor="end">{signed(fraction*limit,1)}%</text>
      </g>)}
      {axis.map(({fraction,label})=>{
        const position=left+(width-left-right)*fraction
        return <g key={fraction}><line x1={position} x2={position} y1={top} y2={height-bottom} className="trace-grid"/>
          <text x={position} y={height-10} textAnchor={daily?(fraction===0?"start":"end"):"middle"}>{label}</text></g>
      })}
      {frame.clock && <line className="trace-clock" x1={x(frame.clock)} x2={x(frame.clock)} y1={top} y2={height-bottom}/>}
      {!!frame.benchmark.length && <path d={path(frame.benchmark)} stroke="#9bb4ff" strokeWidth="2" strokeDasharray="5 4" fill="none"/>}
      {frame.movers.map(stock=>{
        const points=stock.trace ?? [], last=points.at(-1)
        if(!last) return null
        const endX=x(last.timestamp), endY=y(last.value)
        const line=path(points)
        const color=seriesColor(stock.change ?? 0)
        const chosen=active===stock.id
        return <g key={stock.id} style={{color}} role="button" tabIndex={0} aria-label={stock.symbol+' trace'} data-part="trace" data-stock={stock.id}
          className={active==null ? '' : active===stock.id ? 'is-active' : 'is-muted'}
          onPointerEnter={()=>highlight(stock.id)} onPointerLeave={()=>highlight(null)} onFocus={()=>highlight(stock.id)} onBlur={()=>highlight(null)}
          onClick={()=>open(stock)} onKeyDown={event=>activate(event,()=>open(stock))}>
          <title>{stock.symbol} · {stock.change==null?"":signed(stock.change)+"%"}</title>
          <path className="trace-hit" d={line} fill="none" stroke="transparent" strokeWidth="12"/>
          <path className="market-trace-stroke" d={line} fill="none" stroke={chosen?'#fff3f7':mixed?`url(#${gradientId}-sign)`:color}
            strokeWidth={chosen ? 2.7 : 1.5} pointerEvents="none"/>
          {points.map((point,index)=>index<points.length-1 && points[index+1].gap &&
            <circle key={point.timestamp} cx={x(point.timestamp)} cy={y(point.value)} r="2" fill={color}/>)}
          {pointPrices && points[0] && <circle cx={x(points[0].timestamp)} cy={y(points[0].value)}
            r="4.5" fill="none" stroke={color} strokeWidth="1.2" pointerEvents="none" className="trace-start-marker"/>}
          {pointPrices && points.filter(point=>point.price!==undefined).map(point=><circle
            key={point.timestamp} cx={x(point.timestamp)} cy={y(point.value)} r={chosen?5:4}
            fill="transparent" pointerEvents="all"
            onPointerEnter={()=>setPointHover({id:stock.id,timestamp:point.timestamp})} onPointerLeave={()=>setPointHover(null)}>
            <title>{stock.symbol} · {daily?dayFormat.format(new Date(point.timestamp)):exactClock(point.timestamp)} · {price.format(point.price!)} · {signed(point.value)}%</title>
          </circle>)}
          <circle pointerEvents={pointPrices?'none':undefined} data-trace-anchor={stock.id} cx={endX} cy={endY} r={chosen ? 4.5 : 2.7} fill={chosen ? "#fff3f7" : color}/>
        </g>
      })}
    </svg>
  </div>
}

function Sparkline({points,color}: {points:Point[]; color:string}) {
  if(points.length<2) return null
  const low=Math.min(...points.map(point=>point.value)), high=Math.max(...points.map(point=>point.value))
  const start=Date.parse(points[0].timestamp), duration=Date.parse(points.at(-1)!.timestamp)-start
  const xy=(point:Point)=>[2+(Date.parse(point.timestamp)-start)/(duration||1)*48,
    17-(point.value-low)/(high-low||1)*14]
  const segments:Point[][]=[]
  for(const point of points) {
    if(!segments.length || point.gap) segments.push([])
    segments[segments.length-1].push(point)
  }
  return <svg viewBox="0 0 52 20" preserveAspectRatio="none" className="sparkline" aria-hidden="true" style={{color}}>
    {segments.map(segment=>{
      const coordinates=segment.map(point=>xy(point).join(',')).join(' ')
      const [first]=xy(segment[0]),[last]=xy(segment[segment.length-1])
      return segment.length>1 ? <g key={segment[0].timestamp}>
        <polygon points={`${first},20 ${coordinates} ${last},20`} fill="currentColor" opacity=".16"/>
        <polyline points={coordinates} fill="none" stroke="currentColor" strokeWidth={1.4} vectorEffect="non-scaling-stroke"/>
      </g> : <circle key={segment[0].timestamp} cx={first} cy={xy(segment[0])[1]} r={1} fill="currentColor"/>
    })}
  </svg>
}

function TraceConnectors({plot, stocks, active, selected}: {plot:RefObject<HTMLDivElement|null>; stocks:MarketStock[]; active:number|null; selected:number|null}) {
  const [paths,setPaths]=useState<{id:number; d:string; color:string}[]>([])
  useLayoutEffect(()=>{
    const board=plot.current
    if(!board) return
    const measure=()=>{
      const bounds=board.getBoundingClientRect()
      const chart=board.querySelector('.trace-wrap')?.getBoundingClientRect()
      setPaths(stocks.flatMap(stock=>{
        const rank=board.querySelector('[data-rank-anchor="'+stock.id+'"]')
        const target=rank?.getBoundingClientRect()
        const tile=board.querySelector('[data-part="tile"][data-stock="'+stock.id+'"]')?.getBoundingClientRect()
        const rail=rank?.closest('.rank-rail')?.getBoundingClientRect()
        if(!target || !tile || !rail) return []
        const start=target.left+target.width/2-bounds.x, row=target.top+target.height/2-bounds.y
        const edge=rail.right-bounds.x, tx=tile.left-bounds.x, ty=tile.top+tile.height/2-bounds.y
        if(tx<=edge) return []
        const source=board.querySelector('[data-trace-anchor="'+stock.id+'"]')?.getBoundingClientRect()
        let head=`M ${start} ${row}`
        if(source && chart && target.left>=chart.right-2) {
          const x=source.x+source.width/2-bounds.x, y=source.y+source.height/2-bounds.y
          const bend=chart.right-bounds.x
          head=`M ${x} ${y} C ${bend-16} ${y}, ${bend+5} ${row}, ${start} ${row}`
        }
        const d=`${head} L ${edge} ${row} C ${edge+6} ${row}, ${tx-10} ${ty}, ${tx} ${ty}`
        return [{id:stock.id,d,color:seriesColor(stock.change ?? 0)}]
      }))
    }
    measure()
    const observer=new ResizeObserver(measure)
    observer.observe(board)
    return ()=>observer.disconnect()
  },[plot,stocks])
  return <svg className="trace-connectors" aria-hidden="true">{paths.map(path=>
    <g key={path.id} style={{color:path.color}} opacity={active===null?.43:active===path.id?1:.06}>
      <path d={path.d} stroke="currentColor" strokeWidth={active===path.id?1.8:1} fill="none"
        className={selected===path.id?'connector-highlight':undefined}/>
      {selected===path.id && <path d={path.d} stroke="currentColor" strokeWidth={active===path.id?2.5:1.8}
        className="connector-pulse" fill="none"/>}
    </g>)}</svg>
}

function Ranks({stocks,active,highlight,open,followFocus=false,showWindow=false}: LinkProps & {stocks:MarketStock[]; followFocus?:boolean; showWindow?:boolean}) {
  const limit=Math.max(1,...stocks.map(stock=>Math.abs(stock.change ?? 0)))
  const groups=[
    {label:'Gainers',kind:'up', rows:stocks.filter(stock=>(stock.change ?? 0)>0)},
    {label:'Unchanged',kind:'flat', rows:stocks.filter(stock=>stock.change===0)},
    {label:'Losers',kind:'down', rows:stocks.filter(stock=>(stock.change ?? 0)<0)},
    {label:'Return unavailable',kind:'flat', rows:stocks.filter(stock=>stock.change==null)},
  ].filter(group=>group.rows.length)
  const events=(stock:MarketStock)=>({
    onPointerEnter:()=>highlight(stock.id),onPointerLeave:()=>highlight(null),
    onFocus:()=>highlight(stock.id),onBlur:()=>highlight(null),onClick:()=>open(stock),
  })
  const state=(id:number)=>active===null?'':active===id?' is-active':' is-muted'
  const spotlight=(rows:MarketStock[],kind:string)=>{
    const ranked=kind==='down'?rows.slice(-2).reverse():rows.slice(0,2)
    const focused=followFocus ? rows.find(stock=>stock.id===active) : undefined
    return focused && !ranked.includes(focused) ? [focused,ranked[0]] : ranked
  }
  return <div className="rank-wrap terminal-ranks">
    <div className="terminal-head"><span>Rank</span><span>Market tiles</span><span>In focus</span></div>
    {groups.map(({label,kind,rows})=><section key={label} className={'mover-band '+kind} aria-label={label}>
      <div className="band-heading"><h3>{label}</h3><span>{rows.length}</span></div>
      <div className="band-content">
        <div className="rank-rail">{rows.map(stock=>{
          if(stock.change==null) return <span key={stock.id} className="rail-button" aria-hidden="true"/>
          const value=stock.change, width=Math.max(5,Math.abs(value)/limit*88)
          return <button key={stock.id} type="button" data-part="bar" data-stock={stock.id} title={stock.symbol+' '+signed(value)+'%'}
            className={'rail-button'+state(stock.id)} aria-label={stock.symbol+' bar'} {...events(stock)}>
            <svg viewBox="0 0 100 18" preserveAspectRatio="none" aria-hidden="true">
              <rect x="1" y="4" width={width} height="10" rx="2" fill={seriesColor(value)} fillOpacity=".56"/>
              <circle data-rank-anchor={stock.id} cx={width+1} cy="9" r="2" fill={seriesColor(value)}/>
            </svg>
          </button>
        })}</div>
        <div className="mover-grid">{rows.map(stock=><button key={stock.id} type="button" data-part="tile" data-stock={stock.id}
          className={'terminal-tile'+state(stock.id)} aria-label={stock.symbol+' '+stock.exchange+' tile'} {...events(stock)}>
          <strong>{stock.symbol}</strong><span className="terminal-return">{stock.change==null?'Return unavailable':signed(stock.change)+'%'}</span>
          <small>{stock.exchange}</small><Sparkline points={stock.trace ?? []} color={seriesColor(stock.change ?? 0)}/>
        </button>)}</div>
        <div className="spotlight-list">{spotlight(rows,kind).map(stock=>
          <button key={stock.id} type="button" className={'spotlight-card'+state(stock.id)} aria-label={stock.symbol+' spotlight'} {...events(stock)}>
            <span><strong>{stock.symbol}</strong><small>{stock.exchange}</small></span>
            <b>{stock.change==null?'—':signed(stock.change)+'%'}</b>
            <Sparkline points={stock.trace ?? []} color={seriesColor(stock.change ?? 0)}/>
            {stock.close!==null && <small>{price.format(stock.close)}{showWindow && stock.window_stats ? ' · '+exactClock(stock.window_stats.last_time) : ''}</small>}
            {showWindow && stock.window_stats && <small className="window-prices">
              Start {price.format(stock.window_stats.start_price)} · {exactClock(stock.window_stats.start_time)}
              <br/>High {price.format(stock.window_stats.high)} · Low {price.format(stock.window_stats.low)}
            </small>}
          </button>)}</div>
      </div>
    </section>)}
    {!stocks.length && <p className="rank-empty">No eligible returns in this selection.</p>}
  </div>
}

function DayRange({bar,previousClose}: {bar:Bar;previousClose:number|null}) {
  const closePosition=bar.high===bar.low ? 50 : (bar.close-bar.low)/(bar.high-bar.low)*100
  return <div className="market-day-range">
    <div><strong>Daily range</strong><span>Previous close {previousClose==null?'unavailable':price.format(previousClose)}</span></div>
    <div className="market-range-track" aria-label={`Close ${price.format(bar.close)} within the daily range`}>
      <i style={{left:closePosition+'%'}}/>
    </div>
    <div><span>{price.format(bar.low)} low</span><span>{price.format(bar.high)} high</span></div>
    <p>Only one daily candle is available in this window. A daily trend needs another trading date.</p>
  </div>
}

export function MarketOverview({dataset, compare, openDemo}: {dataset:Dataset; openDemo:()=>void; compare:(stock:MarketStock,day:string|null)=>void}) {
  const demo=dataset==='demo'
  const coverage=useApi<{status:string}>(demo?'':'/api/listing-coverage',dataset)
  const [mode,setMode]=useState<'eod'|'intraday'>('eod')
  const mixed=!demo && mode==='intraday'
  const replay=demo || mixed
  const [windowStart,setWindowStart]=useState('full')
  const [day,setDay]=useState('')
  const [sector,setSector]=useState('')
  const [exchange,setExchange]=useState('')
  const [density,setDensity]=useState('expanded')
  const [expanded,setExpanded]=useState(false)
  const [step,setStep]=useState<number|null>(null)
  const [running,setRunning]=useState(false)
  const [active,setActive]=useState<number|null>(null)
  const [direction,setDirection]=useState<'all'|'up'|'down'>('all')
  const [selected,setSelected]=useState<MarketStock|null>(null)
  const plot=useRef<HTMLDivElement>(null)
  const trigger=useRef<HTMLElement|null>(null)
  const [query,setQuery]=useState('')
  const [sort,setSort]=useState(demo?'company':'change')
  const [descending,setDescending]=useState(!demo)
  const [pageSize,setPageSize]=useState(25)
  const [sizeInput,setSizeInput]=useState('25')
  const [jumpInput,setJumpInput]=useState('')
  const [paginationError,setPaginationError]=useState('')
  const [segment,setSegment]=useState('')
  const [movement,setMovement]=useState('')
  const [page,setPage]=useState(1)
  const base=new URLSearchParams(day ? {day} : {})
  if(exchange && !demo) base.set('exchange',exchange)
  if(!demo) base.set('window',windowStart)
  base.set('step','0')
  base.set('intraday_only','true')
  const manifest=useApi<Frame>('/api/research/waterfall?'+base,dataset)
  const params=new URLSearchParams({q:query,sector,sort,density,descending:String(descending),page:String(page)})
  if(day) params.set('day',day)
  if(exchange) params.set('exchange',exchange)
  const replayParams=demo ? params : new URLSearchParams({density,sector,window:windowStart})
  if(day) replayParams.set('day',day)
  if(exchange) replayParams.set('exchange',exchange)
  if(step!==null) replayParams.set('step',String(step))
  if(replay) replayParams.set('intraday_only','true')
  const result=useApi<Frame>((demo || mixed)?'/api/research/waterfall?'+replayParams:'',dataset)
  const focusReplayParams=new URLSearchParams(replayParams)
  if(selected) focusReplayParams.set('focus',String(selected.id))
  const replayDetail=useApi<Pick<Frame,'detail'>>(replay && selected?'/api/research/waterfall?'+focusReplayParams:'',dataset)
  if(!demo) {
    params.set('size',String(pageSize))
    params.set('group_isin','true')
    if(segment) params.set('segment',segment)
    if(movement) params.set('movement',movement)
  }
  const imported=useApi<Pick<Frame,'day'|'days'|'items'|'total'|'sectors'> & {group_total?:number; listing_total?:number}>(demo?'':'/api/dashboard?'+params,dataset)
  const eodParams=new URLSearchParams({density:'expanded'})
  if(day) eodParams.set('day',day)
  if(exchange) eodParams.set('exchange',exchange)
  const dailyFrame=useApi<Frame>(demo?'':'/api/research/waterfall?'+eodParams,dataset)
  const noIntraday=mixed && !!result.data && !result.data.steps
  const dailyChart=!replay || noIntraday
  const frame=dailyChart ? dailyFrame.data : result.data
  const focusDailyParams=new URLSearchParams(eodParams)
  if(selected) focusDailyParams.set('focus',String(selected.id))
  const dailyDetail=useApi<Pick<Frame,'focus_trace'|'start_time'|'end_time'>>(
    dailyChart && selected && !dailyFrame.data?.movers.some(stock=>stock.id===selected.id)
      ? '/api/research/waterfall?'+focusDailyParams : '',dataset)
  const directory=demo ? frame : imported.data
  const selectedDay=frame?.day ?? directory?.day ?? null
  const total=imported.data?.group_total ?? directory?.total ?? 0
  const pageCount=Math.max(1,Math.ceil(total/(demo?12:pageSize)))
  const pageNumbers=Array.from(new Set([1,page-2,page-1,page,page+1,page+2,pageCount]))
    .filter(number=>number>=1 && number<=pageCount).sort((a,b)=>a-b)
  const changePage=(next:number)=>{setPage(next);setJumpInput('');setPaginationError('')}
  const applySize=(value:string)=>{
    const size=Number(value)
    if(!/^\d+$/.test(value.trim()) || size<1 || size>100) {
      setPaginationError('Enter a whole number from 1 to 100.')
      return
    }
    setPageSize(size);setSizeInput(String(size));changePage(1)
  }
  const visualFrame=useMemo(()=>{
    if(!frame) return frame
    const visible=frame.movers.filter(stock=>direction==='all' || (direction==='up' ? (stock.change ?? 0)>0 : (stock.change ?? 0)<0))
    if(dailyChart && selected && !visible.some(stock=>stock.id===selected.id)) {
      visible.push({...selected,trace:frame.movers.find(stock=>stock.id===selected.id)?.trace ?? dailyDetail.data?.focus_trace ?? []})
    }
    const start_time=dailyDetail.data?.start_time ?? frame.start_time
    const movers=dailyChart && start_time===frame.end_time ? visible.map(stock=>
      stock.trace?.length===1 && stock.change!=null
        ? {...stock,trace:[{...stock.trace[0],value:stock.change}]}
        : stock) : visible
    return {...frame,movers,start_time}
  },[frame,direction,dailyChart,selected,dailyDetail.data])
  const dates=demo ? manifest.data?.days ?? []
    : [...new Set([...(directory?.days ?? []), ...(dailyFrame.data?.days ?? []), ...(manifest.data?.days ?? [])])].sort().reverse()
  const sectors=(replay ? manifest.data?.sectors : directory?.sectors) ?? []
  const steps=manifest.data?.steps ?? frame?.steps ?? 0
  const position=step ?? Math.max(0,steps-1)
  const history=useApi<{bars:Bar[]; month:Bar[]; previous_close:number|null}>(dailyChart && selected && (day || dates[0]) ?
    '/api/research/history/'+selected.id+'?popup=true&through='+(day || dates[0]) : '',dataset)
  const bars=!dailyChart ? replayDetail.data?.detail?.bars : history.data?.month
  const latestBar=bars?.at(-1)
  const currentBar=latestBar && (!dailyChart || latestBar.day===selectedDay) ? latestBar : undefined
  const replayWindow=mixed && !dailyChart ? replayDetail.data?.detail?.window_stats : undefined
  const displayOpen=replayWindow ? bars?.[0]?.open : currentBar?.open
  const displayHigh=replayWindow?.high ?? currentBar?.high
  const displayLow=replayWindow?.low ?? currentBar?.low
  const selectedQuote=!dailyChart ? replayDetail.data?.detail : selected
  const returnValue=selectedQuote?.change
  const volume=selectedQuote?.volume
  useEffect(()=>{
    if(!running || !frame?.clock || position>=steps-1) return
    const timer=window.setTimeout(()=>setStep(position+1),650)
    return ()=>window.clearTimeout(timer)
  },[running,position,steps,frame?.clock])

  const dismiss=()=>{
    setSelected(null)
    trigger.current?.focus({preventScroll:true})
  }
  useEffect(()=>{
    if(!selected) return
    const close=(event:globalThis.KeyboardEvent)=>{if(event.key==='Escape') dismiss()}
    window.addEventListener('keydown',close)
    return ()=>window.removeEventListener('keydown',close)
  },[selected])
  useEffect(()=>{
    if(!expanded) return
    const close=(event:globalThis.KeyboardEvent)=>{
      if(event.key==='Escape' && !selected) setExpanded(false)
    }
    window.addEventListener('keydown',close)
    return ()=>window.removeEventListener('keydown',close)
  },[expanded,selected])
  const open=(stock:MarketStock)=>{
    trigger.current=document.activeElement instanceof HTMLElement ? document.activeElement : null
    setSelected(stock)
    setRunning(false)
    if(plot.current && plot.current.getBoundingClientRect().bottom<100) {
      plot.current.scrollIntoView({block:'start'})
    }
  }
  const seek=(target:number)=>{setRunning(false);setStep(Math.min(Math.max(0,target),Math.max(0,steps-1)));setActive(null)}
  const focused=selected?.id ?? active
  const links={active:focused,highlight:setActive,open}
  const groups = [
    {key:'all',label:'All',count:frame?.movers.length},
    {key:'up',label:'Gainers',count:frame?.movers.filter(stock=>(stock.change ?? 0)>0).length},
    {key:'down',label:'Losers',count:frame?.movers.filter(stock=>(stock.change ?? 0)<0).length},
  ] as const
  const switchImportedMode=(next:typeof mode)=>{
    setMode(next);if(!day && selectedDay) setDay(selectedDay);setSelected(null);setActive(null);setStep(null);setSector('');setDirection('all');setRunning(false);changePage(1)
  }
  const filtersActive=Boolean(query || segment || movement || sector || exchange)
  const clearFilters=()=>{
    setQuery('');setSegment('');setMovement('');setSector('');setExchange('')
    setSelected(null);setActive(null);setStep(null);setRunning(false);changePage(1)
  }
  return <>
    <div className="page-heading compact market-heading"><div><h1>Market Overview</h1><p>Price performance across NSE and BSE listings.</p></div>
      <span className={'dataset-badge '+(demo?'demo':'')}>{demo?'Demo Replay':dailyChart?(manifest.data?.steps?'Official EOD':'Official EOD · No intraday data'):'Imported Intraday'}</span>{!demo && coverage.data?.status==='Partial' && <span className="dataset-badge">Partial listing coverage</span>}</div>
    <section className={'panel market-hero'+(expanded?' market-expanded':'')+(selected?' has-selection':'')} aria-label="Linked market waterfall">
      <div className="market-toolbar">
        <div><h2>Market waterfall</h2><p>{replay?(demo?'Session open to the latest completed bar':'Official previous close to the latest completed bar'):'Observed daily closes · Ranked by selected-day return'}</p></div>
        <label>Trade date <select aria-label="Waterfall trade date" value={day || dates[0] || ''} onChange={event=>{
          setDay(event.target.value);setSector('');setStep(null);setPage(1);setRunning(false);setActive(null);setSelected(null)
        }}>{dates.length?dates.map(value=><option key={value} value={value}>{dayFormat.format(new Date(value))}</option>):<option value="">No sessions</option>}</select></label>
        {replay && <label>Sector <select aria-label="Waterfall sector" value={sector} onChange={event=>{
          setSector(event.target.value);setActive(null);setSelected(null);setPage(1)
        }}><option value="">All sectors</option>{sectors.map(value=><option key={value}>{value}</option>)}</select></label>}
        <label>Exchange <select aria-label="Waterfall exchange" value={exchange} onChange={event=>{
          setExchange(event.target.value);setActive(null);setSelected(null);setPage(1);if(!demo){setStep(null);setRunning(false)}
        }}><option value="">All exchanges</option><option>NSE</option><option>BSE</option></select></label>
        {replay && <label>Movers <select aria-label="Market density" value={density} onChange={event=>{setDensity(event.target.value);setActive(null)}}>
          <option value="expanded">Up to 24</option><option value="compact">Up to 10</option>
        </select></label>}
        <button className="market-expand" aria-label={expanded?'Exit expanded market board':'Expand market board'} onClick={()=>setExpanded(!expanded)}>
          {expanded?<Minimize2 size={16}/>:<Maximize2 size={16}/>}
        </button>
      </div>
      {!demo && <div className="market-page-controls">
        <div className="market-page-numbers" aria-label="Imported market view">
          <button type="button" aria-pressed={mode==='eod'} onClick={()=>switchImportedMode('eod')}>Official EOD</button>
          <button type="button" aria-pressed={mode==='intraday'} disabled={!manifest.data?.steps}
            onClick={()=>switchImportedMode('intraday')}>Imported Intraday</button>
        </div>
        {!manifest.data?.steps && <small>{manifest.error ?? (manifest.data?'Add timestamped bars to enable imported traces.':'Checking for intraday bars…')}</small>}
      </div>}
      {mixed && <div className="market-page-controls">
        <div className="market-page-numbers" aria-label="Intraday chart window">
          {[['full','Full session'],['0930','From 9:30 AM IST']].map(([value,label])=><button type="button" key={value}
            aria-pressed={windowStart===value} onClick={()=>{setWindowStart(value);setStep(null);setRunning(false);setActive(null)}}>{label}</button>)}
        </div>
      </div>}
      <div className="market-clock">
        {noIntraday ? <strong>Intraday data unavailable</strong> : replay ? <><button aria-label="Previous frame" disabled={!position} onClick={()=>seek(position-1)}><SkipBack size={15}/></button>
          <button aria-label={running&&position<steps-1?'Pause replay':'Play replay'} disabled={steps<2} onClick={()=>{
            if(position>=steps-1) {setStep(0);setRunning(true)} else setRunning(!running)
          }}>{running&&position<steps-1?<Pause size={16}/>:<Play size={16}/>}</button>
          <button aria-label="Next frame" disabled={!steps || position>=steps-1} onClick={()=>seek(position+1)}><SkipForward size={15}/></button>
          <input type="range" aria-label="Waterfall replay time" min={0} max={Math.max(0,steps-1)} value={position} disabled={!steps}
            onChange={event=>seek(Number(event.target.value))}/>
          <output aria-label="Waterfall clock">{frame?.clock ? clockLabel(frame.clock)+' IST' : '— IST'}</output></>
        : <><span className="session-marker"/> <strong>End-of-day snapshot</strong><span>Daily history through the selected date</span><button className="market-demo-link" onClick={openDemo}>Open Demo Replay</button></>}
      </div>
      <div className="market-isolation" aria-label="Mover direction">
        {groups.map(group=><button type="button" key={group.key} className={'direction-'+group.key} aria-pressed={direction===group.key}
          onClick={()=>{setDirection(group.key);setActive(null);setSelected(null)}}>
          {group.label}<span>{group.count ?? '—'}</span>
        </button>)}
      </div>
      <div ref={plot} className="market-plot">
        {visualFrame && (dailyChart || demo || visualFrame.steps>0) ? <><Traces frame={visualFrame} daily={dailyChart} mixed={mixed && !dailyChart} {...links}/>
          <Ranks stocks={visualFrame.movers} followFocus={!demo} showWindow={mixed && !dailyChart} {...links}/>
          <TraceConnectors plot={plot} stocks={visualFrame.movers} active={focused} selected={selected?.id ?? null}/>
        </> : <p className="market-loading" role={result.error || dailyFrame.error?'alert':'status'}>{(result.error ?? dailyFrame.error) ?? (frame?'No intraday data for the selected date and exchange.':'Loading market frame…')}</p>}
    {selected && <section className={'panel research-card selected-stock market-inspector '+(returnValue==null ? '' : returnValue<0?'inspector-down':'inspector-up')} aria-label="Selected stock candles">
      <div className="compact"><div><h2>{selected.symbol} <span className={'venue '+selected.exchange.toLowerCase()}>{selected.exchange}</span></h2>
      <p>{selected.company} {dailyChart && selectedDay ? '· '+dayFormat.format(new Date(selectedDay))+' · Daily' : frame?.clock ? '· Through '+clockLabel(frame.clock)+' IST' : ''}</p></div>
      <div className="selected-actions"><button className="research-button secondary" onClick={()=>compare(selected,selectedDay)}>Listing Compare <ArrowUpRight size={13}/></button>
      <button className="row-action" aria-label="Close stock detail" onClick={dismiss}><X size={16}/></button></div></div>
      {mixed && !dailyChart && selectedQuote?.window_stats && <p className="window-prices">
        Start {price.format(selectedQuote.window_stats.start_price)} · {exactClock(selectedQuote.window_stats.start_time)}
        {' · '}Visible high {price.format(selectedQuote.window_stats.high)} · Visible low {price.format(selectedQuote.window_stats.low)}
      </p>}
      {currentBar && <dl className="inspector-values" aria-label={replay?'Latest replay stats':'Daily stock stats'}>
        <div><dt>Open</dt><dd>{price.format(displayOpen ?? currentBar.open)}</dd></div>
        <div><dt>High</dt><dd>{price.format(displayHigh ?? currentBar.high)}</dd></div>
        <div><dt>Low</dt><dd>{price.format(displayLow ?? currentBar.low)}</dd></div>
        <div><dt>Close</dt><dd>{price.format(currentBar.close)}</dd></div>
        <div><dt>{replay?'Replay return':'Daily return'}</dt><dd className="inspector-return">{returnValue==null?'—':signed(returnValue)+'%'}</dd></div>
        <div><dt>{replay?'Volume so far':'Volume'}</dt><dd>{integer.format(volume==null ? currentBar.volume : BigInt(volume))}</dd></div>
      </dl>}
      {dailyChart && bars?.length===1 && currentBar
        ? <DayRange bar={currentBar} previousClose={history.data?.previous_close ?? null}/>
        : dailyChart && bars?.length===1 ? <p>No quotation for the selected date. Only one earlier daily candle is imported.</p>
        : bars?.length ? <><p className="market-candle-label">{dailyChart?'Daily candles and volume':'Intraday candles and volume'}</p>
            <Candles bars={bars} marketPopup={!demo}/></>
        : <p>{(dailyChart ? history.error : replayDetail.error) ?? (bars ? 'No bars for this listing at the selected time.' : 'Loading bars…')}</p>}
    </section>}
      </div>
      <div className="market-foot"><span>{demo?'Synthetic intraday fixtures · IST':replay?`${integer.format(frame?.stocks_with_bars ?? 0)} listings with completed bars · IST`:'Imported quotes only · Staged files excluded'}</span>
        <span>{visualFrame?.movers.length ?? 0} movers · Hover to trace · Select for stats</span></div>
    </section>
    <section className="panel directory market-directory">
      <div className="panel-title"><div><h2>All Stocks</h2><p>{demo?'Quotes through the selected replay time.':'Listings and official daily quotes for the selected date.'}</p></div></div>
      <div className={demo?"filters":"filters market-stock-filters"}><label className="search"><Search size={17}/><input aria-label="Search market stocks" value={query} placeholder="Search company, symbol or ISIN"
        onChange={event=>{setQuery(event.target.value);changePage(1)}}/></label>
        {!demo && <>
          <label className="market-filter">Segment <span className="market-filter-select"><select className={segment?"has-value":""} aria-label="Stock segment" value={segment} onChange={event=>{setSegment(event.target.value);changePage(1)}}>
            <option value="">All segments</option><option>Mainboard</option><option>SME</option>
          </select><ChevronDown size={14} aria-hidden="true"/></span></label>
          <label className="market-filter">Movement <span className="market-filter-select"><select className={movement?"has-value":""} aria-label="Stock movement" value={movement} onChange={event=>{setMovement(event.target.value);changePage(1)}}>
            <option value="">All movements</option><option value="gainers">Gainers</option><option value="losers">Losers</option><option value="flat">Flat</option>
          </select><ChevronDown size={14} aria-hidden="true"/></span></label>
          {sectors.length>0 && <label className="market-filter">Sector <span className="market-filter-select"><select className={sector?"has-value":""} aria-label="Stock sector" value={sector} onChange={event=>{setSector(event.target.value);changePage(1)}}>
            <option value="">All sectors</option>{sectors.map(value=><option key={value}>{value}</option>)}
          </select><ChevronDown size={14} aria-hidden="true"/></span></label>}
          <div className="market-size-controls"><form onSubmit={event=>{event.preventDefault();applySize(sizeInput)}}>
            <label>Stocks per page <input aria-label="Stocks per page" inputMode="numeric" size={3} value={sizeInput} onChange={event=>setSizeInput(event.target.value)}/></label>
          </form>
          {[25,50,100].map(size=><button type="button" className="market-compact-button" key={size} aria-pressed={pageSize===size} onClick={()=>applySize(String(size))}>{size}</button>)}</div>
          {filtersActive && <button type="button" className="market-compact-button" onClick={clearFilters}>Clear filters</button>}
        </>}
      </div>
      <div className="scroll"><table><thead><tr>{columns.map(([key,title])=><th key={key} aria-sort={sort===key?(descending?'descending':'ascending'):'none'}>
        <button className="sort-button" onClick={()=>{setSort(key);setDescending(sort===key?!descending:['close','change','volume'].includes(key));setPage(1)}}>{title}<ArrowDownUp size={12}/></button></th>)}
        <th><span className="sr-only">Compare</span></th></tr></thead>
        {directory?.items.map((stock,index,items)=>{
          if(!demo && stock.isin && items[index-1]?.isin===stock.isin) return null
          const group=!demo && stock.isin && items[index+1]?.isin===stock.isin ? [stock,items[index+1]] : [stock]
          return <tbody key={stock.id}>{group.map((stock,venueIndex)=><tr key={stock.id}>
          <td><button className="company-link" onClick={()=>open(stock)}>{stock.company}</button>{group.length>1 && venueIndex===0 && <small className="coverage-basis">{stock.isin} · Dual listed</small>}</td><td className="mono">{stock.symbol}</td>
          <td><span className={'venue '+stock.exchange.toLowerCase()}>{stock.exchange}</span></td><td>{stock.segment}</td>
          <td>{stock.close==null ? (demo?'Awaiting bars':'No quote') : price.format(stock.close)}</td>
          <td className={(stock.change ?? 0)>0 ? 'good' : (stock.change ?? 0)<0 ? 'negative' : 'muted'}>{stock.change==null?'—':signed(stock.change)+'%'}</td>
          <td>{stock.volume==null?'—':integer.format(BigInt(stock.volume))}</td>
          <td><button className="row-action" aria-label={'Compare '+stock.symbol+' '+stock.exchange} onClick={()=>compare(stock,directory?.day ?? null)}><ArrowUpRight size={15}/></button></td>
        </tr>)}</tbody>})}</table></div>
      {!directory?.items.length && <p className="empty">{imported.error ?? (directory?'No listings match this selection.':'Loading listings…')}</p>}
      {paginationError && <p role="alert" className="empty">{paginationError}</p>}
      {demo ? <div className="pager"><span>{integer.format(frame?.total ?? 0)} listings · Page {page}</span><div>
        <button aria-label="Previous market page" disabled={page===1} onClick={()=>setPage(page-1)}><ChevronLeft size={16}/></button>
        <button aria-label="Next market page" disabled={!frame || frame.total<=page*12} onClick={()=>setPage(page+1)}><ChevronRight size={16}/></button>
      </div></div> : <div className="pager market-table-pager"><span>{total
        ? `Showing ${integer.format((page-1)*(demo?12:pageSize)+1)}–${integer.format(Math.min(page*(demo?12:pageSize),total))} of ${integer.format(total)} · Page ${page} of ${pageCount}`
        : '0 results'}{!demo && directory && ` · ${integer.format(imported.data?.listing_total ?? directory.total)} exchange listings`}</span>
        <nav aria-label="Market board pages" className="market-page-numbers">
          <button aria-label="Previous market page" disabled={page===1} onClick={()=>changePage(page-1)}><ChevronLeft size={16}/></button>
          {pageNumbers.map((number,index)=><span key={number}>
            {index>0 && number-pageNumbers[index-1]>1 && <span aria-hidden="true">…</span>}
            <button aria-label={'Page '+number} aria-current={number===page?'page':undefined} onClick={()=>changePage(number)}>{number}</button>
          </span>)}
          <button aria-label="Next market page" disabled={!directory || page>=pageCount} onClick={()=>changePage(page+1)}><ChevronRight size={16}/></button>
        </nav>
        {!demo && <form onSubmit={event=>{
          event.preventDefault();const target=Number(jumpInput)
          if(!/^\d+$/.test(jumpInput.trim()) || target<1 || target>pageCount) {
            setPaginationError(`Enter a page from 1 to ${pageCount}.`);return
          }
          changePage(target)
        }}><label>Jump to page <input aria-label="Jump to page" inputMode="numeric" size={4} value={jumpInput} onChange={event=>setJumpInput(event.target.value)}/></label>
          <button type="submit" disabled={!total || !jumpInput.trim()}>Go</button></form>}
      </div>}
    </section>
  </>
}
