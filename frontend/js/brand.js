(()=>{const slides=[...document.querySelectorAll('.ga-slide')],dots=[...document.querySelectorAll('[data-index]')];if(!slides.length)return;const reduced=matchMedia('(prefers-reduced-motion: reduce)');let i=0,timer;function show(n){i=(n+slides.length)%slides.length;slides.forEach((s,j)=>{s.hidden=j!==i;s.classList.toggle('active',j===i)});dots.forEach((d,j)=>d.setAttribute('aria-current',String(j===i)));}function restart(){clearInterval(timer);if(!reduced.matches&&!document.hidden)timer=setInterval(()=>show(i+1),6000)}dots.forEach((d,j)=>d.addEventListener('click',()=>{show(j);restart()}));document.addEventListener('visibilitychange',restart);reduced.addEventListener('change',restart);show(0);restart();let pending=false;function move(){pending=false;if(reduced.matches||innerWidth<900)return;document.querySelectorAll('.ga-couple').forEach(el=>{const r=el.getBoundingClientRect();if(!r.height)return;const v=Math.max(-1,Math.min(1,(innerHeight/2-r.top-r.height/2)/innerHeight));el.style.setProperty('--couple-y',`${v*36}px`);el.style.setProperty('--couple-r',`${v*3}deg`)});}addEventListener('scroll',()=>{if(!pending){pending=true;requestAnimationFrame(move)}},{passive:true});move()})();
;(()=>{const motion=matchMedia('(prefers-reduced-motion: reduce)');if(motion.matches)return;const sections=document.querySelectorAll('#homePage .ga-team, #homePage .benefit, #homePage .shortcuts, .footer-intro');if('IntersectionObserver' in window){const io=new IntersectionObserver(entries=>entries.forEach(e=>{if(e.isIntersecting){e.target.classList.add('wood-visible');io.unobserve(e.target)}}),{threshold:.06});sections.forEach((el,i)=>{el.style.setProperty('--entry-x',i%2?'24px':'-24px');el.classList.add('wood-reveal');io.observe(el)})}let queued=false;function paint(){queued=false;if(motion.matches||innerWidth<900)return;document.querySelectorAll('.ga-slide:not([hidden])').forEach(el=>{const r=el.getBoundingClientRect();el.style.setProperty('--grain-y',`${50+Math.max(-12,Math.min(12,-r.top/25))}%`)})}addEventListener('scroll',()=>{if(!queued){queued=true;requestAnimationFrame(paint)}},{passive:true});paint()})();

/* Carrossel de categorias: movimento contínuo, pausa para interação. */
(()=>{
 const track=document.querySelector('#homePage #categorias .categories');
 if(!track)return;
 const motion=matchMedia('(prefers-reduced-motion: reduce)');
 let hovered=false,focused=false,touching=false,visible=true,last=0,position=0,direction=1;
 track.setAttribute('aria-label','Categorias de produtos, lista horizontal');
 track.addEventListener('pointerenter',e=>{if(e.pointerType==='mouse')hovered=true});
 track.addEventListener('pointerleave',()=>{hovered=false});
 track.addEventListener('focusin',()=>{focused=true});
 track.addEventListener('focusout',e=>{focused=track.contains(e.relatedTarget)});
 track.addEventListener('touchstart',()=>{touching=true},{passive:true});
 track.addEventListener('touchend',()=>{touching=false},{passive:true});
 track.addEventListener('touchcancel',()=>{touching=false},{passive:true});
 if('IntersectionObserver' in window)new IntersectionObserver(([entry])=>{visible=entry.isIntersecting}).observe(track);
 function tick(now){
  const dt=Math.min(now-last,40);last=now;
  const max=track.scrollWidth-track.clientWidth;
  if(!motion.matches&&!document.hidden&&visible&&!hovered&&!focused&&!touching&&max>1){
   if(Math.abs(track.scrollLeft-position)>2)position=track.scrollLeft;
   position+=direction*dt*.045;
   if(position>=max){position=max;direction=-1}else if(position<=0){position=0;direction=1}
   track.scrollLeft=position;
  }else position=track.scrollLeft;
  requestAnimationFrame(tick);
 }
 requestAnimationFrame(tick);
})();
