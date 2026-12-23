import { useState } from 'react'
import { ArrowDownUp, ArrowUpRight, ChevronLeft, ChevronRight, Search } from 'lucide-react'
import { type ListingCoverage, useApi, type Dataset } from './api'

export type Stock = {id:number; company:string; symbol:string; key:string; isin:string|null; exchange:string; segment:string;
  status:string; sector?:string|null; quote_day?:string|null; close:number|null; change:number|null; volume:string|null}
type Data = {days:string[]; day:string|null; exchanges_with_imports:string[]; metrics:{listings:number; matched:number;
  compared:number; up:number; down:number; flat:number; volume:string}; gainers:Stock[]; losers:Stock[]; items:Stock[]; total:number; group_total:number}
const number = new Intl.NumberFormat('en-IN')
const money = new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',minimumFractionDigits:2})
const change = (value:number|null) => value == null ? '—' : (value>0 ? '+' : '')+value.toFixed(2)+'%'
const color = (value:number|null) => value == null ? 'muted' : value>0 ? 'good' : value<0 ? 'negative' : 'muted'
const qty = (value:string|null) => value == null ? '—' : number.format(BigInt(value))
const dates = new Intl.DateTimeFormat('en-IN',{dateStyle:'medium',timeZone:'UTC'})
const headings = [['company','Company'],['symbol','Symbol'],['exchange','Exchange'],['sector','Sector'],
  ['close','Close'],['change','Change'],['volume','Volume']] as const

