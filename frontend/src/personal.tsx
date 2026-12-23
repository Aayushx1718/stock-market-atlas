import { useEffect, useState } from 'react'
import { useApi, type Dataset } from './api'
import { cash, localPost, pct, tone, useLocal, type StockLink } from './local'

type Transaction = {date:string; exchange:string; symbol:string; side:string; quantity:number; price:string; charges:string}
type Holding = {id:number|null; exchange:string; symbol:string; key:string; company:string; quantity:number; average_cost:string|null; invested:string; market_value:string|null; realized:string; realized_pct:string|null; unrealized:string|null; unrealized_pct:string|null; close:string|null; quote_day:string|null; quote_precedes_trade:boolean; allocation:string|null}
type Valuation = {holdings:Holding[]; summary:{invested:string; priced_value:string|null; realized:string; realized_pct:string|null; priced_unrealized:string|null; priced_unrealized_pct:string|null; priced_count:number; unpriced_count:number}}
const currencyFields=[['price','Execution price'],['charges','Charges']] as const
const numbers=new Intl.NumberFormat('en-IN')

export function Portfolio({dataset, forecast}: {dataset:Dataset; forecast:(id:number)=>void}) {
  const [ledger,save]=useLocal<Transaction[]>('atlas.portfolio.'+dataset,[])
  const [report,setReport]=useState<Valuation>()
  const [notice,setNotice]=useState('')
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(true)
  useEffect(()=>{
    let current=true
    localPost<Valuation>('/api/personal/portfolio',dataset,{transactions:ledger}).then(value=>{if(current)setReport(value)})
      .catch(error=>{if(current)setError(error.message)}).finally(()=>{if(current)setBusy(false)})
    return ()=>{current=false}
  // Subsequent mutations already return the validated valuation.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  },[])
  const process=async (next:Transaction[], file?:File)=>{
    setBusy(true);setError('');setNotice('')
    try {
      if(file && file.size>2_000_000) throw new Error('Choose a CSV under 2 MB.')
      const payload=file ? {transactions:ledger,csv_text:await file.text()} : {transactions:next}
      const data=await localPost<Valuation & {added?:Transaction[]}>('/api/personal/portfolio'+(file?'/import':''),dataset,payload)
      save(data.added?[...ledger,...data.added]:next)
      setReport(data)
      setNotice(data.added ? 'Imported '+data.added.length+' transactions.' : 'Ledger saved on this browser.')
      return true
    } catch(error) {
      setError(error instanceof Error ? error.message : 'Unable to save the ledger.')
      return false
    } finally { setBusy(false) }
  }
  const summary=report?.summary
  return <>
    <div className="page-heading compact"><div><h1>My Portfolio</h1><p>Record your trades and track what you own. Your ledger is saved in this browser.</p></div>
      <span className={'dataset-badge '+(dataset==='demo'?'demo':'')}>{dataset==='demo'?'Demo':'Official EOD'}</span></div>
    <div className="stats dashboard-stats">
      <div className="stat"><span>Invested cost</span><strong>{ledger.length?cash(summary?.invested):'—'}</strong><small>Remaining holdings, with buy charges</small></div>
      <div className="stat"><span>Market value · priced holdings</span><strong>{cash(summary?.priced_value)}</strong><small>{summary ? summary.priced_count+' priced · '+summary.unpriced_count+' unpriced' : 'Checking quotes'}</small></div>
      <div className="stat"><span>Realized P&amp;L</span><strong className={tone(summary?.realized)}>{ledger.length?cash(summary?.realized):'—'}</strong><small>{pct(summary?.realized_pct)} on sold cost</small></div>
      <div className="stat"><span>Unrealized P&amp;L · priced holdings</span><strong className={tone(summary?.priced_unrealized)}>{cash(summary?.priced_unrealized)}</strong><small>{pct(summary?.priced_unrealized_pct)} on priced holdings</small></div>
    </div>
    <section className="panel research-card"><h2>Record a trade</h2>
      <form onSubmit={async event=>{
        event.preventDefault()
        const form=event.currentTarget, fields=new FormData(form)
        const trade=Object.fromEntries(fields) as unknown as Transaction
        trade.symbol=trade.symbol.trim().toUpperCase();trade.quantity=Number(trade.quantity)
        if(await process([...ledger,trade])) form.reset()
      }}>
        <div className="swing-fields">
          <label>Date<input name="date" type="date" required/></label>
          <label>Exchange<select name="exchange" aria-label="Trade exchange"><option>NSE</option><option>BSE</option></select></label>
          <label>Symbol or code<input name="symbol" placeholder="RELIANCE" maxLength={48} required/></label>
          <label>Side<select name="side" aria-label="Trade side"><option value="BUY">Buy</option><option value="SELL">Sell</option></select></label>
          <label>Quantity<input name="quantity" type="number" min={1} step={1} required/></label>
          {currencyFields.map(([key,label])=><label key={key}>{label}<input name={key} type="number" step="any" min={key==='price'?0.000001:0} defaultValue={key==='charges'?0:undefined} required/></label>)}
        </div>
        <button className="research-button" disabled={busy}>Save transaction</button>
      </form>
      <div className="csv-inline"><label>Import transactions CSV <input type="file" accept=".csv,text/csv" disabled={busy} onChange={event=>{
        const file=event.currentTarget.files?.[0];event.currentTarget.value=''
        if(file) void process(ledger,file)
      }}/></label><p>Headers: date,exchange,symbol,side,quantity,price,charges. Imports append. Import each file once.</p></div>
      {error && <p role="alert" className="negative">{error}</p>}
      {notice && <p role="status" className="good">{notice}</p>}
    </section>
    <section className="panel research-card"><h2>Holdings and allocation</h2>
      <p>Weighted-average cost removes the proportional cost of a partial sale. Realized P&amp;L subtracts selling charges. Allocation uses the market value of priced holdings.</p>
      {summary?.unpriced_count ? <p role="status">Some holdings lack an imported price. Market value, allocation, and unrealized P&amp;L cover priced holdings only.</p> : null}
      {report?.holdings.length ? <div className="scroll"><table className="portfolio-table"><thead><tr><th>Stock</th><th>Shares</th><th>Avg cost</th><th>Invested</th><th>Latest quote</th><th>Market value</th><th>Realized P&amp;L</th><th>Unrealized P&amp;L</th><th>Allocation</th><th>Research</th></tr></thead><tbody>
      {report.holdings.map(row=><tr key={row.exchange+':'+row.key}>
        <td><strong>{row.symbol}</strong><small>{row.exchange}{!row.quantity?' · Closed':''}</small></td><td>{numbers.format(row.quantity)}</td>
        <td>{cash(row.average_cost)}</td><td>{cash(row.invested)}</td>
        <td>{row.close ? <>{cash(row.close)}<small>{row.quote_day}{row.quote_precedes_trade?' · Before last trade':''}</small></> : row.quantity?'Unavailable':'—'}</td>
        <td>{cash(row.market_value)}</td><td className={tone(row.realized)}>{cash(row.realized)}<small>{pct(row.realized_pct)}</small></td>
        <td className={tone(row.unrealized)}>{cash(row.unrealized)}<small>{pct(row.unrealized_pct)}</small></td>
        <td>{row.allocation==null?'—':<>{Number(row.allocation).toFixed(2)}%<small>
          <progress aria-label={row.symbol+' allocation'} value={Number(row.allocation)} max={100}/>
        </small></>}</td>
        <td>{row.id!==null&&<button className="text-button" onClick={()=>forecast(row.id!)}>Forecast</button>}</td>
      </tr>)}</tbody></table></div> : <p>{busy?'Loading your ledger…':'No transactions yet. Record a buy to start tracking a holding.'}</p>}
    </section>
    {!!ledger.length && <section className="panel research-card"><h2>Transaction history</h2><div className="scroll"><table><thead><tr><th>Date</th><th>Exchange</th><th>Symbol</th><th>Side</th><th>Quantity</th><th>Price</th><th>Charges</th></tr></thead>
      <tbody>{ledger.map((trade,index)=><tr key={index}><td>{trade.date}</td><td>{trade.exchange}</td><td>{trade.symbol}</td><td>{trade.side}</td><td>{trade.quantity}</td><td>{cash(trade.price)}</td><td>{cash(trade.charges)}</td></tr>)}</tbody></table></div></section>}
  </>
}

export function Watchlist({dataset, open}: {dataset:Dataset; open:(stock:StockLink)=>void}) {
  const [stocks,save]=useLocal<StockLink[]>('atlas.watchlist.'+dataset,[])
  const [query,setQuery]=useState('')
  const {data}=useApi<{items:StockLink[]}>(query.trim()?'/api/listings?size=8&q='+encodeURIComponent(query):'',dataset)
  return <>
    <div className="page-heading"><h1>Watchlist</h1><p>Follow listings without adding trades. This list stays in your browser.</p></div>
    <section className="panel research-card"><label className="search"><input aria-label="Search watchlist candidates" placeholder="Find a symbol or company" value={query} onChange={event=>setQuery(event.target.value)}/></label>
    {query.trim() && <div className="listing-options">{data?.items.map(stock=><button key={stock.id} disabled={stocks.some(saved=>saved.id===stock.id)} onClick={()=>{save([...stocks,stock]);setQuery('')}}>Add {stock.symbol} <small>{stock.exchange} · {stock.company}</small></button>)}
      {data && !data.items.length && <p>No matching listings.</p>}</div>}</section>
    <section className="panel research-card"><h2>Saved stocks</h2>{stocks.length ? <ul className="saved-stocks">{stocks.map(stock=><li key={stock.id}>
      <button className="company-link" onClick={()=>open(stock)}>{stock.company} · {stock.exchange}</button>
      <button className="text-button" onClick={()=>save(stocks.filter(item=>item.id!==stock.id))}>Remove {stock.symbol}</button></li>)}</ul> : <p>Your watchlist is empty.</p>}</section>
  </>
}
