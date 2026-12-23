import { useState } from 'react'
import { useApi, type Dataset } from './api'
import { cash, localPost, pct, tone, useLocal, type StockLink } from './local'

type ResearchRow = StockLink & {sector:string|null; close:number|null; quote_day:string|null; turnover:number|null;
  return_20:number|null; median_turnover:number|null; volatility:number|null; signals:string[]; why:string[]}
type ResearchData = {items:ResearchRow[]; sectors:string[]; total:number}

const fields = [
  ['min_price','Minimum close (₹)',0],
  ['max_price','Maximum close (₹)',0],
  ['min_turnover','Minimum latest turnover (₹)',0],
  ['min_return','Minimum 20-observation return (%)',-100],
] as const

function Risks({row}:{row:ResearchRow}) {
  return <>{row.signals.length ? row.signals.join(' · ') :
    row.median_turnover==null || row.volatility==null ? 'Insufficient history for risk signals' : 'No threshold flags'}</>
}

export function Research({dataset, open}: {dataset:Dataset; open:(stock:StockLink)=>void}) {
  const [filters,setFilters]=useState('')
  const [page,setPage]=useState(1)
  const [selected,setSelected]=useState<number[]>([])
  const [shortlist,save]=useLocal<StockLink[]>('atlas.shortlist.'+dataset,[])
  const catalog=useApi<ResearchData>('/api/investment/screener',dataset)
  const result=useApi<ResearchData>('/api/investment/screener?page='+page+'&'+filters,dataset)
  const comparison=useApi<ResearchData>(selected.length?'/api/investment/screener?ids='+selected.join(','):'',dataset)
  return <>
    <div className="page-heading compact"><div><h1>Investment Research</h1><p>Screen listed shares against the criteria you choose.</p></div>
      <span className={'dataset-badge '+(dataset==='demo'?'demo':'')}>{dataset==='demo'?'Demo':'Official EOD'}</span></div>
    <section className="panel research-card"><h2>Stock screener</h2>
      <form onSubmit={event=>{
        event.preventDefault()
        const params=new URLSearchParams()
        new FormData(event.currentTarget).forEach((value,key)=>{if(String(value).trim()!=='')params.set(key,String(value))})
        setPage(1);setFilters(params.toString())
      }} onReset={()=>{setFilters('');setPage(1)}}>
        <div className="swing-fields">
          <label>Search stocks<input name="q" aria-label="Screener search" placeholder="Company, symbol, or ISIN" maxLength={150}/></label>
          <label>Verified sector<select name="sector"><option value="">All sectors</option>{catalog.data?.sectors.map(sector=><option key={sector}>{sector}</option>)}</select></label>
          {fields.map(([name,label,min])=><label key={name}>{label}<input name={name} type="number" step="any" min={min}/></label>)}
        </div>
        <div className="home-actions"><button className="research-button">Apply filters</button><button className="research-button secondary" type="reset">Clear filters</button></div>
      </form>
      <p>Turnover is the latest traded close multiplied by shares traded. Historical returns and risk signals need sufficient traded observations. Results are research filters, never personal recommendations.</p>
      {result.error && <p role="alert">{result.error}</p>}
      <div className="scroll"><table><thead><tr><th>Listing</th><th>Sector</th><th>Latest close</th><th>Turnover</th><th>20-observation return</th><th>Why it matched</th><th>Actions</th></tr></thead><tbody>
      {result.data?.items.map(row=><tr key={row.id}>
        <td><button className="company-link" onClick={()=>open(row)}>{row.symbol} · {row.exchange}</button><small className="coverage-basis">{row.company}</small></td>
        <td>{row.sector??'Unavailable'}</td><td>{cash(row.close)}<small className="coverage-basis">{row.quote_day}</small></td>
        <td>{cash(row.turnover)}</td><td className={tone(row.return_20)}>{pct(row.return_20)}</td>
        <td className="why-cell">{row.why.join(' · ')}{!!row.signals.length&&<small className="coverage-basis negative">{row.signals.join(' · ')}</small>}</td><td><div className="home-actions">
          <button className="text-button" aria-pressed={selected.includes(row.id)} disabled={selected.length>=4&&!selected.includes(row.id)} onClick={()=>setSelected(selected.includes(row.id)?selected.filter(id=>id!==row.id):[...selected,row.id])}>{selected.includes(row.id)?'Remove comparison':'Compare'}</button>
          <button className="text-button" disabled={shortlist.some(item=>item.id===row.id)} onClick={()=>save([...shortlist,row])}>Save shortlist</button>
        </div></td>
      </tr>)}</tbody></table></div>
      {!result.data?.items.length && <p>{result.data?'No listings have data that matches these filters.':result.error?'':'Loading listings…'}</p>}
      <div className="pager"><span>{result.data?.total ?? 0} results · Page {page}</span><div>
        <button className="research-button secondary" disabled={page===1} onClick={()=>setPage(page-1)}>‹</button>
        <button className="research-button secondary" disabled={!result.data||page*12>=result.data.total} onClick={()=>setPage(page+1)}>›</button>
      </div></div>
    </section>
    <section className="panel research-card"><h2>Compare stocks side by side</h2>
      {!selected.length && <p>Select up to four listings from the screener.</p>}
      {comparison.error && <p role="alert">{comparison.error}</p>}
      {!!comparison.data?.items.length && <div className="comparison-grid">
        {comparison.data.items.map(row=><article className="comparison-stock" key={row.id}><h3>{row.symbol} · {row.exchange}</h3><p>{row.company} · {row.sector??'Sector unavailable'}</p>
          <dl><div><dt>Latest close</dt><dd>{cash(row.close)} {row.quote_day??''}</dd></div><div><dt>20-observation return</dt><dd>{pct(row.return_20)}</dd></div>
            <div><dt>Median 20-observation turnover</dt><dd>{cash(row.median_turnover)}</dd></div><div><dt>Daily volatility</dt><dd>{row.volatility==null?'—':row.volatility.toFixed(2)+'%'}</dd></div></dl>
          <p><Risks row={row}/></p><p>Verified fundamentals unavailable.</p>
          <button className="text-button" onClick={()=>setSelected(selected.filter(id=>id!==row.id))}>Remove {row.symbol}</button>
        </article>)}
      </div>}
    </section>
    <section className="panel research-card"><h2>My shortlist</h2>
      {shortlist.length ? <ul className="saved-stocks">{shortlist.map(stock=><li key={stock.id}><button className="company-link" onClick={()=>open(stock)}>{stock.company} · {stock.exchange}</button>
        <button className="text-button" onClick={()=>save(shortlist.filter(item=>item.id!==stock.id))}>Remove {stock.symbol}</button></li>)}</ul> : <p>Save a result to revisit it here. This list stays in your browser.</p>}
    </section>
  </>
}

