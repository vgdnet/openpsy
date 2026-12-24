'use strict';
const el=id=>document.getElementById(id);
const statusLine=document.querySelector('output');
function show(profile){
 el('auth').hidden=!!profile;
 el('dashboard').hidden=!profile;
 el('username').textContent=profile?.username||'';
 document.querySelector('details').open=false;
 for(const form of document.forms)form.reset();
 el('profile').elements.display_name.value=profile?.display_name||'';
}
async function request(route,body){
 const response=await fetch('/my-account/'+route,body===undefined?{}:{
  method:'POST',headers:{'Content-Type':'application/json','X-CMS':'1'},body:JSON.stringify(body)
 });
 if(response.status===401){
  if(route==='profile' && body===undefined)return null;
  if(route!=='password')show(null);
  throw Error(route==='login'?'Проверьте логин и пароль.':route==='password'?'Проверьте текущий пароль или войдите снова.':'Войдите снова.');
 }
 if(!response.ok)throw Error(response.status===429?'Повторите через минуту.':'Не удалось выполнить запрос. Проверьте данные.');
 return response.json();
}
function run(fn){
 return async event=>{
  event?.preventDefault();
  const button=event?.submitter||event?.currentTarget;
  if(button)button.disabled=true;
  try{statusLine.textContent=await fn()||''}
  catch(error){statusLine.textContent=error.message}
  finally{if(button)button.disabled=false}
 };
}
async function refresh(){show(await request('profile'))}
for(const form of document.forms){
 form.onsubmit=run(async()=>{
  const data=Object.fromEntries(new FormData(form));
  if(data.username)data.username=data.username.trim().toLowerCase();
  await request(form.id,data);
  if(form.id==='password'){show(null);return 'Пароль изменён. Войдите снова.'}
  if(form.id==='profile')return 'Имя сохранено.';
  await refresh();
 });
}
el('logout').onclick=run(async()=>{await request('logout',{});show(null)});
window.addEventListener('pagehide',()=>show(null));
window.addEventListener('pageshow',()=>run(refresh)());
