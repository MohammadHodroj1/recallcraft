/* الشعار والمرشد حَبّوب: مصدر واحد لكل الصفحات (index و live و branch). */
(function () {
  const logo=`<svg class="mark" viewBox="0 0 64 64" aria-hidden="true"><defs><linearGradient id="rcG1" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#12a077"/><stop offset="1" stop-color="#03503a"/></linearGradient><linearGradient id="rcG2" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#ffdc94"/><stop offset="1" stop-color="#e3a64a"/></linearGradient><linearGradient id="rcG3" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#1f4a7a"/><stop offset="1" stop-color="#0a1c33"/></linearGradient></defs><rect class="mk-tile" width="64" height="64" rx="17" fill="url(#rcG1)"/><rect class="mk-edge" x=".75" y=".75" width="62.5" height="62.5" rx="16.3" fill="none" stroke="#fff" stroke-opacity=".16" stroke-width="1.5"/><rect x="15.5" y="11" width="13" height="42" rx="6.5" fill="#fff"/><path d="M15.5 31h13v15.5a6.5 6.5 0 0 1-13 0Z" fill="url(#rcG2)"/><path d="M28.5 14.5h7.5a9.8 9.8 0 0 1 0 19.6h-4.5" fill="none" stroke="#fff" stroke-width="6.5" stroke-linecap="round"/><path d="M37.5 27.8l-6.3 6.3 6.3 6.3" fill="none" stroke="#fff" stroke-width="4.6" stroke-linecap="round" stroke-linejoin="round"/><path d="M38.5 37.5 48.5 50.5" stroke="#fff" stroke-width="6.5" stroke-linecap="round"/></svg>`;
  const wordmark=`<span class="wm"><b>Recall<em>Craft</em></b><span class="ar">ريكول كرافت</span></span>`;
  function mascot(mood){
const done=mood==='done',clip=done||mood==='turn';
return `<svg viewBox="0 0 116 112" class="hb" aria-hidden="true">
<defs><linearGradient id="cream" x1="0" y1="0" x2="1" y2=".6"><stop stop-color="#fff"/><stop offset=".65" stop-color="#fff3d9"/><stop offset="1" stop-color="#f4cca1"/></linearGradient><linearGradient id="hbNavy" x1="0" y1="0" x2=".4" y2="1"><stop stop-color="#3a6aa6"/><stop offset="1" stop-color="#1c3a63"/></linearGradient><linearGradient id="hbGold" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#fff0c2"/><stop offset=".45" stop-color="#f2c56a"/><stop offset="1" stop-color="#b9842f"/></linearGradient></defs>
<ellipse cx="60" cy="105" rx="27" ry="4" fill="#035741" opacity=".13"/><g class="${clip?'':'float'}" stroke="#003f33" stroke-width="3" stroke-linejoin="round" stroke-linecap="round">
<path d="M32 60Q23 66 15 52M85 62Q98 72 103 57" fill="none"/><g fill="#008365"><circle cx="103" cy="56" r="5"/><circle cx="15" cy="51" r="5"/></g>
<rect x="30" y="9" width="56" height="90" rx="28" fill="url(#cream)"/>
<path class="hb-band" d="M30 55H86V71A28 28 0 0 1 30 71Z" fill="#018461"/>
<path class="hb-coat" d="M30 55h14l11 18v25Q31 96 30 72ZM86 55H72L61 73V98Q85 96 86 72Z" fill="white" stroke-width="2.6"/><g class="hb-night" display="none" fill="none" stroke="url(#hbGold)" stroke-width="1.9"><path d="M42.6 57.6l10.1 16.2V95.6M73.4 57.6 63.3 73.8V95.6"/><path d="M33.2 72.5Q34 92 52.6 95.4M82.8 72.5Q82 92 63.4 95.4" stroke-width="1.4" opacity=".8"/></g>
<rect class="hb-pocket" x="67" y="70" width="13" height="7" rx="2" fill="#a9efdb" stroke-width="1.6"/><g class="hb-night" display="none" stroke="none"><path d="M74.6 58.2a5.6 5.6 0 1 0 5.2 7.6 4.3 4.3 0 0 1-5.2-7.6z" fill="url(#hbGold)" stroke="#7a5310" stroke-width=".9"/><circle cx="72.6" cy="61.2" r=".9" fill="#fff"/><path d="M80.6 58.4l.5 1.1 1.1.5-1.1.5-.5 1.1-.5-1.1-1.1-.5 1.1-.5z" fill="#fff4cf"/></g>
<g class="eyes" fill="#142e27" stroke="none"><ellipse cx="45" cy="36" rx="4.5" ry="6"/><ellipse cx="68" cy="36" rx="4.5" ry="6"/><g fill="white"><circle cx="44" cy="34" r="1.6"/><circle cx="67" cy="34" r="1.6"/></g></g>
<g fill="#fbad90" stroke="none"><ellipse cx="38" cy="44" rx="5" ry="3"/><ellipse cx="76" cy="44" rx="5" ry="3"/></g><path d="M52 44q5 ${mood==='ask'?-4:7} 10 0M40 26q4-4 9-2M64 24q5-2 9 2" fill="none" stroke-width="2.5"/>
${clip?`<g transform="rotate(-9 20 69)" stroke-width="2.2"><rect x="5" y="54" width="32" height="40" rx="4" fill="#ffc56b"/><rect x="9" y="59" width="24" height="31" rx="2" fill="#fff"/><rect x="14" y="51" width="14" height="10" rx="3" fill="#75d9b3"/><path d="M14 68h13M14 73h8"/><rect x="14" y="78" width="7" height="7" rx="1" fill="#fff"/>${done?'<path d="M14 79l5 5 12-12" fill="none" stroke="#00965d" stroke-width="4"/>':''}</g>`:''}
${mood==='look'?'<circle class="hb-lens" cx="27" cy="47" r="16" fill="#b6f1ef" fill-opacity=".65"/><path class="hb-handle" d="M17 60 6 75" stroke-width="7"/>':''}
${mood==='ask'?'<text x="94" y="29" stroke="none" fill="#ae5208" font-size="28" font-weight="800">?</text>':''}
</g></svg>`}
  const stateNames={matching:'تحليل البلاغ',needs_clarification:'بحاجة لتوضيح',awaiting_confirmation:'مراجعة المطابقة',planning:'إعداد الخطة',awaiting_plan_approval:'اعتماد الخطة',executing:'إعداد مهام الفروع',awaiting_receipt:'بانتظار الاستلام',closed:'مغلقة'};
  const stateName=k=>stateNames[k]||k;
  const placeName=x=>x==='Warehouse'?'المستودع':String(x).replace(/^Branch /,'الفرع ');
// كل رسالة رفض من الخادم تتحول لجملة عربية: ماذا حدث، ولماذا، وماذا تفعل.
  const errorHelp=[
  [/branch reported again since/,'الفرع سجّل بلاغاً جديداً بعد ما فتحت النافذة. راجع آخر رقم وبعدها اعتمد الكمية.'],
  [/agent is still working/,'الوكيل ما زال يعمل على هذه القضية. انتظر حتى ينتهي، ثوانٍ عادةً، ثم أعد المحاولة.'],
  [/action needs state (\w+), case is in (\w+)/,m=>`لم يُنفَّذ الإجراء لأن القضية انتقلت إلى مرحلة «${stateName(m[2])}»، وهذا الإجراء يخص مرحلة «${stateName(m[1])}». حدّث الصفحة لترى آخر وضع.`],
  [/plan changed since you reviewed it/,'تغيّرت الخطة بعد أن فتحتها، فلم نعتمد النسخة القديمة. راجع النسخة الجديدة ثم قرّر.'],
  [/excluded rows cannot be confirmed/,'اخترت سطراً مستبعداً، أي منتجاً أو تركيزاً أو شكلاً مختلفاً عن البلاغ. المستبعد لا يُعلَّق. أزل اختياره ثم أكّد.'],
  [/unknown row_ref/,'أحد الأسطر المختارة لم يعد في نتيجة المطابقة، ربما لأن ملف المخزون تغيّر. حدّث الصفحة وراجع الأسطر.'],
  [/max_qty value must be a positive integer/,'سقف الكمية يجب أن يكون عدداً صحيحاً من العلب، 1 أو أكثر.'],
  [/unknown plan line/,'هذا السطر لم يعد في الخطة الحالية. حدّث الصفحة وراجع الخطة الجديدة.'],
  [/(.+) is not a destination of the plan/,m=>`${placeName(m[1])} ليس وجهة في الخطة المعتمدة، فلا توجد شحنة ليستلمها.`],
  [/accepted_qty must be a whole number from 0 to (\d+)/,m=>`اكتب عدد العلب السليمة من 0 إلى ${m[1]}. إذا وصل كل شي سليم، الفرع هو اللي يأكّد الاستلام الكامل.`],
  [/has not reported an issue/,'هذا الفرع لم يسجّل مشكلة. اعتماد كمية أقل يحتاج بلاغاً من الفرع أولاً.'],
  [/some branches have not been settled yet/,'لسا في فرع ما أكّد استلامه. قرار النقص بيجي بعد ما تُحسم كل الفروع.'],
  [/there is no open shortfall/,'لا يوجد نقص مفتوح في هذه القضية.'],
  [/no eligible source can cover a full pack/,'ما في مصدر مؤهل يغطّي حزمة كاملة (10 علب) من الناقص بهذه القيود. غيّر القيد، أو أغلق القضية مع تسجيل النقص.'],
  [/inventory changed since the plan was approved/,'تغيّر ملف المخزون بعد اعتماد الخطة، فما منقدر نحسب التعويض عليه بأمان. أغلق القضية مع تسجيل النقص وافتح قضية جديدة بالمخزون الحالي.'],
  [/compensation plan did not pass|already being carried out|there is no compensation plan/,'تعذّر تنفيذ الإجراء على خطة التعويض. حدّث الصفحة وراجع آخر وضع.'],
  [/was already sent/,'التنبيه انبعث أصلاً، فما في داعي لإعادة إرساله.'],
  [/resend limit reached/,'وصلت حد إعادة الإرسال لهذا الفرع. تواصل معه مباشرة، وافتح له رابط المهمة من هون.'],
  [/nothing to resume/,'لا يوجد ما يُستأنف في هذه المرحلة.'],
  [/case not found/,'لم نجد هذه القضية على الخادم. قد يكون الرابط غير صحيح.'],
  [/extra_text must be/,'اكتب التوضيح أولاً.'],
  [/unknown constraint type|value must be a non-empty string|note must be a string/,'القيد غير مفهوم. اختر نوع القيد من القائمة.'],
];
  function explainError(e){
  const msg=String(e?.message??e??'');
  for(const [re,out] of errorHelp){const m=msg.match(re);if(m)return typeof out==='function'?out(m):out}
  return msg;
}
// العلب التي اعتُمدت سليمة لفرع في جولة: العدد الذي اعتمده الصيدلي، أو كامل المطلوب إن أكّد الفرع
  const expectedAt=(plan,site)=>(plan||[]).filter(l=>l.to===site).reduce((a,l)=>a+l.qty,0);
  const acceptedAt=(c,site)=>!(c.received_sites||[]).includes(site)?0:(c.accepted_qty||{})[site]??expectedAt(c.plan,site);
// الخادم يرسل shortfalls جاهزة. هذا الحساب نفسه للمحاكاة المحلية (shortfall.list_shortfalls)
  function shortfalls(c){
  if(Array.isArray(c.shortfalls))return c.shortfalls;
  const rounds=[...(c.receipt_rounds||[]),c], first=rounds[0].plan||[], got=new Set(c.received_sites||[]);
  const waiting=new Set((c.plan||[]).map(l=>l.to).filter(s=>!got.has(s)));
  return [...new Set(first.map(l=>l.to))].filter(s=>!waiting.has(s)&&rounds.some(r=>(r.received_sites||[]).includes(s)))
    .map(site=>({site,missing_qty:expectedAt(first,site)-rounds.reduce((a,r)=>a+acceptedAt(r,site),0)})).filter(x=>x.missing_qty>0);
}
  const alertErrors={not_configured:'خدمة الإيميل غير مضبوطة على الخادم',recorded_mode:'التشغيل المسجّل لا يرسل إيميلات',auth_failed:'خادم الإيميل رفض تسجيل الدخول',
    recipient_refused:'خادم الإيميل رفض عنوان الفرع',connection_failed:'تعذّر الاتصال بخادم الإيميل',send_failed:'خادم الإيميل رفض الرسالة',unconfirmed:'انقطع الإرسال قبل ما نتأكّد إنه وصل'};
// التركيز يبقى مكانه بعد إعادة الرسم أو التعطيل المؤقت: نفس الزر، أو بديله بالصفة نفسها، أو عنوان الشاشة
  function focusKeeper(main){
    let held=null;
    return {
      save(){
        const a=document.activeElement; if(!a||a===main||!main.contains(a))return;
        const keys=['i','line','site','k'].filter(k=>a.dataset[k]!==undefined).map(k=>`[data-${k}="${CSS.escape(a.dataset[k])}"]`).join('')
          +(a.type==='radio'?`[value="${CSS.escape(a.value)}"]`:'');  // قبول واستبعاد يشتركان في السطر
        held={node:a,sel:a.id?'#'+CSS.escape(a.id):a.dataset.act||keys?(a.dataset.act?`[data-act="${CSS.escape(a.dataset.act)}"]`:'')+keys:''};
      },
      restore(){
        if(!held||main.inert)return;
        const h=held, now=document.activeElement; held=null;
        if(now&&now!==document.body&&now!==h.node&&now.isConnected)return;
        const next=h.node.isConnected?h.node:h.sel&&main.querySelector(h.sel);
        if(next&&!next.disabled){next.focus({preventScroll:true});return}
        const title=main.querySelector('h1,h2'); if(title){title.tabIndex=-1;title.focus({preventScroll:true})}
      }
    };
  }
  window.RC = { focusKeeper, shortfalls, acceptedAt, alertErrors, logo, wordmark, mascot, explainError };
})();