export function Dashboard({dataset, detail, compare}: {dataset:Dataset; detail:(stock:Stock)=>void; compare:(stock:Stock, day:string|null)=>void}) {
  const [day,setDay]=useState('')
  const [exchange,setExchange]=useState('')
  const [search,setSearch]=useState('')
  const [sort,setSort]=useState('company')
  const [descending,setDescending]=useState(false)
  const [page,setPage]=useState(1)
  const params=new URLSearchParams({q:search,sort,descending:String(descending),page:String(page),latest_prices:'true',group_isin:'true'})
  if(day) params.set('day',day)
  if(exchange) params.set('exchange',exchange)
  const {data,error}=useApi<Data>('/api/dashboard?'+params,dataset)
  const coverage=useApi<ListingCoverage>('/api/listing-coverage',dataset)
  const catalog=useApi<Data>('/api/dashboard?size=1',dataset)
  const days=catalog.data?.days ?? []
  const metric=data?.metrics
  const universe=exchange || 'NSE + BSE'
  return <>
    <div className="page-heading compact"><div><h1>Home</h1><p>Explore Indian equities and track your own investments.</p></div>
      <div className="home-actions"><span className={'dataset-badge '+(dataset==='demo'?'demo':'')}>{dataset==='real'?'Official EOD':'Demo'}</span>{dataset==='real' && coverage.data && <span className="dataset-badge">{coverage.data.status} listing coverage</span>}<button className="research-button" onClick={()=>document.getElementById('all-stocks')?.scrollIntoView()}>Browse All Stocks</button></div></div>
    <div className="panel research-card dashboard-controls">
      <label>Trade date <select aria-label="Dashboard trading date" value={day || days[0] || ''} onChange={event=>{setDay(event.target.value);setPage(1)}}>
        {days.length?days.map(date=><option key={date} value={date}>{dates.format(new Date(date))}</option>):<option value="">No daily imports</option>}</select></label>
      <label>Exchange <select aria-label="Dashboard exchange" value={exchange} onChange={event=>{setExchange(event.target.value);setPage(1)}}>
        <option value="">All exchanges</option><option>NSE</option><option>BSE</option></select></label>
      <small>Universe: {universe}{data?.exchanges_with_imports.length ? ' · Imported quotes: '+data.exchanges_with_imports.join(', ') : ''}</small>
    </div>
    {error && <p role="alert">{error}</p>}
    <div className="stats dashboard-stats">
      <div className="stat"><span>Imported listings</span><strong>{metric ? number.format(metric.listings) : '—'}</strong><small>From supplied security masters</small></div>
      <div className="stat"><span>Total volume</span><strong>{metric?.matched ? qty(metric.volume) : '—'}</strong><small>Shares in imported quotes</small></div>
      <div className="stat"><span>Matched coverage</span><strong>{metric?.listings && data?.exchanges_with_imports.length ? (metric.matched/metric.listings*100).toFixed(1)+'%' : '—'}</strong>
        <small>{metric ? number.format(metric.matched)+' of '+number.format(metric.listings)+' supplied listings' : 'Checking imports'}</small></div>
      <div className="stat"><span>Advances / declines / flat</span><strong>{metric?.compared ? <><span className="good">{number.format(metric.up)}</span> / <span className="negative">{number.format(metric.down)}</span> / {number.format(metric.flat)}</> : '—'}</strong><small>{metric ? number.format(metric.compared) : '—'} comparable listings</small></div>
    </div>
    <div className="comparison-grid dashboard-middle">
      <section className="panel research-card"><h2>Top movers</h2>
        <div className="movers-grid">{[ ['Gainers',data?.gainers],['Losers',data?.losers] ].map(([name,items])=><div key={name as string}>
          <h3>{name as string}</h3>
          {Array.isArray(items) && items.length ? items.map((stock:Stock)=><button className="mover-row" key={stock.id} onClick={()=>detail(stock)}>
            <span>{stock.symbol} <small>{stock.exchange}</small></span><span className={color(stock.change)}>{change(stock.change)}</span>
          </button>) : <p>No comparable {String(name).toLowerCase()}.</p>}
        </div>)}</div>
      </section>
      <section className="panel research-card"><h2>Market breadth</h2>
        {metric?.compared ? <><div className="breadth-bar" role="img" aria-label={metric.up+' advancing, '+metric.down+' declining, '+metric.flat+' unchanged'}>
          <i style={{flex:metric.up}}/><i style={{flex:metric.down}}/><i style={{flex:metric.flat}}/>
        </div><p><span className="good">{number.format(metric.up)} advancing</span> · <span className="negative">{number.format(metric.down)} declining</span> · {number.format(metric.flat)} unchanged</p></>
        : <p>No imported quotes with a comparable previous close in this selection.</p>}
        <p>Change is (close ÷ previous close − 1) × 100. {dataset==='real'?'Previous close comes from the matching source row.':'Demo uses the previous imported session.'} Zero-volume rows and missing reference prices are excluded.</p>
      </section>
    </div>
    <section className="panel directory" id="all-stocks">
      <div className="panel-title"><div><h2>All Stocks</h2><p>Latest imported listings, grouped by ISIN. Each exchange shows its own close on or before the selected date. Daily change describes the stock’s price movement. Your profit and loss is shown in My Portfolio.</p></div></div>
      <div className="filters"><label className="search"><Search size={17}/><input aria-label="Search stocks" placeholder="Search company, symbol, or ISIN…" value={search}
        onChange={event=>{setSearch(event.target.value);setPage(1)}}/></label></div>
      <div className="scroll"><table><thead><tr>{headings.map(([key,title])=><th key={key} aria-sort={sort===key?(descending?'descending':'ascending'):'none'}>
        <button disabled={key==='sector'} className="sort-button" onClick={()=>{setDescending(sort===key?!descending:['close','volume','change'].includes(key));setSort(key);setPage(1)}}>{title}{key!=='sector' && <ArrowDownUp size={12}/>}</button>
      </th>)}<th><span className="sr-only">Compare</span></th></tr></thead>
        {data?.items.map((row,index,rows)=> {
          const peer = (offset:number) => !!row.isin && rows[offset]?.isin===row.isin
          if(peer(index-1)) return null
          const listings=peer(index+1)?[row,rows[index+1]]:[row]
          return <tbody key={row.id}>{listings.map((row,venueIndex)=><tr key={row.id}>
          <td><button className="company-link" onClick={()=>detail(row)}>{row.company}</button>{venueIndex===0 && listings.length>1 && <small className="coverage-basis">{row.isin} · Dual listed</small>}</td><td className="mono">{row.symbol}</td><td><span className={'venue '+row.exchange.toLowerCase()}>{row.exchange}</span></td>
          <td>{row.sector ?? <span className="muted">Unavailable</span>}</td><td>{row.close==null ? <span className="muted">{row.status==='missing'?'No quote for date':'No quote imported'}</span> : money.format(row.close)}
            {row.quote_day && <small className="coverage-basis">{dates.format(new Date(row.quote_day))}{row.status==='older_quote'?' · Earlier quote':''}</small>}
            {row.status==='no_trade' && <small className="coverage-basis">No trade</small>}</td>
          <td className={color(row.change)}>{change(row.change)}</td><td>{qty(row.volume)}</td>
          <td><button className="row-action" aria-label={'Compare '+row.company+' '+row.exchange} onClick={()=>compare(row,row.quote_day ?? data?.day ?? null)}><ArrowUpRight size={16}/></button></td>
        </tr>)}</tbody>
        })}</table></div>
      {!data?.items.length && <div className="empty">{data?'No listings match this selection.':'Loading stocks…'}</div>}
      <div className="pager"><span>{number.format(data?.total ?? 0)} listings · {number.format(data?.group_total ?? 0)} securities · Page {page}</span><div>
        <button aria-label="Previous stock page" disabled={page===1} onClick={()=>setPage(page-1)}><ChevronLeft size={16}/></button>
        <button aria-label="Next stock page" disabled={!data || page*15>=data.group_total} onClick={()=>setPage(page+1)}><ChevronRight size={16}/></button>
      </div></div>
    </section>
  </>
}
