function atlasTheme(value,remember=false){
 document.documentElement.dataset.skin=value==='system'?(matchMedia('(prefers-color-scheme: light)').matches?'light':'dark'):value
 if(remember)try{localStorage.setItem('atlas.loginTheme',value)}catch{}
}
function atlasTime(value){
 if(!value)return '—'
 if(value.length===10)return value
 return new Date(value).toLocaleString('en-IN',{timeZone:atlasPrefs.zone,timeZoneName:'short'})
}
atlasTheme(atlasPrefs.theme,true)
matchMedia('(prefers-color-scheme: light)').addEventListener('change',()=>atlasTheme(atlasPrefs.theme))

// Only the daily research views opt in. The API independently checks the local owner.
window.atlasLocal=!!atlasPrefs.combined && sessionStorage.getItem('atlas.officialOnly')!=='yes'
window.atlasQuery=window.atlasLocal?'local=1&':''
window.atlasPriceLabel=window.atlasLocal?'Local EOD · partial':'Official EOD'
window.atlasSwitch=()=>{
 sessionStorage.setItem('atlas.officialOnly',window.atlasLocal?'yes':'no')
 location.reload()
}