type Issue = {name:string; open_date:string; close_date:string; listing_date:string|null; price_low:string; price_high:string; lot_size:number; source_url:string|null}
const ipoStates=['Upcoming','Open','Closed','Listed'] as const
function ipoStatus(issue:Issue, today:string) {
  if(issue.listing_date && issue.listing_date<=today) return 'Listed'
  if(issue.open_date>today) return 'Upcoming'
  return issue.close_date>=today?'Open':'Closed'
}

export function Ipos() {
  const [issues,save]=useLocal<Issue[]>('atlas.ipo.official-user-files',[])
  const [shown,setShown]=useState<(typeof ipoStates)[number]>('Open')
  const [notice,setNotice]=useState('')
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const dateFields=new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date())
  const today=['year','month','day'].map(part=>dateFields.find(field=>field.type===part)?.value).join('-')
  const visible=issues.filter(issue=>ipoStatus(issue,today)===shown)
  return <>
    <div className="page-heading"><h1>IPO Tracker</h1><p>Track issue dates, price bands and lot sizes from local files.</p></div>
    <section className="panel research-card"><h2>Import issue calendar</h2>
      <p>Use dates in YYYY-MM-DD. Listing date and source link can be blank. Status follows the current date in India.</p>
      <p className="ipo-headers mono">name,open_date,close_date,listing_date,price_low,price_high,lot_size,source_url</p>
      <label>Import IPO CSV <input type="file" accept=".csv,text/csv" disabled={busy} onChange={async event=>{
        const file=event.currentTarget.files?.[0];event.currentTarget.value=''
        if(!file) return
        setBusy(true);setError('');setNotice('')
        try {
          if(file.size>250_000) throw new Error('Choose an IPO CSV under 250 KB.')
          const result=await localPost<{issues:Issue[]}>('/api/investment/ipos/import','real',{csv_text:await file.text()})
          const merged=new Map([...issues,...result.issues].map(issue=>[issue.name.toLowerCase()+':'+issue.open_date,issue]))
          save([...merged.values()]);setNotice('Saved '+result.issues.length+' issue records.')
        } catch(error) {setError(error instanceof Error?error.message:'Unable to import issues.')}
        finally {setBusy(false)}
      }}/></label>
      {notice&&<p role="status">{notice}</p>}{error&&<p role="alert">{error}</p>}
      <p>Imported records are user supplied. Links must point to NSE, BSE or SEBI.</p>
    </section>
    <section className="panel research-card"><div className="home-actions ipo-tabs">{ipoStates.map(status=><button key={status} className={'research-button '+(shown===status?'':'secondary')} aria-pressed={shown===status} onClick={()=>setShown(status)}>{status} · {issues.filter(issue=>ipoStatus(issue,today)===status).length}</button>)}</div>
      {visible.length ? <div className="scroll"><table><thead><tr><th>Issue</th><th>Opens</th><th>Closes</th><th>Lists</th><th>Price band</th><th>Lot size</th><th>Source</th></tr></thead>
        <tbody>{visible.map(issue=><tr key={issue.name+issue.open_date}><td>{issue.name}</td><td>{issue.open_date}</td><td>{issue.close_date}</td><td>{issue.listing_date??'Unavailable'}</td>
          <td>{cash(issue.price_low)} – {cash(issue.price_high)}</td><td>{issue.lot_size}</td>
          <td>{issue.source_url?<a href={issue.source_url} target="_blank" rel="noreferrer">Official domain ↗</a>:'Unavailable'}</td></tr>)}</tbody></table></div>
        : <p role="status">{issues.length ? 'No '+shown.toLowerCase()+' issues in your calendar.' : 'No IPO records imported. Add a local CSV to populate the tracker.'}</p>}
    </section>
  </>
}

