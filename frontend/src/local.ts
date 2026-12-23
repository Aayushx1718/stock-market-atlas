import { useState } from 'react'
import type { Dataset } from './api'

export type StockLink = {id:number; company:string; symbol:string; key:string; exchange:string; isin:string|null; segment:string; status:string}

export function useLocal<T>(key:string, fallback:T) {
  const [value,setValue]=useState<T>(()=>{
    try { const saved=localStorage.getItem(key); return saved ? JSON.parse(saved) as T : fallback }
    catch { return fallback }
  })
  const save=(next:T)=>{
    localStorage.setItem(key,JSON.stringify(next))
    setValue(next)
  }
  return [value,save] as const
}

export async function localPost<T>(path:string, dataset:Dataset, body:unknown):Promise<T> {
  const result=await fetch(path+'?dataset='+dataset,{
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body),
  })
  const data=await result.json()
  if(!result.ok) throw new Error(typeof data.detail==='string' ? data.detail : 'Check the required fields and try again.')
  return data as T
}

const rupees=new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'})
export const cash=(value:string|number|null|undefined)=>value==null?'—':rupees.format(Number(value))
export const pct=(value:string|number|null|undefined)=>value==null?'—':(Number(value)>0?'+':'')+Number(value).toFixed(2)+'%'
export const tone=(value:string|number|null|undefined)=>Number(value)>0?'good':Number(value)<0?'negative':'muted'
