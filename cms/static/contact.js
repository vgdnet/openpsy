document.querySelector('#contact').onsubmit=async event=>{
 event.preventDefault();
 const form=event.target;
 const response=await fetch('/forms/contact',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({contact:form.elements.contact.value})});
 form.querySelector('output').textContent=response.ok?'Заявка получена':'Не удалось отправить заявку';
 if(response.ok) form.reset();
};
