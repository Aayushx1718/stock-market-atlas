"""Attach maintained React controls to the shipped AtlasTravel module.

The older frontend/src tree does not reproduce this release. Keep the original
asset intact and check every integration point against its version in tests.
"""
from functools import lru_cache
from pathlib import Path


@lru_cache
def market_script(frontend):
    source = (frontend / "assets/index-DzPcVNUc.js").read_text(encoding="utf-8")
    hero = 'a.jsx("h1",{children:"Home"})'
    if source.count(hero) != 1:
        raise ValueError("Unsupported Home heading")
    source = source.replace(hero, 'a.jsx("h1",{children:"Stock Market Atlas"})', 1)
    # Keep the listing chooser available after selection, with the quote first.
    chooser = 'a.jsx(mm,{dataset:c,picked:d,choose:D=>{g(D),y("")}})'
    holding = 'a.jsx(Hy,{dataset:c,listing:d},c+":"+d.id),'
    anchors = {
        'function xy({day:c,open:d})':'function xy({day:c,open:d,ex})',
        'exchange:"NSE",size:"20",day:c,q:S':'exchange:ex,size:"20",day:c,q:S',
        'y.abort()},[c]);const m=g.filter(y=>y.quote_day===c)':'y.abort()},[c,ex]);const m=g.filter(y=>y.quote_day===c&&y.exchange===ex)',
        '"aria-label":"NSE quote tape"':'"aria-label":ex+" quote tape"',
        'children:"NSE quote tape"':'children:ex+" quote tape"',
        'children:"No imported NSE quotes to show."':'children:"No "+ex+" quotes for this date."',

        'const[r,m]=k.useState(""),f=cn(c),[y,x]': 'const[r,m]=k.useState(c==="real"?window.atlasDay||"":"") ,f=cn(c),[y,x]',
        'children:"Latest imported listings, grouped by ISIN.': 'children:c==="real"&&window.atlasLocal?"Exchange listings grouped by ISIN. Only selected-day prices are shown. Missing quotes stay blank.":"Latest imported listings, grouped by ISIN.',
        'children:"No imported quotes with a comparable previous close in this selection."': 'children:"No quotes with a comparable previous close in this selection."',

        'a.jsx(xy,{day:r||': 'a.jsx(xy,{ex:window.atlasLocal&&y||"NSE",day:window.atlasLocal?(r||D[0]):r||',
        'fetch("/api/dashboard?"+p,': 'fetch("/api/dashboard?"+window.atlasQuery+p,',
        'Promise.allSettled(["",...Gf].map(x))': 'Promise.allSettled((window.atlasLocal?[""]:["",...Gf]).map(x))',
        'V=[...p.flatMap((O,q)': 'V=[...(j?.tape||[]),...p.flatMap((O,q)',
        'children:my.format(new Date(x.quote_day))': 'children:my.format(new Date(x.quote_day))+(x.origin?" · "+x.origin:"")',
        'children:"Official EOD"})]}),m.length>0': 'children:window.atlasPriceLabel})]}),m.length>0',
        'Y=_e("/api/dashboard?size=1"+(y?': 'Y=_e("/api/dashboard?"+window.atlasQuery+"size=1"+(y?',
        '_e("/api/dashboard?"+E,c,f.revision)': '_e("/api/dashboard?"+window.atlasQuery+E,c,f.revision)',
        'p=((Y=_e("/api/dashboard?size=1"+(d?': 'p=((Y=_e("/api/dashboard?"+window.atlasQuery+"size=1"+(d?',
        'children:ce.exchange})]}),a.jsx("span",{className:Xf': 'children:ce.exchange+(ce.origin?" · "+ce.origin:"")})]}),a.jsx("span",{className:Xf',
        'gy.format(new Date(ie.quote_day)),ie.status': 'gy.format(new Date(ie.quote_day)),ie.origin?" · "+ie.origin:"",ie.status',
        'ie.status==="no_trade"&&a.jsx("small"': 'ie.origin&&ie.close!=null&&a.jsx("small",{className:"coverage-basis",children:"O "+ie.open.toFixed(2)+" · H "+ie.high.toFixed(2)+" · L "+ie.low.toFixed(2)}),ie.status==="no_trade"&&a.jsx("small"',
        'c==="real"?"Previous close comes from the matching source row."': 'c==="real"?window.atlasLocal?"Official reference or same-provider prior scheduled close. Partial universe.":"Previous close comes from the matching source row."',
        'd?"Daily close history · Official EOD"': 'd?"Daily close history · "+window.atlasPriceLabel',
        'children:N(D.day)}),a.jsx("td",{children:E.format(D.open)': 'children:N(D.day)+(window.atlasLocal&&c==="real"?" · "+D.origin:"")}),a.jsx("td",{children:E.format(D.open)',
        '["Close · ",N(O.day)]': '["Close · ",N(O.day),window.atlasLocal&&c==="real"?" · "+O.origin:""]',
        '??(f||b==null?void 0:b.bars.at(-1))': '??(f||b==null||window.atlasLocal&&c==="real"?void 0:b.bars.at(-1))',
        'c==="demo"?"Demo":"Official EOD"}),children:"Exchange-specific daily': 'c==="demo"?"Demo":window.atlasPriceLabel}),children:"Exchange-specific daily',
        'k.useState("Line")': 'k.useState(window.atlasPrefs.chart)',
        'j=f?"?through="+f:"",{data:b,error:V}': 'j="?"+window.atlasQuery+"adjusted="+atlasAdj+(f?"&through="+f:""),{data:b,error:V}',
        'const[f,y]=k.useState(""),x=cn(c),p=((Y=':
            'const[atlasAdj,setAtlasAdj]=k.useState(window.atlasPrefs.adjusted),[f,y]=k.useState(c==="real"?window.atlasDay||"":"") ,x=cn(c),p=((Y=',
        'a.jsx(My,{bars:b.bars,gaps:b.missing_sessions},d.id+":"+b.through)':
            'a.jsxs(a.Fragment,{children:[c==="real"&&a.jsx(AtlasActions,{bars:b.bars,listing:d,until:b.through,adjusted:atlasAdj,toggle:setAtlasAdj}),a.jsx(My,{bars:b.bars,gaps:b.missing_sessions},d.id+":"+b.through)]})',

        '"detail","replay","swing"].includes(x)': '"detail","replay","swing","forecast"].includes(x)',
        holding: '',

        'className:"page-heading route-heading"': 'className:"page-heading route-heading route-"+c',
        'a.jsx(ra,{kind:"detail",title:"Stock Detail"': '!d&&a.jsx(ra,{kind:"detail",title:"Stock Detail"',
        chooser: '!d&&' + chooser,
        '!!(b!=null&&b.bars.length)&&a.jsxs(a.Fragment,{children:[c==="real"&&a.jsx(AtlasActions,': chooser + ',' + holding + '!!(b!=null&&b.bars.length)&&a.jsxs(a.Fragment,{children:[c==="real"&&a.jsx(AtlasActions,',
        'a.jsx("h2",{children:d.company}),a.jsxs("p",{children:[d.exchange," · ",d.symbol,':
            'a.jsx("h1",{children:d.company}),a.jsxs("p",{children:[d.exchange," · ",d.symbol,',
        'className:"notification-actions",children:[c==="real"&&a.jsx("button",':
            'className:"notification-actions",children:[a.jsx("span",{className:"dataset-badge",'
            'children:c==="demo"?"Demo":window.atlasPriceLabel}),c==="real"&&a.jsx("button",',
    }
    for anchor, replacement in anchors.items():
        if source.count(anchor) != 1:
            raise ValueError(f"Unexpected workspace component: {anchor[:32]}")
        source = source.replace(anchor, replacement, 1)
    i = source.index("function jv(")
    head, body = source[:i], source[i:]
    if head.count('children:_.exchange})')!=2:
        raise ValueError("Unsupported market tiles")
    head=head.replace('children:_.exchange})','children:_.exchange+(_.origin?" · "+_.origin+(_.status==="older_quote"?" · "+_.quote_day:""):"")})')
    changes = {
        '[Q,de]=k.useState(""),te=cn(c)': '[Q,de]=k.useState(!r&&window.atlasDay||""),te=cn(c)',

        '"Official EOD":"Official EOD · No intraday data"': 'window.atlasPriceLabel:window.atlasPriceLabel+" · No intraday data"',
        'xn("eod"),children:"Official EOD"': 'xn("eod"),children:window.atlasPriceLabel',
        '"Listings and official daily quotes for the selected date."': '"Daily listings · "+window.atlasPriceLabel',
        'Fe.format(Ge.close)}),a.jsx("td",{className:(Ge.change': 'Fe.format(Ge.close)+(Ge.origin?" · "+Ge.origin+" · "+Ge.quote_day:"")}),a.jsx("td",{className:(Ge.change',

        'a.jsx(vv,{bars:Re,session:Ke,select:b})':
            'a.jsxs(a.Fragment,{children:[a.jsx(AtlasFocus,{bars:Re,span,frame:ne}),a.jsx(vv,{bars:Re,session:Ke,select:b})]})',
        '[V,O]=k.useState("period"),': '[V,O]=k.useState(!r&&window.atlasDay?"single":"period"),[span,setSpan]=k.useState(null),',
        '[H,B]=k.useState("full")': '[H,B]=k.useState("0930")',
        'for(const C of[ji,un])C.delete("intraday_only"),C.set("daily_view",V);':
            'for(const C of[ji,un]){C.delete("intraday_only");if(window.atlasLocal)C.set("local","1");C.set("daily_view",V);C.set("adjusted",String(window.atlasPrefs.adjusted));'
            'if(nt){C.delete("day");if(span){C.set("since",span.from);C.set("day",span.to)}}}',
        '"?popup=true&through="+Ct': '"?"+window.atlasQuery+"popup=true&adjusted="+window.atlasPrefs.adjusted+"&through="+Ct+(nt&&ne?.start_time?"&since="+ne.start_time:"")',
        'cs&&(!De||cs.day===Ct)': 'cs&&(!De||nt||cs.day===Ct)',
        'ft(1),le(C.target.value)': 'ft(1),b(""),de(""),setSpan(null),le(C.target.value)',
        '" · Full period":"Full period"': '"":"Full history"',
    }
    for old, new in changes.items():
        if old not in body:
            raise ValueError("Unsupported market module")
        body = body.replace(old, new, 1)
    start = body.index('De&&a.jsxs("label",{children:["Daily view "')
    end = body.index('a.jsx(Al,{dates:Ia', start)
    body = body[:start] + (
        'De?a.jsx(AtlasRange,{venue:ce,mode:V,span,day:Q,frame:ne,revision:te.revision,'
        'apply:(mode,next,date)=>{O(mode);setSpan(next);de(date||"");b("");ft(1);st(1);'
        'G(null);Z(false);ee(null);je(null);$a(1)}},ce):'
    ) + body[end:]
    source = (head + body).replace('a.jsx(Al,{dates:D,value:r,onChange:W=>{m(W),N(1)}})',
        'a.jsx(c==="real"?AtlasHome:Al,{venue:y,dates:D,value:r,onChange:W=>{if(c==="real")window.atlasDay=W;m(W),N(1)}})')
    return source + "\n" + Path(__file__).with_name("travel").joinpath("range.js").read_text(encoding="utf-8")
