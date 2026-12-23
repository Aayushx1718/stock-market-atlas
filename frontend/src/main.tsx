import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Activity, ArrowLeft, ArrowRight, ArrowUpRight, BarChart3, Building2,
  CalendarDays, ChevronDown, ChevronLeft, ChevronRight, Compass, Database, GitCompareArrows, LineChart, Play, FlaskConical, LayoutDashboard,
  Layers3, Search, ShieldCheck, Home, Wallet, Bookmark, SlidersHorizontal,
} from 'lucide-react'
import './style.css'

import { useApi, type Dataset, type ListingCoverage } from './api'
import { Dashboard } from './dashboard'
import { SectorMap, StockDetail, Replay, Swing } from './research'
import { MarketOverview } from './market'
import { MarketStatus } from './market-status'
import { Portfolio, Watchlist } from './personal'
import { Forecast, Ipos, Research } from './investment'
type View = 'portfolio' | 'watchlist' | 'research' | 'ipos' | 'forecast' | 'sector' | 'dashboard' | 'explorer' | 'compare' | 'coverage' | 'overview' | 'detail' | 'replay' | 'swing'
type Listing = {id: number; exchange: string; key: string; isin: string | null; company: string; symbol: string; segment: string; status: string}
type Summary = {day: string | null; comparison_day:string|null; listings: number; nse: number; bse: number; dual: number; sme: number}
type Source = {file: string; imported_at: string}
type Quote = Source & {close: string; volume: string; open: string; high: string; low: string}
type Evidence = {exchange:string; key?:string; status:'imported'|'source'; quote:Omit<Quote,'imported_at'> & {imported_at?:string}}
type Comparison = {evidence:Evidence[]; ready: boolean; day: string; listing: Listing; venues: {exchange: string; listing: Listing | null; quote: Quote | null; reason: string | null}[]}
type Coverage = {day: string; exchange: string; expected: number; matched: number; missing: number; rejected: number; master: Source & {effective_day:string|null}}
type Page<T> = {total: number; items: T[]; day?: string | null}

const dates = new Intl.DateTimeFormat('en-IN', {day:'2-digit', month:'short', year:'numeric', timeZone:'UTC'})
const numbers = new Intl.NumberFormat('en-IN')
const dateLabel = (day?: string | null) => day ? dates.format(new Date(day)) : 'No trade date'
const money = (value: string) => {
  const [whole, fraction = ''] = value.split('.')
  return '₹' + numbers.format(BigInt(whole)) + '.' + fraction.padEnd(2, '0')
}
const navigation = [
  {view:"dashboard", label:"Home", icon:Home},
  {view:"portfolio", label:"My Portfolio", icon:Wallet},
  {view:"watchlist", label:"Watchlist", icon:Bookmark},
  {view:"research", label:"Investment Research", icon:SlidersHorizontal},
  {view:"ipos", label:"IPO Tracker", icon:CalendarDays},
  {view:"overview", label:"Market View", icon:LayoutDashboard},
  {view:'explorer', label:'Equity Explorer', icon:Compass},
  {view:'compare', label:'Listing Compare', icon:GitCompareArrows},
  {view:'coverage', label:'Data Coverage', icon:BarChart3},
  {view:'sector', label:'Sector Map', icon:Layers3},
  {view:'detail', label:'Stock Detail', icon:LineChart},
  {view:'replay', label:'Session Replay', icon:Play},
  {view:'swing', label:'Swing Lab', icon:FlaskConical},
] as const


function Select({label, value, change, options}: {label:string; value:string; change:(value:string)=>void; options:[string,string][]}) {
  return <label className="select"><select aria-label={label} value={value} onChange={event=>change(event.target.value)}>
    {options.map(([id,name])=><option key={id} value={id}>{name}</option>)}
  </select><ChevronDown size={14}/></label>
}

