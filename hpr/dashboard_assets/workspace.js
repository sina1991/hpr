/* HPR workspace: trusted built-in modules; no arbitrary script loading. */
(() => {
  const grid=document.getElementById('slotGrid'), catalog=document.getElementById('moduleCatalog');
  const modules=Array.from(grid.querySelectorAll('[data-module]'));
  const registry=new Map(modules.map(el=>[el.dataset.module,el]));
  const key='hpr.eurousd.workspace.v1'+(new URL(document.baseURI).pathname==='/'?'':new URL(document.baseURI).pathname);
  const defaults=()=>modules.map(el=>({id:el.dataset.module,visible:true,pinned:true,locked:false,minimized:false,width:['live-chart','replay','replay-trades','settings','chart','equity','events','trades'].includes(el.dataset.module)?'full':'half'}));
  let slots=defaults(), editing=false, overview=true;
  try {
    const saved=JSON.parse(localStorage.getItem(key)||'null');
    if(Array.isArray(saved)){
      const used=new Set(), loaded=[];
      for(const s of saved){
        if(!s||!registry.has(s.id)||used.has(s.id))continue;
        used.add(s.id);
        loaded.push({id:s.id,visible:s.visible!==false,pinned:s.pinned!==false,locked:s.locked===true,minimized:s.minimized===true,width:['full','half','third'].includes(s.width)?s.width:'half'});
      }
      slots=[...loaded,...slots.filter(s=>!used.has(s.id))];
    }
  } catch {}
  const fixed=slots.find(s=>s.id==="live-chart");
  if(fixed){Object.assign(fixed,{visible:true,pinned:true,locked:true,minimized:false,width:"full"});slots=[fixed,...slots.filter(s=>s!==fixed)]}
  const titles=new Map();
  function button(label,action,edit=false){
    const b=document.createElement('button');b.type='button';b.textContent=label;
    if(edit)b.classList.add('edit-only');b.addEventListener('click',action);return b;
  }
  function save(){try{localStorage.setItem(key,JSON.stringify(slots));document.getElementById('layoutStatus').textContent='چیدمان ذخیره شد'}catch{document.getElementById('layoutStatus').textContent='ذخیره مرورگر در دسترس نیست'}}
  function change(id,fn){const s=slots.find(s=>s.id===id);fn(s);save();render()}
  function move(id,delta){const i=slots.findIndex(s=>s.id===id),j=i+delta;if(j<0||j>=slots.length||slots[i].locked||slots[j].locked)return;[slots[i],slots[j]]=[slots[j],slots[i]];save();render()}
  for(const el of modules){
    const id=el.dataset.module,title=el.querySelector('h2');titles.set(id,title.textContent);
    const head=document.createElement('div');head.className='slot-header';head.append(title);
    const tools=document.createElement('div');tools.className='slot-tools';head.append(tools);
    const body=document.createElement('div');body.className='slot-body';while(el.firstChild)body.append(el.firstChild);el.append(head,body);
    head.addEventListener('dragstart',e=>{if(!editing||slots.find(s=>s.id===id).locked){e.preventDefault();return}e.dataTransfer.setData('text/plain',id)});
    head.addEventListener('dragover',e=>{if(editing)e.preventDefault()});
    head.addEventListener('drop',e=>{e.preventDefault();const from=e.dataTransfer.getData('text/plain'),a=slots.findIndex(s=>s.id===from),b=slots.findIndex(s=>s.id===id);if(!editing||a<0||a===b||slots[a].locked||slots[b].locked)return;if(slots.slice(Math.min(a,b),Math.max(a,b)+1).some(s=>s.locked))return;slots.splice(b,0,slots.splice(a,1)[0]);save();render()});
  }
  function render(){
    grid.classList.toggle('editing',editing);catalog.replaceChildren();
    for(const s of slots){
      const el=registry.get(s.id),tools=el.querySelector('.slot-tools'),head=el.querySelector('.slot-header');
      grid.append(el);el.hidden=!s.visible||(overview&&!s.pinned);el.dataset.width=s.width;el.dataset.locked=s.locked;head.draggable=editing&&!s.locked;el.querySelector('.slot-body').hidden=s.minimized;
      if(s.id==='live-chart'){tools.replaceChildren();continue}
      tools.replaceChildren(button(s.minimized?'باز کردن':'جمع کردن',()=>change(s.id,x=>x.minimized=!x.minimized)),button(s.pinned?'Unpin':'Pin',()=>change(s.id,x=>x.pinned=!x.pinned)),button(s.locked?'Unlock':'Lock',()=>change(s.id,x=>x.locked=!x.locked),true));
      for(const [label,fn] of [['↑',()=>move(s.id,-1)],['↓',()=>move(s.id,1)],['اندازه',()=>change(s.id,x=>x.width=({full:'half',half:'third',third:'full'})[x.width])],['مخفی',()=>change(s.id,x=>x.visible=false)]]){
        const b=button(label,fn,true);b.disabled=s.locked;tools.append(b);
      }
      const toggle=button(titles.get(s.id),()=>change(s.id,x=>{if(!x.locked){x.visible=!x.visible;if(x.visible&&overview)x.pinned=true}}));toggle.setAttribute('aria-pressed',String(s.visible));toggle.disabled=s.locked;catalog.append(toggle);
    }
    document.getElementById('overviewView').classList.toggle('secondary',!overview);document.getElementById('slotsView').classList.toggle('secondary',overview);
    document.getElementById('editLayout').textContent=editing?'پایان ویرایش':'ویرایش چیدمان';
    requestAnimationFrame(()=>window.dispatchEvent(new Event('resize')));
  }
  document.getElementById('overviewView').onclick=()=>{overview=true;render()};
  document.getElementById('slotsView').onclick=()=>{overview=false;render()};
  document.getElementById('editLayout').onclick=()=>{editing=!editing;render()};
  document.getElementById('resetLayout').onclick=()=>{if(confirm('چیدمان اولیه بازیابی شود؟')){slots=defaults();const fixed=slots.find(s=>s.id==='live-chart');if(fixed)fixed.locked=true;save();render()}};
  render();
})();
