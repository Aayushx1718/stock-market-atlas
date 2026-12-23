import { useEffect, useState } from 'react'

export type Dataset = 'demo' | 'real'

export type ListingCoverage = {status:'Partial'|'Complete'|'Demo'; day:string|null; exchanges:{
  exchange:string; verified:boolean; required:string|null; files:string[];
  effective_day:string|null; downloaded_on:string|null; time_zone:string|null;
  segments:{name:string; listings:number|null; priced:number|null}[]
}[]}

export function useApi<T>(path: string, dataset: Dataset) {
  const [state, setState] = useState<{key: string; data?: T; error?: string}>({key:''})
  const key = path ? path + (path.includes('?') ? '&' : '?') + 'dataset=' + dataset : ''
  useEffect(() => {
    if (!key) return
    const controller = new AbortController()
    fetch(key, {signal:controller.signal}).then(async response => {
      if (!response.ok) throw new Error('The request failed. Check that the Atlas API is running.')
      return response.json() as Promise<T>
    }).then(data => setState({key,data})).catch((error: Error) => {
      if (!controller.signal.aborted) setState({key,error:error.message})
    })
    return () => controller.abort()
  }, [key])
  return state.key === key ? state : {key}
}

