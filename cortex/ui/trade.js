const el=id=>document.getElementById(id), box=document.querySelector('article');
const txt=(en,fr)=>el('lang').value==='FR'?fr:en;
function reset(){
 box.hidden=true;el('state').textContent='';
 el('title').textContent=txt('Weekly trade review','Bilan commercial hebdomadaire');
 el('intro').textContent=txt('Ontario · Retail · Office  /  W40 → W41 · 2026','Ontario · Détail · Bureau  /  S40 → S41 · 2026');
 el('label').textContent=txt('Ask about promotion results or stockouts. Use synthetic questions only.','Question sur la promotion ou les ruptures. Données fictives uniquement.');
 el('go').textContent=txt('Review','Analyser');
 el('trade').textContent=txt('Did the promotion earn more?','La promotion a-t-elle rapporté davantage ?');
 el('stock').textContent=txt('Compare stockouts','Comparer les ruptures de stock');
 el('q').value=el('trade').textContent;
}
el('lang').onchange=reset;reset();
for(const id of ['trade','stock'])el(id).onclick=()=>{el('q').value=el(id).textContent;el('q').form.requestSubmit()};
document.querySelector('form').onsubmit=async e=>{
 e.preventDefault();box.hidden=true;el('tiles').replaceChildren();el('state').textContent='…';
 document.querySelectorAll('input,button,select').forEach(n=>n.disabled=true);
 try{
 const r=await fetch('/review',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:el('q').value,language:el('lang').value.toLowerCase()})});
 if(!r.ok)throw Error(r.status===403?txt('Access denied','Accès refusé'):r.status===400?txt('Choose a supported question','Choisissez une question proposée'):txt('Review unavailable','Bilan indisponible'));
 const x=await r.json();
 el('scope').textContent=x.scope+' · '+x.weeks.join(' → ');
 const names={sales_pct:['Sales','Ventes','%'],profit_cad:['Gross profit','Bénéfice brut',' CAD'],margin_bps:['Margin','Marge',' bps'],stockout_pp:['Stockouts','Ruptures',' pp'],sales_effect_cad:['Sales effect','Effet des ventes',' CAD'],rate_effect_cad:['Rate effect','Effet du taux',' CAD']};
 for(const [k,v] of Object.entries(x.changes)){
 const s=document.createElement('section'),b=document.createElement('strong'),[a,f,u]=names[k];
 s.textContent=txt(a,f);b.textContent=v===null?'—':new Intl.NumberFormat(txt('en-CA','fr-CA'),{signDisplay:'exceptZero',maximumFractionDigits:2}).format(v)+u;
 s.append(b);el('tiles').append(s)}
 el('basis').replaceChildren();
 if(x.basis){
   for(const [i,row] of x.basis.entries()){
     const line=document.createElement('div');
     line.textContent=x.weeks[i]+' · '+txt('Sales','Ventes')+' '+row.sales_cad.toLocaleString()+' CAD · '+txt('Profit','Bénéfice')+' '+row.profit_cad.toLocaleString()+' CAD · '+txt('Stockouts','Ruptures')+' '+row.stockout_pct+'%';
     el('basis').append(line);
   }
   const formula=document.createElement('p');
   formula.textContent=txt('Sales effect = change in sales × prior margin. Rate effect = profit change − sales effect.','Effet des ventes = variation des ventes × marge initiale. Effet du taux = variation du bénéfice − effet des ventes.');
   el('basis').append(formula);
 }
 el('note').textContent=x.answer;document.querySelector('footer').textContent=[x.owner,x.release,x.origin,r.headers.get('x-decision-id')].join(' · ');
 el('state').textContent='';box.hidden=false
 }catch(err){el('state').textContent=err.message}
 finally{document.querySelectorAll('input,button,select').forEach(n=>n.disabled=false)}
}
