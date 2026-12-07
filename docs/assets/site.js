(function(){
  var t=document.querySelectorAll('[data-layer]');
  t.forEach(function(b){b.addEventListener('click',function(){
    var img=document.getElementById('board');img.src=b.getAttribute('data-layer');
    t.forEach(function(x){x.setAttribute('aria-pressed',x===b?'true':'false')});
    var n=document.getElementById('vnote');if(n)n.textContent=b.getAttribute('data-note')||'';});});
  var w=document.createElement('div');w.className='lb-wrap';w.innerHTML='<img alt="">';document.body.appendChild(w);
  document.querySelectorAll('figure img').forEach(function(i){i.addEventListener('click',function(){w.firstChild.src=i.src;w.firstChild.alt=i.alt;w.classList.add('on');});});
  w.addEventListener('click',function(){w.classList.remove('on');});
  document.addEventListener('keydown',function(e){if(e.key==='Escape')w.classList.remove('on');});
})();
