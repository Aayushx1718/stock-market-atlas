(() => {
  function mount() {
    const nav = document.querySelector('aside nav,nav[aria-label="Main navigation"]')
    if (!nav || nav.querySelector('[data-travel]')) return
    const button = document.createElement('button')
    button.type = 'button'
    button.dataset.travel = 'yes'
    button.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l4 2"/></svg><span>Stock Time Travel</span>'
    button.onclick = () => location.assign('/stock-time-travel')
    const next = [...nav.querySelectorAll('button')].find(b => b.textContent.trim() === 'Stock Detail')
    if (next) next.after(button)
    else nav.append(button)
  }
  mount()
  new MutationObserver(mount).observe(document.body,{childList:true,subtree:true})
})()