function Venue({exchange}: {exchange:string}) {
  return <span className={'venue '+exchange.toLowerCase()}>{exchange}</span>
}

function Pager({page, setPage, size, total}: {page:number; setPage:(page:number)=>void; size:number; total:number}) {
  return <div className="pager"><span>{total ? (page-1)*size+1 : 0}–{Math.min(page*size,total)} of {numbers.format(total)} results</span>
    <div><button aria-label="Previous page" disabled={page===1} onClick={()=>setPage(page-1)}><ChevronLeft size={16}/></button>
    <button aria-label="Next page" disabled={page*size>=total} onClick={()=>setPage(page+1)}><ChevronRight size={16}/></button></div></div>
}

function Explorer({dataset, summary, choose, detail}: {dataset:Dataset; summary?:Summary; choose:(listing:Listing)=>void; detail:(listing:Listing)=>void}) {
  const [q,setQ]=useState('')
  const [exchange,setExchange]=useState('')
  const [segment,setSegment]=useState('')
  const [status,setStatus]=useState('')
  const [nifty,setNifty]=useState(false)
  const [page,setPage]=useState(1)
  const params = new URLSearchParams({q,page:String(page)})
  if (exchange) params.set('exchange',exchange)
  if (segment) params.set('segment',segment)
  if (status) params.set('status',status)
  if (nifty) params.set('nifty_only','true')
  const {data,error}=useApi<Page<Listing>>('/api/listings?'+params,dataset)
  const stats = [
    {label:'Exchange listings', value:summary?.listings, note:summary ? summary.nse+' NSE · '+summary.bse+' BSE' : 'Across both exchanges', icon:Building2},
    {label:'Dual-listed equities', value:summary?.dual, note:'Linked by ISIN', icon:GitCompareArrows},
    {label:'SME listings', value:summary?.sme, note:'Across NSE and BSE', icon:Layers3},
    {label:'Latest trade date', value:summary?.day ? dateLabel(summary.day) : undefined, note:'Daily equity files', icon:CalendarDays},
  ]
  const update = (setter:(value:string)=>void) => (value:string) => { setter(value); setPage(1) }
  return <>
    <div className="hero">
      <div className="hero-content"><div className="eyebrow"><span/> EQUITY DIRECTORY</div>
      <h1>Equity Explorer</h1><p>Search NSE and BSE listings and compare daily trading data<br className="desktop"/> across exchanges.</p></div>
      <div className="hero-art" aria-hidden="true">
        <div className="chart-grid"></div>
        <div className="candles">{[29,48,36,57,43,64,54,77,69,92,82,107,97,124,112,140,126,153].map((level,index)=>
          <i key={index} style={{'--level':level+'px','--body':(14+index%4*5)+'px','--fade':.22+index*.036} as React.CSSProperties}/>)}</div>
        <div className="art-tags"><span>NSE</span><span>BSE</span></div>
      </div>
    </div>
    <div className="stats">{stats.map(({label,value,note,icon:Icon})=><article key={label} className="stat">
      <div className="stat-top"><span>{label}</span><div className="stat-icon"><Icon size={17}/></div></div>
      <strong>{typeof value==='number' ? numbers.format(value) : value ?? '—'}</strong><small>{note}</small>
    </article>)}</div>
    <section className="panel directory">
      <div className="panel-title"><div><h2>Equity listings</h2><p>One row per exchange listing.</p></div>
        {summary?.day && <span className="asof"><CalendarDays size={14}/> As of {dateLabel(summary.day)}</span>}</div>
      <div className="filters">
        <label className="search"><Search size={17}/><input aria-label="Search equities" value={q} onChange={event=>update(setQ)(event.target.value)} placeholder="Search company, symbol, or ISIN…" /></label>
        <Select label="Exchange" value={exchange} change={update(setExchange)} options={[[ '', 'All exchanges'],['NSE','NSE'],['BSE','BSE']]}/>
        <Select label="Segment" value={segment} change={update(setSegment)} options={[[ '', 'All segments'],['Mainboard','Mainboard'],['SME','SME']]}/>
        <Select label="Data status" value={status} change={update(setStatus)} options={[[ '', 'All statuses'],['matched','Matched'],['missing','Missing'],['not_imported','Not imported'],['no_trade','No trade'],['stale','Stale']]}/>
        <label className="nifty-filter"><input type="checkbox" checked={nifty} onChange={event=>{setNifty(event.target.checked);setPage(1)}}/> Nifty 50</label>
        {(q || exchange || segment || status || nifty) && <button className="text-button" onClick={()=>{setQ(''); setExchange(''); setSegment(''); setStatus(''); setNifty(false); setPage(1)}}>Clear</button>}
      </div>
      <div className="scroll"><table><thead><tr><th>Company</th><th>Symbol / Code</th><th>ISIN</th><th>Exchange</th><th>Segment</th><th>Data status</th><th><span className="sr-only">Compare</span></th></tr></thead>
        <tbody>{data?.items.map((item)=><tr key={item.id}>
          <td><div className="company"><span className={'initial color-'+(item.company.charCodeAt(0)%5)}>{item.company.split(' ').slice(0,2).map(word=>word[0]).join('')}</span><button className="company-link" onClick={()=>detail(item)}>{item.company}</button></div></td>
          <td className="mono">{item.exchange==='BSE' ? item.key : item.symbol}</td><td className="mono muted">{item.isin ?? '—'}</td>
          <td><Venue exchange={item.exchange}/></td><td><span className="segment">{item.segment}</span></td>
          <td><span className={'status '+item.status}><i/>{({matched:'Matched', missing:'Missing', not_imported:'Not imported', no_trade:'No trade', stale:'Stale'} as Record<string,string>)[item.status]}</span></td>
          <td><button className="row-action" aria-label={'Compare '+item.company+' '+item.exchange} onClick={()=>choose(item)}><ArrowUpRight size={17}/></button></td>
        </tr>)}</tbody></table></div>
        {(!data || data.items.length===0) && <div className="empty" role={error ? 'alert' : 'status'}>{error ?? (!data ? 'Loading listings…' : dataset==='real' && !q ? 'No matching listings. Check filters and whether the required exchange or classification file has been imported.' : 'No listings match these filters.')}</div>}
        <Pager page={page} setPage={setPage} total={data?.total ?? 0} size={8}/>
    </section>
  </>
}

