import type { Frame, MarketStock } from './market'

// Replay-only data. The official directory and API never consume this module.
const labels=['RELIANCE','TCS','INFY','HDFCBANK','ITC','LT','SBIN','BHARTIARTL','TATAMOTORS','SUNPHARMA','WIPRO','NTPC']
const day='2000-01-01'
const timestamps=Array.from({length:26},(_,i)=>{
  const minute=9*60+20+i*15
  return `${day}T${String(Math.floor(minute/60)).padStart(2,'0')}:${String(minute%60).padStart(2,'0')}:00+05:30`
})

export const simulatedSteps=timestamps.length

export function simulatedFrame(step:number, focus:number|null, density:string):Frame {
  const position=Math.min(Math.max(0,step),simulatedSteps-1)
  const samples=labels.map((symbol,index)=>{
    const baseline=100+index*23
    const trace=timestamps.slice(0,position+1).map((timestamp,i)=>{
      const progress=i/(simulatedSteps-1)
      const drift=(index-5.5)*.56*progress
      const wave=(Math.sin(i*.28+index*.69)-Math.sin(index*.69))*(.46+index%4*.13)
      const dip=Math.sin(i*.68)*.17*Math.sin(index)
      const value=drift+wave+dip
      return {timestamp,value,price:baseline*(1+value/100)}
    })
    const bars=trace.map((point,i)=>{
      const open=trace[i-1]?.price ?? baseline
      const close=point.price
      return {day,timestamp:point.timestamp,open,close,high:Math.max(open,close)+.15,low:Math.min(open,close)-.15,volume:650+i*31+index*47}
    })
    const last=trace[trace.length-1]
    const stock:MarketStock={id:-(index+1),key:symbol,symbol,company:symbol,exchange:'NSE',isin:null,segment:'',sector:null,
      status:'simulated',close:last.price,change:last.value,volume:String(bars.reduce((total,bar)=>total+bar.volume,0)),trace}
    return {stock,bars}
  })
  const movers=samples.map(item=>item.stock).sort((a,b)=>(b.change ?? 0)-(a.change ?? 0))
  const limit=density==='compact'?5:12
  const selected=samples.find(item=>item.stock.id===focus)
  return {days:[],day:null,clock:timestamps[position],steps:simulatedSteps,step:position,sectors:[],movers:[
    ...movers.filter(stock=>(stock.change ?? 0)>=0).slice(0,limit),
    ...movers.filter(stock=>(stock.change ?? 0)<0).slice(-limit),
  ],items:[],total:0,benchmark:[],detail:selected?{...selected.stock,bars:selected.bars}:null,
  start_time:timestamps[0],end_time:timestamps[timestamps.length-1]}
}
