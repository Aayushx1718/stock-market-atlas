"""Attach maintained React controls to the shipped AtlasTravel module.

The older frontend/src tree does not reproduce this release. Keep the original
asset intact and check every integration point against its version in tests.
"""
from functools import lru_cache
from pathlib import Path


@lru_cache
def market_script(frontend):
    source = (frontend / "assets/index-DzPcVNUc.js").read_text(encoding="utf-8")
    i = source.index("function jv(")
    head, body = source[:i], source[i:]
    changes = {
        'a.jsx(vv,{bars:Re,session:Ke,select:b})':
            'a.jsxs(a.Fragment,{children:[a.jsx(AtlasFocus,{bars:Re,span,frame:ne}),a.jsx(vv,{bars:Re,session:Ke,select:b})]})',
        '[V,O]=k.useState("period"),': '[V,O]=k.useState("period"),[span,setSpan]=k.useState(null),',
        '[H,B]=k.useState("full")': '[H,B]=k.useState("0930")',
        'for(const C of[ji,un])C.delete("intraday_only"),C.set("daily_view",V);':
            'for(const C of[ji,un]){C.delete("intraday_only");C.set("daily_view",V);'
            'if(nt){C.delete("day");if(span){C.set("since",span.from);C.set("day",span.to)}}}',
        '"?popup=true&through="+Ct': '"?popup=true&through="+Ct+(nt&&ne?.start_time?"&since="+ne.start_time:"")',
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
        'a.jsx(c==="real"?AtlasHome:Al,{venue:y,dates:D,value:r,onChange:W=>{m(W),N(1)}})')
    return source + "\n" + Path(__file__).with_name("travel").joinpath("range.js").read_text(encoding="utf-8")
