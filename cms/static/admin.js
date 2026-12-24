'use strict';
const $=s=>document.querySelector(s),panel=$('#panel');
let timer,settings;
function notify(msg){
 const out=$('output');out.hidden=false;out.textContent=msg;
 clearTimeout(timer);timer=setTimeout(()=>out.hidden=true,5200);
}
function action(fn){
 return async event=>{
  event.preventDefault();
  const target=event.currentTarget;
  target.disabled=true;
  try{await fn(event)}catch(e){notify(e.message)}finally{target.disabled=false}
 };
}
async function api(path,method='GET',body){
 const file=body instanceof File;
 const res=await fetch('/admin/'+path,{method,headers:{'X-CMS':'1','Content-Type':file?body.type:'application/json'},body:file?body:JSON.stringify(body)});
 const data=await res.json();
 if(res.status===401){$('#login').hidden=false;$('#workspace').hidden=true;$('#logout').hidden=true}
 if(!res.ok)throw Error(typeof data.detail==='string'?data.detail:'Проверьте поля и формат адресов');
 return data;
}
function node(parent,tag,text='',cls=''){
 const n=document.createElement(tag);n.textContent=text;n.className=cls;parent.append(n);return n;
}
function button(parent,title,fn,cls=''){
 const b=node(parent,'button',title,cls);b.type='button';b.onclick=action(fn);return b;
}
function begin(title){
 $('main h1').textContent=title;panel.replaceChildren();
 for(const b of document.querySelectorAll('aside button'))b.classList.toggle('current',b.textContent===title);
}
function input(parent,obj,key,title,type='text'){
 const label=node(parent,'label',title);
 const n=node(label,Array.isArray(type)?'select':type==='area'?'textarea':'input');
 n.name=key;
 if(Array.isArray(type))for(const [value,name] of type)n.add(new Option(name,value));
 else if(n.tagName==='INPUT')n.type=type==='image'?'text':type;
 if(type==='checkbox'){n.checked=obj[key];label.prepend(n)}else n.value=obj[key]||'';
 n.oninput=()=>obj[key]=type==='checkbox'?n.checked:n.value;
 if(type==='image'){
  const f=node(label,'input');f.type='file';f.accept='image/png,image/jpeg,image/webp';
  f.onchange=action(async()=>{if(f.files[0])n.value=obj[key]=(await api('media','POST',f.files[0])).src});
 }
 return n;
}
function list(obj,key,title){
 node(panel,'h3',title);
 const box=node(panel,'div'),redirect=key==='redirects';
 const rows=redirect?Object.entries(obj[key]).map(([label,path])=>({label,path})):obj[key];
 function draw(){
  box.replaceChildren();
  rows.forEach((item,i)=>{
   const row=node(box,'div','','row');
   for(const k of ['label','path']){
    const n=node(row,'input');n.value=item[k];n.placeholder=k==='path'?'/page/':redirect?'/old/':'Название';
    n.setAttribute('aria-label',n.placeholder);n.oninput=()=>item[k]=n.value;
   }
   button(row,'↑',()=>{if(i)rows.splice(i-1,0,rows.splice(i,1)[0]);draw()});
   button(row,'Удалить',()=>{rows.splice(i,1);draw()});
  });
 }
 draw();button(panel,'+ Добавить',()=>{rows.push({label:'',path:'/'});draw()});
 return ()=>{if(redirect)obj[key]=Object.fromEntries(rows.map(r=>[r.label,r.path]))};
}
const groups={
 brand:['Бренд и вид',['name','Название'],['subtitle','Подзаголовок'],['logo','Логотип','image'],['favicon','Иконка сайта','image'],['theme','Тема',[['paper','Бумага'],['sage','Шалфей'],['night','Ночь']]],['accent','Акцент','color'],['fonts','Шрифты',[['serif','Georgia и системный'],['sans','Системный без засечек']]],['footer','Подвал','area']],
 navigation:['Навигация и главная',['layout','Главная',[['page','Страница'],['hero','С вводным блоком']]],['hero','Вводный блок','area']],
 contacts:['Контакты и запись',['phone','Телефон'],['telegram','Telegram · https://'],['whatsapp','WhatsApp · https://'],['email','Почта','email'],['city','Город или онлайн'],['booking','Ссылка на запись · https://'],['form','Принимать заявки на странице контактов','checkbox']],
 seo:['SEO и редиректы',['indexing','Разрешить индексацию, если разрешено сервером','checkbox'],['title','Шаблон заголовка · {title} и {name}'],['og','Картинка для соцсетей','image'],['yandex','Код Яндекса'],['google','Код Google'],['metrika','ID Метрики · без загрузки счётчика']],
 legal:['Документы и интеграции',['privacy','Политика обработки персональных данных','area'],['offer','Оферта','area'],['details','Реквизиты','area'],['disclaimer','Дисклеймер','area']]
};
async function keys(){
 node(panel,'h3','Ключи импорта');
 const box=node(panel,'div');
 const token=node(panel,'textarea');token.hidden=true;token.readOnly=true;
 async function refresh(){
  box.replaceChildren();
  for(const key of await api('keys')){
   const row=node(box,'p',key.source+' №'+key.id+' · '+key.created.slice(0,10)+' ');
   button(row,'Отозвать',async()=>{await api('keys/'+key.id,'DELETE');token.hidden=true;token.value='';await refresh()});
  }
 }
 await refresh();
 for(const source of ['obsidian','vsepsy'])button(panel,'Создать · '+source,async()=>{
  token.value=(await api('keys?source='+source,'POST')).token;token.hidden=false;await refresh();token.select();notify('Скопируйте ключ сейчас. Повторно он не отображается.');
 });
}
async function tab(id){
 settings=await api('settings');
 const [title,...fields]=groups[id],obj=settings[id];
 begin(title);
 for(const field of fields)input(panel,obj,...field);
 let prepare=()=>{};
 if(id==='navigation'){list(obj,'menu','Верхнее меню');list(obj,'footer','Ссылки подвала')}
 if(id==='seo')prepare=list(obj,'redirects','Перенаправления 301');
 if(id==='legal'){
  node(panel,'h3','Модули');
  for(const [key,name] of Object.entries({blog:'Блог',services:'Услуги',events:'События',tests:'Тесты',shop:'Магазин'}))input(panel,obj.modules,key,name,'checkbox');
 }
 button(panel,'Сохранить настройки',async()=>{
  prepare();const result=await api('settings','PUT',settings);settings.revision=result.revision;notify('Сохранено');
 },'primary');
 if(id==='legal')await keys();
}
async function pages(){
 const items=await api('pages');begin('Страницы');
 button(panel,'+ Новая страница',()=>edit(),'primary');
 for(const p of items)button(panel,p.title+' · '+p.path+(p.published?'':' · черновик'),()=>edit(p.path),'page');
}
async function edit(path){
 const p=path?await api('page?path='+encodeURIComponent(path)):{path:'',title:'',body:'',meta:{},source:'cms',publish:false,version:0};
 begin(path||'Новая страница');
 const locked=p.source!=='cms';
 if(locked){
  node(panel,'p','Управляется из Obsidian/VsePsy','warn');
  button(panel,'Отвязать и редактировать локально',async()=>{
   if(confirm('Остановить синхронизацию этой страницы?')){
    await api('detach?path='+encodeURIComponent(path)+'&version='+p.version,'POST');await edit(path)
   }
  });
 }
 const box=node(panel,'fieldset');box.disabled=locked;
 input(box,p,'path','Адрес · /page/').readOnly=!!path;
 input(box,p,'title','Заголовок');
 const body=input(box,p,'body','Текст · Markdown','area');
 const file=node(box,'input');file.type='file';file.accept='image/jpeg,image/png,image/webp';
 file.onchange=action(async()=>{
  if(!file.files[0])return;
  const result=await api('media','POST',file.files[0]);
  body.setRangeText('![Фото]('+result.src+')',body.selectionStart,body.selectionEnd,'end');p.body=body.value;
 });
 input(box,p.meta,'description','Описание');
 input(box,p.meta,'noindex','Скрыть от поисковиков','checkbox');
 input(box,p,'publish','Опубликовано','checkbox');
 if(!locked)button(panel,'Сохранить страницу',async()=>{
  const {source,...data}=p;
  await api('page','PUT',data);await pages();notify('Страница сохранена');
 },'primary');
}
async function open(){
 $('#login').hidden=true;$('#workspace').hidden=false;$('#logout').hidden=false;
 $('#identity').textContent=location.host;await tab('brand');
}
$('#login').onsubmit=action(async event=>{
 const data=Object.fromEntries(new FormData(event.target));
 await api('login','POST',data);event.target.reset();await open();
});
$('#logout').onclick=action(async()=>{await api('logout','POST');location.reload()});
$('#pages').onclick=action(pages);
$('#requests').onclick=action(async()=>{begin('Заявки');for(const r of await api('requests'))node(panel,'p',r.created.slice(0,10)+' · '+r.contact)});
for(const [id,[name]] of Object.entries(groups))button($('nav'),name,()=>tab(id));
api('settings').then(open).catch(()=>{});

