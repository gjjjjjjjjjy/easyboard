(function(){
  var modes=document.querySelectorAll('[data-gallery]');
  modes.forEach(function(button){button.addEventListener('click',function(){
    modes.forEach(function(other){other.setAttribute('aria-pressed',String(other===button))});
    document.querySelectorAll('.pic.native img').forEach(function(photo){
      photo.src=new URL(button.dataset.gallery,photo.src).href;
      photo.alt=photo.closest('.card').querySelector('.t').textContent+' · '+button.textContent;
    });
  });});
  var layers=document.querySelectorAll('[data-copper]');
  layers.forEach(function(button){button.addEventListener('click',function(){
    var image=document.getElementById('copper-image');
    image.src=button.dataset.copper;
    image.alt=button.dataset.label;
    document.getElementById('copper-source').href=image.src;
    document.getElementById('copper-note').textContent=button.dataset.note;
    layers.forEach(function(item){item.setAttribute('aria-pressed',String(item===button))});
  });});

  var t=document.querySelectorAll('[data-layer]');
  var img=document.getElementById('board'), view=document.getElementById('board-window'), zoom=document.getElementById('board-zoom');
  var source=document.getElementById('board-source');
  function centerBoard(){
    view.scrollLeft=(view.scrollWidth-view.clientWidth)/2;
    view.scrollTop=(view.scrollHeight-view.clientHeight)/2;
  }
  if(img)img.addEventListener('load',function(){if(view.classList.contains('is-zoomed'))centerBoard();});
  t.forEach(function(b){b.addEventListener('click',function(){
    img.src=b.getAttribute('data-layer');img.alt=b.textContent;
    source.href=img.src;
    t.forEach(function(x){x.setAttribute('aria-pressed',x===b?'true':'false')});
    var n=document.getElementById('vnote');if(n)n.textContent=b.getAttribute('data-note')||'';});});
  if(zoom)zoom.addEventListener('click',function(){
    var active=view.classList.toggle('is-zoomed');
    zoom.setAttribute('aria-pressed',String(active));
    zoom.textContent=active?'恢复原图':'放大 4×';
    view.tabIndex=active?0:-1;
    if(active){centerBoard();view.focus({preventScroll:true});}
  });
  var w=document.createElement('div');w.className='lb-wrap';w.innerHTML='<img alt="">';document.body.appendChild(w);
  document.querySelectorAll('figure img').forEach(function(i){i.addEventListener('click',function(){w.firstChild.src=i.src;w.firstChild.alt=i.alt;w.classList.add('on');});});
  w.addEventListener('click',function(){w.classList.remove('on');});
  document.addEventListener('keydown',function(e){if(e.key==='Escape')w.classList.remove('on');});
})();
