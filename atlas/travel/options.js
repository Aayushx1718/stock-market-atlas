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