$('#members').onclick=action(showMembers);
async function showMembers(){
 const rows=await api('members');
 begin('Пользователи');
 node(panel,'p','Вход в личный кабинет по адресу /my-account/. Передайте временный пароль лично и попросите сменить его после входа.');
 const form=node(panel,'form');
 const login=node(node(form,'label','Логин · 3–48 символов, строчные латинские буквы и цифры'),'input');
 login.required=true;login.pattern='[a-z0-9]{3,48}';login.autocomplete='off';
 const pass=node(node(form,'label','Временный пароль · от 12 символов'),'input');
 pass.type='password';pass.required=true;pass.minLength=12;pass.maxLength=256;pass.autocomplete='new-password';
 node(form,'button','Создать кабинет','primary');
 form.onsubmit=action(async()=>{
  await api('members','POST',{username:login.value,password:pass.value});
  form.reset();await showMembers();notify('Кабинет создан');
 });
 for(const row of rows){
  const item=node(panel,'p',row.username+' ');
  if(row.enabled)button(item,'Отключить',async()=>{
   if(!confirm('Отключить '+row.username+' и завершить все сеансы? Включить обратно из панели нельзя.'))return;
   await api('members/'+row.username+'/disable','POST');await showMembers();
  });
  else node(item,'small','Доступ отключён');
 }
}