function Compare({dataset, picked, setPicked, latest, back}: {dataset:Dataset; picked:Listing|null; setPicked:(listing:Listing)=>void; latest?:string|null; back:()=>void}) {
  const [q,setQ]=useState('')
  const [day,setDay]=useState('')
  const effectiveDay = day || latest || ''
  const options=useApi<Page<Listing>>(q.trim() ? '/api/listings?size=8&q='+encodeURIComponent(q) : '',dataset)
  const result=useApi<Comparison>(picked && effectiveDay ? '/api/compare/'+picked.id+'?day='+effectiveDay : '',dataset)
  return <>
    <div className="page-heading"><button className="text-button back" onClick={back}><ArrowLeft size={15}/> Equity Explorer</button><h1>Listing Compare</h1><p>Compare same-date quotes and their sources across exchanges.</p></div>
    <section className="panel compare-controls">
      <div className="control"><span>Equity</span><label className="search"><Search size={17}/><input aria-label="Find equity" placeholder={picked?.company ?? 'Search by company, symbol, or ISIN'} value={q} onChange={event=>setQ(event.target.value)}/></label>
        {q.trim() && <div className="suggestions">{options.data?.items.map(item=><button key={item.id} onClick={()=>{setPicked(item);setQ('')}}>{item.company} <Venue exchange={item.exchange}/></button>)}
          {!options.data?.items.length && <span>{options.error ?? (options.data ? 'No listings found' : 'Searching…')}</span>}</div>}
      </div>
      <label className="control"><span>Trade date</span><input type="date" aria-label="Trade date" value={effectiveDay} onChange={event=>setDay(event.target.value)}/></label>
    </section>
    {result.error && <section className="panel empty" role="alert">{result.error}</section>}
    {!result.data && !result.error && <section className="panel empty">{!picked ? 'Select an equity to compare its exchange listings.' : !effectiveDay ? 'Comparison is pending. Import both official bhavcopies for the same trading date.' : 'Loading comparison…'}</section>}
    {result.data && <>
      <div className="comparison-title"><div><h2>{result.data.listing.company}</h2><p className="mono">{result.data.listing.isin ?? 'ISIN unavailable'}</p></div><span className="asof"><CalendarDays size={14}/>{dateLabel(result.data.day)}</span></div>
      {dataset==='real' && !result.data.ready && <div className="panel research-card" role="status"><p>Database comparison is pending. Source-file quotes are shown separately from imported quotes and excluded from coverage.</p></div>}
      {result.data.ready && <p className="comparison-difference">NSE minus BSE close: <strong>{result.data.venues[0].quote && result.data.venues[1].quote &&
        new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:8}).format(Number(result.data.venues[0].quote.close)-Number(result.data.venues[1].quote.close))}</strong></p>}
      <div className="comparison-grid">{result.data.venues.map(({exchange,listing,quote:imported,reason})=>{
        const evidence=result.data?.evidence.find(item=>item.exchange===exchange)
        const quote=imported ?? evidence?.quote
        return <article className="panel quote-card" key={exchange}>
        <div className="quote-title"><Venue exchange={exchange}/><span className="mono">{listing?.key ?? evidence?.key ?? '—'}</span></div>
        <dl className="quote-values"><div><dt>Close</dt><dd>{quote ? money(quote.close) : '—'}</dd></div>
          <div><dt>Volume</dt><dd>{quote ? numbers.format(BigInt(quote.volume)) : '—'}</dd></div></dl>
        {quote ? <><dl className="ohl"><div><dt>Open</dt><dd>{money(quote.open)}</dd></div><div><dt>High</dt><dd>{money(quote.high)}</dd></div><div><dt>Low</dt><dd>{money(quote.low)}</dd></div></dl>
          <dl className="provenance"><div><dt>Source file</dt><dd>{quote.file}</dd></div><div><dt>Provenance</dt><dd>{evidence?.status==='source' ? 'Verified from source file' : 'Imported at '+quote.imported_at}</dd></div></dl></> : <p className="missing-note">{reason ?? 'A traded quote is available. The other exchange quote is pending.'}</p>}
      </article>})}</div>
    </>}
  </>
}