type Estimate = {horizon:number; estimate:number; low:number; high:number; mae:number; baseline_mae:number; tests:number}
type ForecastData = {available:boolean; observations:number; minimum:number; as_of:string|null; test_start?:string; estimates?:Estimate[]}
export function Forecast({id,dataset,heading=false}: {id:number; dataset:Dataset; heading?:boolean}) {
  const {data,error}=useApi<ForecastData>('/api/investment/forecast/'+id,dataset)
  const info=useApi<{items:StockLink[]}>('/api/investment/screener?ids='+id,dataset)
  return <>
    {heading&&<div className="page-heading"><h1>Stock Forecast</h1><p>{info.data?.items[0]?.company} {info.data?.items[0]?.exchange}</p></div>}
    <section className="panel research-card" id="forecast"><div className="compact"><h2>Forecast projection</h2>
      <span className={'dataset-badge '+(dataset==='demo'?'demo':'')}>{dataset==='demo'?'Demo':'Official EOD'}</span></div>
      {error&&<p role="alert">{error}</p>}
      {!data&&!error&&<p>Checking price history…</p>}
      {data && !data.available && <><h3>Not enough historical data</h3><p>{data.observations} imported traded observations available. The model requires {data.minimum}. {data.as_of?'Latest observation: '+data.as_of+'.':''}</p></>}
      {data?.available && <>
        <p>As of {data.as_of}. A simple exponential smoothing model gives more weight to recent prices. Holdout testing begins {data.test_start}, and each prediction uses only data available at that point.</p>
        <div className="scroll"><table><thead><tr><th>Horizon</th><th>Estimate</th><th>Empirical 80% range</th><th>Mean absolute error</th><th>Last-close baseline error</th><th>Tests</th></tr></thead>
          <tbody>{data.estimates?.map(row=><tr key={row.horizon}><td>{row.horizon} sessions</td><td>{cash(row.estimate)}</td>
            <td>{cash(row.low)} – {cash(row.high)}</td><td>{cash(row.mae)}</td><td>{cash(row.baseline_mae)}</td><td>{row.tests}</td></tr>)}</tbody></table></div>
        <p>The range is based on historical holdout errors. Future errors can differ. Horizons count imported traded observations and depend on data coverage.</p>
      </>}
    </section>
  </>
}
