/* الشعار والمرشد حَبّوب: مصدر واحد لكل الصفحات (index و live و branch). */
(function () {
  const logo=`<svg viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" rx="13" fill="#00533d"/><g transform="rotate(42 20 20)"><rect x="13" y="5" width="14" height="30" rx="7" fill="#fbfff8"/><path d="M13 21H27V28A7 7 0 0 1 13 28Z" fill="#6fe6b1"/><path d="M13 20H27" stroke="#00533d" stroke-width="2"/></g><path d="M28 27h9m-4.5-4.5v9" stroke="#fff" stroke-width="2.5" stroke-linecap="round"/></svg>`;
  function mascot(mood){
const done=mood==='done',clip=done||mood==='turn';
return `<svg viewBox="0 0 116 112" class="hb" aria-hidden="true">
<defs><linearGradient id="cream" x1="0" y1="0" x2="1" y2=".6"><stop stop-color="#fff"/><stop offset=".65" stop-color="#fff3d9"/><stop offset="1" stop-color="#f4cca1"/></linearGradient></defs>
<ellipse cx="60" cy="105" rx="27" ry="4" fill="#035741" opacity=".13"/><g class="${clip?'':'float'}" stroke="#003f33" stroke-width="3" stroke-linejoin="round" stroke-linecap="round">
<path d="M32 60Q23 66 15 52M85 62Q98 72 103 57" fill="none"/><g fill="#008365"><circle cx="103" cy="56" r="5"/><circle cx="15" cy="51" r="5"/></g>
<rect x="30" y="9" width="56" height="90" rx="28" fill="url(#cream)"/>
<path d="M30 55H86V71A28 28 0 0 1 30 71Z" fill="#018461"/>
<path d="M30 55h14l11 18v25Q31 96 30 72ZM86 55H72L61 73V98Q85 96 86 72Z" fill="white" stroke-width="2.6"/>
<rect x="67" y="70" width="13" height="7" rx="2" fill="#a9efdb" stroke-width="1.6"/>
<g class="eyes" fill="#142e27" stroke="none"><ellipse cx="45" cy="36" rx="4.5" ry="6"/><ellipse cx="68" cy="36" rx="4.5" ry="6"/><g fill="white"><circle cx="44" cy="34" r="1.6"/><circle cx="67" cy="34" r="1.6"/></g></g>
<g fill="#fbad90" stroke="none"><ellipse cx="38" cy="44" rx="5" ry="3"/><ellipse cx="76" cy="44" rx="5" ry="3"/></g><path d="M52 44q5 ${mood==='ask'?-4:7} 10 0M40 26q4-4 9-2M64 24q5-2 9 2" fill="none" stroke-width="2.5"/>
${clip?`<g transform="rotate(-9 20 69)" stroke-width="2.2"><rect x="5" y="54" width="32" height="40" rx="4" fill="#ffc56b"/><rect x="9" y="59" width="24" height="31" rx="2" fill="#fff"/><rect x="14" y="51" width="14" height="10" rx="3" fill="#75d9b3"/><path d="M14 68h13M14 73h8"/><rect x="14" y="78" width="7" height="7" rx="1" fill="#fff"/>${done?'<path d="M14 79l5 5 12-12" fill="none" stroke="#00965d" stroke-width="4"/>':''}</g>`:''}
${mood==='look'?'<circle cx="27" cy="47" r="16" fill="#b6f1ef" fill-opacity=".65"/><path d="M17 60 6 75" stroke-width="7"/>':''}
${mood==='ask'?'<text x="94" y="29" stroke="none" fill="#ae5208" font-size="28" font-weight="800">?</text>':''}
</g></svg>`}
  const stateNames={matching:'تحليل البلاغ',needs_clarification:'بحاجة لتوضيح',awaiting_confirmation:'مراجعة المطابقة',planning:'إعداد الخطة',awaiting_plan_approval:'اعتماد الخطة',executing:'إعداد مهام الفروع',awaiting_receipt:'بانتظار الاستلام',closed:'مغلقة'};
  const stateName=k=>stateNames[k]||k;
  const placeName=x=>x==='Warehouse'?'المستودع':String(x).replace(/^Branch /,'الفرع ');
// كل رسالة رفض من الخادم تتحول لجملة عربية: ماذا حدث، ولماذا، وماذا تفعل.
  const errorHelp=[
  [/agent is still working/,'الوكيل ما زال يعمل على هذه القضية. انتظر حتى ينتهي، ثوانٍ عادةً، ثم أعد المحاولة.'],
  [/action needs state (\w+), case is in (\w+)/,m=>`لم يُنفَّذ الإجراء لأن القضية انتقلت إلى مرحلة «${stateName(m[2])}»، وهذا الإجراء يخص مرحلة «${stateName(m[1])}». حدّث الصفحة لترى آخر وضع.`],
  [/plan changed since you reviewed it/,'تغيّرت الخطة بعد أن فتحتها، فلم نعتمد النسخة القديمة. راجع النسخة الجديدة ثم قرّر.'],
  [/excluded rows cannot be confirmed/,'اخترت سطراً مستبعداً، أي منتجاً أو تركيزاً أو شكلاً مختلفاً عن البلاغ. المستبعد لا يُعلَّق. أزل اختياره ثم أكّد.'],
  [/unknown row_ref/,'أحد الأسطر المختارة لم يعد في نتيجة المطابقة، ربما لأن ملف المخزون تغيّر. حدّث الصفحة وراجع الأسطر.'],
  [/max_qty value must be a positive integer/,'سقف الكمية يجب أن يكون عدداً صحيحاً من العلب، 1 أو أكثر.'],
  [/unknown plan line/,'هذا السطر لم يعد في الخطة الحالية. حدّث الصفحة وراجع الخطة الجديدة.'],
  [/(.+) is not a destination of the plan/,m=>`${placeName(m[1])} ليس وجهة في الخطة المعتمدة، فلا توجد شحنة ليستلمها.`],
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
  window.RC = { logo, mascot, explainError };
})();