type ImportEntry = Source & {exchange:string; kind:string; day:string|null; downloaded_on:string|null; time_zone:string|null; accepted:number; rejected:number}
type ImportReport = {staged:{exchange:string; day:string; file:string; rows:number}[]; pending:string[]; items:ImportEntry[]; rejection_reasons:{exchange:string; day:string; reason:string; count:number; category:string}[]}
function CoverageView({dataset}: {dataset:Dataset}) {
  const [exchange,setExchange]=useState('')
  const [page,setPage]=useState(1)
  const [listingDay,setListingDay]=useState('')
  const catalog=useApi<{days:string[]}>('/api/dashboard?size=1',dataset)
  const release=useApi<ListingCoverage>('/api/listing-coverage'+(listingDay?'?day='+listingDay:''),dataset)
  const sessions=useApi<{rows:{day:string;exchange:string;scheduled:string;daily_quotes:number;intraday_listings:number}[]}>('/api/research/session-coverage',dataset)
  const audit=useApi<ImportReport>('/api/imports',dataset)
  const {data,error}=useApi<Page<Coverage>>('/api/coverage?'+new URLSearchParams(exchange ? {exchange,page:String(page)} : {page:String(page)}),dataset)
  return <>
    <div className="page-heading"><div className="eyebrow"><span/> IMPORT AUDIT</div><h1>Data Coverage</h1><p>Track daily quote completeness against each exchange’s security master.</p></div>
    <section className="panel directory">
      <div className="panel-title"><div><h2>Listing master coverage{release.data && ' · '+release.data.status}</h2>
        <p>Latest imported listing snapshots. Price counts use the selected trade date.</p></div>
        <Select label="Listing coverage trade date" value={listingDay || catalog.data?.days[0] || ''} change={setListingDay}
          options={catalog.data?.days.length ? catalog.data.days.map(day=>[day,dateLabel(day)]) : [['','No daily imports']]}/>
      </div>
      {release.error && <p role="alert">{release.error}</p>}
      {!release.data && !release.error && <div className="empty">Checking listing masters…</div>}
      {release.data && <div className="scroll"><table>
        <thead><tr><th>Exchange</th><th>Segment</th><th>Master effective date</th><th>Listings</th><th>With quotes</th></tr></thead>
        <tbody>{release.data.exchanges.flatMap(venue=>venue.segments.map(segment=><tr key={venue.exchange+segment.name}>
          <td><Venue exchange={venue.exchange}/></td><td>{segment.name}</td>
          <td>{!venue.files.length ? 'Master missing' : venue.effective_day ? dateLabel(venue.effective_day) : 'Unknown'}
            {venue.downloaded_on && <small className="coverage-basis">Downloaded {dateLabel(venue.downloaded_on)} {venue.time_zone}</small>}
            {!!venue.files.length && <small className="coverage-basis">{venue.files.join(', ')}</small>}</td>
          <td>{segment.listings==null?'Unavailable':numbers.format(segment.listings)}</td>
          <td>{segment.priced==null?'Unavailable':numbers.format(segment.priced)}</td>
        </tr>))}</tbody></table></div>}
      {release.data?.exchanges.filter(venue=>venue.required).map(venue=>
        <div className="empty" key={venue.exchange}>Required for release: {venue.required}.</div>)}
    </section>
    {dataset==='real' && <section className="panel research-card"><h2>Pending inputs</h2>
      {audit.error ? <p role="alert">{audit.error}</p> : !audit.data ? <p>Checking file imports…</p> :
        audit.data.pending.length ? <ul>{audit.data.pending.map(file=><li key={file}>{file}</li>)}</ul> : <p>Both exchange masters and the latest daily files have been imported.</p>}
    </section>}
    {!!audit.data?.staged.length && <section className="panel research-card"><h2>Staged source files</h2><ul>
      {audit.data.staged.map(file=><li key={file.file}>{file.exchange} · {dateLabel(file.day)} · {file.file} · {numbers.format(file.rows)} source rows · Awaiting master import</li>)}
    </ul></section>}
    <section className="panel directory"><div className="panel-title"><div><h2>Past month by session</h2>
      <p>End-of-day quotes and listings with intraday bars are counted separately.</p></div></div>
      <div className="scroll session-coverage"><table>
        <thead><tr><th>Date</th><th>Exchange</th><th>Schedule</th><th>EOD quotes</th><th>Intraday listings</th></tr></thead>
        <tbody>{sessions.data?.rows.filter(row=>!exchange || row.exchange===exchange).map(row=><tr key={row.day+row.exchange}>
          <td>{dateLabel(row.day)}</td><td>{row.exchange}</td><td>{row.scheduled}</td>
          <td>{row.daily_quotes ? numbers.format(row.daily_quotes) : 'No data'}</td>
          <td>{row.intraday_listings ? numbers.format(row.intraday_listings) : 'No data'}</td>
        </tr>)}</tbody>
      </table></div>{sessions.error && <p role="alert">{sessions.error}</p>}
    </section>
    <section className="panel directory"><div className="panel-title"><div><h2>Daily coverage</h2><p>Counts by exchange and trade date.</p></div>
      <Select label="Coverage exchange" value={exchange} change={value=>{setExchange(value);setPage(1)}} options={[[ '', 'All exchanges'],['NSE','NSE'],['BSE','BSE']]}/></div>
      <div className="scroll"><table><thead><tr><th>Trade date</th><th>Exchange</th><th>Expected</th><th>Matched</th><th>Missing</th><th>Rejected rows</th><th>Coverage</th></tr></thead>
        <tbody>{data?.items.map(item=><tr key={item.exchange+item.day}><td>{dateLabel(item.day)}</td><td><Venue exchange={item.exchange}/></td>
          <td title={item.master.file}>{numbers.format(item.expected)}{!item.master.effective_day && <small className="coverage-basis">Master date unknown</small>}</td><td className="good">{numbers.format(item.matched)}</td><td>{numbers.format(item.missing)}</td><td>{numbers.format(item.rejected)}</td>
          <td><div className="progress"><progress max={item.expected || 1} value={item.matched} aria-label={'Coverage for '+item.exchange}/><span>{item.expected ? Math.round(item.matched/item.expected*100)+'%' : '—'}</span></div></td></tr>)}</tbody></table></div>
      {!data?.items.length && <div className="empty" role={error ? 'alert' : 'status'}>{error ?? (data ? 'No daily file imports for this selection.' : 'Loading coverage…')}</div>}
      <Pager page={page} setPage={setPage} size={12} total={data?.total ?? 0}/>
    </section>
    {!!audit.data?.items.length && <section className="panel research-card"><h2>Recent imports</h2><div className="scroll"><table>
      <thead><tr><th>Exchange</th><th>File</th><th>Effective / trade date</th><th>Download date</th><th>Accepted</th><th>Rejected</th><th>Imported at (UTC)</th></tr></thead>
      <tbody>{audit.data.items.map((entry)=><tr key={entry.exchange+entry.imported_at+entry.file}><td>{entry.exchange}</td><td>{entry.file}</td>
        <td>{entry.day ? dateLabel(entry.day) : 'Unknown'}</td><td>{entry.downloaded_on ? dateLabel(entry.downloaded_on)+' '+entry.time_zone : '—'}</td>
        <td>{numbers.format(entry.accepted)}</td><td>{numbers.format(entry.rejected)}</td><td>{entry.imported_at}</td></tr>)}</tbody>
    </table></div></section>}
    {!!audit.data?.rejection_reasons.length && <section className="panel research-card"><h2>Why rows were rejected</h2><ul>
      {audit.data.rejection_reasons.map(item=><li key={item.exchange+item.day+item.reason}>{item.exchange} · {item.day} · {item.category} · {item.reason} ({item.count})</li>)}
    </ul></section>}
  </>
}

