(() => {
  const endpoint='research/chart-preferences?'+marketQuery;
  const controls=[...document.querySelectorAll('[data-chart-preference]')];
  const status=document.getElementById('chartPreferencesStatus');
  const pending=new Map(), edited=new Set();
  let profile=null, saving=false, restoring=false, timer=null;

  function queueSave(){
    if(!profile)return;
    clearTimeout(timer);
    timer=setTimeout(savePreferences,250);
  }
  async function savePreferences(){
    if(!profile||saving||pending.size===0)return;
    saving=true;
    const changes=new Map(pending);
    pending.clear();
    status.textContent='در حال ذخیرهٔ تنظیمات…';
    try{
      const response=await fetch(endpoint,{
        method:'PATCH',headers:{'Content-Type':'application/json','X-HPR-Profile':profile},keepalive:true,
        body:JSON.stringify(Object.fromEntries(changes)),
      });
      if(response.status===401||response.status===409){
        profile=null;
        throw Error('نشست ورود تغییر کرده است. پیش از ادامه صفحه را تازه‌سازی کنید.');
      }
      if(!response.ok)throw Error('ذخیرهٔ تنظیمات حساب ناموفق بود. دوباره یک گزینه را تغییر دهید تا ارسال شود.');
      status.textContent='تنظیمات در حساب شما ذخیره شد.';
    }catch(error){
      const changedSinceSend=pending.size>0;
      for(const [key,value] of changes)if(!pending.has(key))pending.set(key,value);
      status.textContent=error.message;
      if(changedSinceSend)queueSave();
      return;
    }finally{saving=false;}
    if(pending.size)queueSave();
  }

  for(const control of controls){
    const changed=()=>{
      if(restoring||!control.validity.valid)return;
      const value=control.type==='checkbox'?control.checked:
                  control.type==='number'?control.valueAsNumber:control.value;
      if(typeof value==='number'&&!Number.isFinite(value))return;
      control.dataset.preferenceSet="true";
      edited.add(control.id);
      pending.set(control.id,value);
      queueSave();
    };
    control.addEventListener('input',changed);
    control.addEventListener('change',changed);
  }
  document.addEventListener('visibilitychange',()=>{
    if(document.visibilityState==='hidden')savePreferences();
  });

  async function restorePreferences(){
    try{
      const response=await fetch(endpoint,{cache:'no-store'});
      if(response.status===401){
        status.textContent='برای ذخیرهٔ شخصی از صفحهٔ پروژه‌ها وارد شوید.';
        return;
      }
      if(!response.ok)throw Error('خواندن تنظیمات حساب ناموفق بود.');
      const {profile:account,name,settings:values}=await response.json();
      const accountName=document.getElementById('accountName');
      accountName.querySelector('bdi').textContent=name;
      accountName.hidden=false;
      restoring=true;
      const updated=controls.filter(control=>!edited.has(control.id)&&Object.hasOwn(values,control.id));
      for(const control of updated){
        control.dataset.preferenceSet="true";
        if(control.type==='checkbox')control.checked=values[control.id];
        else control.value=values[control.id];
      }
      for(const control of updated){
        control.dispatchEvent(new Event('input',{bubbles:true}));
        control.dispatchEvent(new Event('change',{bubbles:true}));
      }
      status.textContent=updated.length?'آخرین تنظیمات حساب بارگذاری شد.':'تغییرات در حساب شما ذخیره می‌شوند.';
      profile=account;
    }catch(error){status.textContent=error.message}
    finally{restoring=false;}
    if(pending.size)queueSave();
  }
  restorePreferences();
})();