function App() {
  const isReplayLink = () => window.location.hash === '#demo-replay'
  const [view,setView]=useState<View>(()=>isReplayLink() ? 'overview' : 'dashboard')
  const [dataset,setDataset]=useState<Dataset>(()=>isReplayLink() ? 'demo' : 'real')
  const [forecastId,setForecastId]=useState<number|null>(null)
  const [picked,setPicked]=useState<Listing|null>(null)
  const [compareDay,setCompareDay]=useState<string|null>(null)
  const {data:summary}=useApi<Summary>('/api/summary',dataset)
  const label= navigation.find(item=>item.view===view)?.label ?? 'Stock Forecast'
  const navigate=(next:View)=>{setView(next);window.scrollTo(0,0)}
  return <div className={view==='overview' ? 'app market-workspace' : 'app'}>
    <aside className="sidebar">
      <button className="brand" onClick={()=>navigate('dashboard')}><span className="brand-icon"><Activity size={22}/></span><span>Stock Market<b>Atlas</b></span></button>
      <div className="nav-label">WORKSPACE</div>
      <nav aria-label="Main navigation">{navigation.map(({view:id,label,icon:Icon})=>
        <button key={id} className={id===view ? 'active' : ''} aria-current={id===view ? 'page' : undefined} onClick={()=>navigate(id)}><Icon size={18}/><span>{label}</span>{id===view && <ChevronRight size={15} className="nav-arrow"/>}</button>)}</nav>
      <div className="side-foot"><div className="source-card"><Database size={17}/><div><strong>{dataset==='demo' ? 'Demo dataset' : 'Imported dataset'}</strong><small>{dataset==='demo' ? 'Synthetic NSE & BSE records' : 'User-supplied exchange files'}</small></div></div></div>
    </aside>
    <div className="workspace">
      <header className="topbar"><div className="crumb"><span>Workspace</span><ChevronRight size={13}/><strong>{label}</strong></div>
        <div className="topbar-right"><MarketStatus/>
        <Select label="Dataset" value={dataset} change={value=>{setDataset(value as Dataset);setPicked(null);setCompareDay(null);setForecastId(null);if(view==='forecast')navigate('portfolio')}} options={[[ 'demo', 'Demo dataset'],['real','Imported data']]}/></div>
      </header>
      <main>
        {view==='dashboard' && <Dashboard key={dataset} dataset={dataset} detail={stock=>{setPicked(stock);navigate('detail')}}
          compare={(stock,day)=>{setPicked(stock);setCompareDay(day);navigate('compare')}}/>}
        {view==='portfolio' && <Portfolio key={dataset} dataset={dataset} forecast={id=>{setForecastId(id);navigate('forecast')}}/>}
        {view==='watchlist' && <Watchlist key={dataset} dataset={dataset} open={stock=>{setPicked(stock);navigate('detail')}}/>}
        {view==='research' && <Research key={dataset} dataset={dataset} open={stock=>{setPicked(stock);navigate('detail')}}/>}
        {view==='ipos' && <Ipos/>}
        {view==='forecast' && forecastId!==null && <><button className="text-button" onClick={()=>navigate('portfolio')}>← My Portfolio</button>
          <Forecast id={forecastId} dataset={dataset} heading/></>}
        {view==='explorer'  && <Explorer key={dataset} dataset={dataset} summary={summary} choose={listing=>{setPicked(listing);setCompareDay(null);navigate('compare')}} detail={listing=>{setPicked(listing);navigate('detail')}}/>}
        {view==='compare' && <Compare key={dataset} dataset={dataset} picked={picked} setPicked={setPicked} latest={compareDay ?? summary?.comparison_day ?? summary?.day} back={()=>navigate('explorer')}/>}
        {view==='overview' && <MarketOverview key={dataset} dataset={dataset} openDemo={()=>{setDataset('demo');navigate('overview')}}
          compare={(stock,day)=>{setPicked(stock);setCompareDay(day);navigate('compare')}}/>}
        {view==='sector' && <SectorMap key={dataset} dataset={dataset}/>}
        {view==='detail' && <StockDetail key={dataset} dataset={dataset} picked={picked} choose={setPicked} compare={()=>navigate('compare')}/>}
        {view==='replay' && <Replay key={dataset} dataset={dataset}/>}
        {view==='swing' && <Swing key={dataset} dataset={dataset} picked={picked} choose={setPicked}/>}
        {view==='coverage' && <CoverageView key={dataset} dataset={dataset}/>}
        <footer><span><ShieldCheck size={15}/> {dataset==='demo' ? 'Demo data · Synthetic records for illustration' : 'File-based data · NSE and BSE'}</span>{view==='explorer' && <button onClick={()=>navigate('coverage')}>View data coverage <ArrowRight size={14}/></button>}</footer>
      </main>
    </div>
  </div>
}

createRoot(document.getElementById('root')!).render(<App/>)
