/* الصفحة الرئيسية: المرشد حَبّوب ونافذة الإعدادات.
   نص ثابت مكتوب مسبقاً (لا يستدعي أي نموذج)، والإعدادات مشتركة مع صفحات النظام عبر rc:appearance. */
(function () {
  const PREFS_KEY = "rc:appearance";
  const prefs = { art: true, motion: true, guide: true };
  try { Object.assign(prefs, JSON.parse(localStorage.getItem(PREFS_KEY) || "{}")); } catch (e) { /* إعدادات تالفة: نستخدم الافتراضي */ }

  const TEXT = {
    ar: {
      name: "حَبّوب",
      hello: "أهلاً، أنا حَبّوب. أرافقك في RecallCraft. ماذا تحب أن تعرف؟",
      topics: { story: "كيف نحمي القرار؟", what: "ماذا يفعل النظام؟", how: "كيف أجرّب؟" },
      what: "يقرأ بلاغ سحب الدواء، ويجد الدفعة المسحوبة في مخزون الفروع، ويعلّقها بعد موافقتك. ثم يقترح نقل بديل سليم يبدأ بالأقرب انتهاءً، حتى لا يبقى المريض بلا دواء.",
      how: "تحب ترى النتيجة أولاً؟ شاهد مثالاً جاهزاً للقراءة. وحين تكون جاهزاً، جرّب بنفسك في مركز البلاغات: اختر مثال «بلاغ مكتمل» أو الصق بلاغك، ثم وافق على التعليق وعلى خطة النقل.",
      openCenter: "جرّب بنفسك", openExample: "شاهد مثالاً جاهزاً",
      storyIntro: "Claude ذكي، لكن الذكي قد يخطئ. لذلك وضعنا حوله قيوداً، كل قيد يغلق باباً قد يأتي منه خطأ.",
      story: [
        ["لكل مرحلة أدواتها", "في مرحلة قراءة البلاغ لا يستطيع الوكيل إرسال أي تنبيه. أداة الإرسال تُفتح في مرحلة التنفيذ فقط، بعد موافقتك."],
        ["أرِني أين كُتب", "كل معلومة يستخرجها من البلاغ تحتاج اقتباساً حرفياً منه، والكود يتأكد أنه موجود فعلاً. لا تشغيلات مخترعة."],
        ["لا أرقام من الخيال", "يفحص الكود كل رقم في ملخص الوكيل، وإن وجد رقماً غير موجود في القضية أعاد الملخص ليُكتب من جديد."],
        ["موافقتان بشريتان", "الأولى لتعليق الأسطر المطابقة، والثانية لاعتماد خطة النقل. من دونهما لا يتحرك شيء."],
        ["مدقق للخطة", "يُفحص كل سطر: الكمية، والمستحضر نفسه بالتركيز والشكل، وتشغيلة سليمة بصلاحية كافية، والأقرب انتهاءً أولاً، ولا يُفرَّغ المصدر. ثم يراجعها مراجع ثانٍ."],
        ["بصمة المخزون", "نأخذ بصمة للمخزون لحظة موافقتك. إن تغيّر قبل التنفيذ يتوقف كل شيء ويطلب موافقة جديدة."],
        ["العنوان من الكود", "الوكيل لا يختار لمن يرسل. العنوان يأتي من دفتر الفروع، وللفروع الموجودة في الخطة المعتمدة فقط."],
        ["البلاغ قد يكون فخاً", "الأوامر المكتوبة داخل البلاغ تُعامل كنص لا كتعليمات، والروابط تُفحص، والبلاغ الطويل جداً يُرفض. وصدّ مختبر الهجمات الهجمات التسع كلها."],
        ["تحقق من الخارج", "يؤكد RxNorm هوية الدواء وتركيزه، ويبحث openFDA عن سحب رسمي للتشغيلة نفسها."],
        ["سجل لا يُمحى", "كل خطوة تُكتب في سجل، وكل سطر فيه مربوط بما قبله ببصمة، فيظهر أي تعديل لاحق."]
      ],
      storyEnd: "الخلاصة: Claude يفكّر ويقترح، والكود يتحقق، وأنت تقرّر.",
      next: "التالي", prev: "السابق", back: "رجوع", step: (i, n) => `${i} من ${n}`,
      hide: "إخفاء حَبّوب", toggle: "افتح حَبّوب",
      settings: "الإعدادات", close: "إغلاق",
      prefGuide: "المرشد حَبّوب", prefMotion: "الحركة", prefArt: "الرسومات التوضيحية في مركز البلاغات",
      prefNote: "تُحفظ على هذا الجهاز وتنطبق على كل صفحات RecallCraft. ويُحترم إعداد تقليل الحركة في النظام."
    },
    en: {
      name: "Habboub",
      hello: "Hi, I'm Habboub, your RecallCraft guide. What would you like to know?",
      topics: { story: "How do we protect the decision?", what: "What does it do?", how: "How do I try it?" },
      what: "It reads a drug recall notice, finds the recalled lot in branch stock, and quarantines it after your approval. Then it proposes a transfer of a clean replacement, earliest expiry first, so no patient is left without medicine.",
      how: "Want to see the result first? Read a worked example. When you're ready, try it yourself in the Recall Center: pick the “بلاغ مكتمل” sample or paste your own notice, then approve the quarantine and the transfer plan.",
      openCenter: "Try It Yourself", openExample: "See a Worked Example",
      storyIntro: "Claude is smart, but smart can still be wrong. So we put guardrails around it, and each one closes a door a mistake could come through.",
      story: [
        ["Each stage has its own tools", "While reading the notice, the agent cannot send any alert. The send tool only opens in the execution stage, after your approval."],
        ["Show me where it says that", "Every field it extracts needs a verbatim quote from the notice, and the code checks that quote is really there. No invented lots."],
        ["No made-up numbers", "The code checks every number in the agent's summary. A number that is not in the case sends the summary back to be rewritten."],
        ["Two human approvals", "One to quarantine the matched rows, one to approve the transfer plan. Without them nothing moves."],
        ["A plan checker", "Every line is checked: quantity, the exact same product, strength and form, a clean lot with enough shelf life, earliest expiry first, and the source is never drained. Then a second reviewer reads it."],
        ["Stock fingerprint", "We fingerprint the stock the moment you approve. If it changes before execution, everything stops and asks for a fresh approval."],
        ["The address comes from code", "The agent never chooses who gets an alert. The address comes from the branch book, and only for branches in the approved plan."],
        ["The notice may be a trap", "Commands written inside a notice are treated as text, not instructions. Links are checked and oversized notices are rejected. The Attack Lab blocked all nine attacks."],
        ["Checked against outside sources", "RxNorm confirms the drug and its strength, and openFDA looks for an official recall of the same lot."],
        ["A log that can't be rewritten", "Every step is logged, and each entry is chained to the one before it by a hash, so any later edit shows."]
      ],
      storyEnd: "In short: Claude thinks and proposes, the code verifies, and you decide.",
      next: "Next", prev: "Back", back: "Back", step: (i, n) => `${i} of ${n}`,
      hide: "Hide Habboub", toggle: "Open Habboub",
      settings: "Settings", close: "Close",
      prefGuide: "Habboub the guide", prefMotion: "Motion", prefArt: "Illustrations in the Recall Center",
      prefNote: "Saved on this device and applied on every RecallCraft page. Your system's reduced-motion setting is respected."
    }
  };

  const root = document.documentElement;
  const lang = () => (root.getAttribute("lang") === "ar" ? "ar" : "en");
  const t = () => TEXT[lang()];
  const esc = (v) => String(v).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  // ---------- الأنماط ----------
  const style = document.createElement("style");
  style.textContent = `
  #rc-guide{position:fixed;bottom:18px;left:18px;z-index:40;display:flex;align-items:flex-end;gap:8px;max-width:min(380px,calc(100vw - 36px));font-family:inherit}
  #rc-guide .rc-mascot{flex:none;width:76px;height:76px;border:0;background:none;padding:0;cursor:pointer}
  #rc-guide .hb{width:76px;height:auto;overflow:visible}
  #rc-guide .rc-panel{background:#fff;border:1px solid #c9e1d6;border-radius:18px;box-shadow:0 10px 30px rgba(0,69,53,.14);padding:14px 16px 14px;position:relative;margin-bottom:14px;line-height:1.75;color:#191C1B;font-size:14.5px}
  #rc-guide .rc-panel b.rc-name{display:block;color:#006547;font-size:15.5px;margin-bottom:2px}
  #rc-guide .rc-x{position:absolute;top:6px;inset-inline-end:6px;width:30px;height:30px;border-radius:50%;border:0;background:none;color:#506f65;cursor:pointer;font-size:18px;line-height:1}
  #rc-guide .rc-x:hover{background:#eef6f2}
  #rc-guide .rc-chips{display:flex;flex-direction:column;gap:6px;margin-top:10px}
  #rc-guide .rc-chip{text-align:start;border:1px solid #c9e1d6;background:#f4faf7;color:#004535;border-radius:12px;padding:7px 11px;cursor:pointer;font:inherit;font-weight:600}
  #rc-guide .rc-chip:hover{background:#e3f2ea}
  #rc-guide .rc-row{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:12px}
  #rc-guide .rc-btn{border:1px solid #c9e1d6;background:#fff;color:#004535;border-radius:999px;padding:5px 13px;cursor:pointer;font:inherit;font-weight:600;font-size:13.5px;text-decoration:none;display:inline-flex}
  #rc-guide .rc-btn.primary{background:#004535;color:#fff;border-color:#004535}
  #rc-guide .rc-btn[disabled]{opacity:.45;cursor:default}
  #rc-guide .rc-step{font-size:12.5px;color:#506f65}
  #rc-guide .rc-dots{display:flex;gap:4px;margin-top:8px}
  #rc-guide .rc-dots i{width:7px;height:7px;border-radius:50%;background:#d4e4dd}
  #rc-guide .rc-dots i.on{background:#00805f}
  #rc-guide h4{margin:0 0 2px;color:#004535;font-size:15px;font-weight:700}
  #rc-guide .rc-links{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
  #rc-guide.rc-closed .rc-panel{display:none}
  .rc-hide-guide #rc-guide{display:none}
  #rc-guide .float{animation:rcFloat 3.9s ease-in-out infinite}
  #rc-guide .eyes{transform-box:fill-box;transform-origin:center;animation:rcBlink 4.4s infinite}
  @keyframes rcFloat{50%{transform:translateY(-3px)}}@keyframes rcBlink{0%,93%,100%{transform:scaleY(1)}96%{transform:scaleY(.08)}}
  .rc-calm *,.rc-calm *::before,.rc-calm *::after{animation:none!important;transition:none!important;scroll-behavior:auto!important}
  @media(prefers-reduced-motion:reduce){#rc-guide *{animation:none!important}}
  @media(max-width:520px){#rc-guide{bottom:10px;left:10px;max-width:calc(100vw - 20px)}#rc-guide .rc-mascot,#rc-guide .hb{width:58px;height:58px}#rc-guide .rc-panel{font-size:13.5px;padding:12px 14px}}
  @media(max-width:759px){#rc-guide .rc-panel{max-height:52vh;overflow:auto}}
  #rc-settings{border:1px solid #d4e4dd;border-radius:18px;padding:0;max-width:420px;width:calc(100% - 32px)}
  #rc-settings::backdrop{background:rgba(25,28,27,.4)}
  #rc-settings .rc-s-head{display:flex;align-items:center;justify-content:space-between;padding:14px 18px;border-bottom:1px solid #d4e4dd;font-weight:700;color:#004535;font-size:17px}
  #rc-settings .rc-s-body{padding:12px 18px 18px;display:flex;flex-direction:column;gap:8px;line-height:1.7}
  #rc-settings label{display:flex;align-items:center;gap:10px;border:1px solid #d4e4dd;border-radius:12px;padding:9px 12px;cursor:pointer}
  #rc-settings input{width:18px;height:18px;accent-color:#004535}
  #rc-settings p{color:#506f65;font-size:13px;margin:4px 0 0}
  #rc-settings .rc-s-x{border:0;background:none;font-size:20px;cursor:pointer;color:#506f65;width:32px;height:32px;border-radius:50%}
  `;
  document.head.appendChild(style);

  // ---------- الإعدادات ----------
  function applyPrefs() {
    root.classList.toggle("rc-hide-guide", !prefs.guide);
    root.classList.toggle("rc-calm", !prefs.motion);
  }
  function savePrefs() {
    try { localStorage.setItem(PREFS_KEY, JSON.stringify(prefs)); } catch (e) { /* التخزين ممنوع: نكمل بلا حفظ */ }
    applyPrefs();
  }
  const dialog = document.createElement("dialog");
  dialog.id = "rc-settings";
  document.body.appendChild(dialog);
  function renderSettings() {
    const x = t();
    dialog.setAttribute("aria-label", x.settings);
    dialog.innerHTML = `<div class="rc-s-head"><span>${esc(x.settings)}</span><button type="button" class="rc-s-x" data-close aria-label="${esc(x.close)}">×</button></div>
      <div class="rc-s-body">
        ${["guide", "motion", "art"].map((k) => `<label><input type="checkbox" data-pref="${k}" ${prefs[k] ? "checked" : ""}>${esc(x["pref" + k[0].toUpperCase() + k.slice(1)])}</label>`).join("")}
        <p>${esc(x.prefNote)}</p></div>`;
  }
  dialog.addEventListener("change", (e) => {
    const key = e.target.dataset.pref;
    if (!key) return;
    prefs[key] = e.target.checked;
    savePrefs();
    if (key === "guide" && prefs.guide) { view = "home"; open = true; renderGuide(); }
  });
  dialog.addEventListener("click", (e) => { if (e.target.closest("[data-close]") || e.target === dialog) dialog.close(); });
  const settingsBtn = document.getElementById("open-settings");
  if (settingsBtn) settingsBtn.addEventListener("click", () => { renderSettings(); dialog.showModal(); });

  // ---------- حَبّوب ----------
  const box = document.createElement("aside");
  box.id = "rc-guide";
  document.body.appendChild(box);
  // يبدأ مفتوحاً على الشاشات العريضة فقط، ويتذكر اختيارك خلال الزيارة
  let view = "home", step = 0, open = window.innerWidth >= 1024, scrollStart = null;
  try { const saved = sessionStorage.getItem("rc:guide-open"); if (saved !== null) open = saved === "1"; } catch (e) { /* بلا حفظ */ }

  function panel() {
    const x = t();
    if (view === "what" || view === "how") {
      const links = view === "how" ? `<div class="rc-links"><a class="rc-btn primary" href="live.html">${esc(x.openCenter)}</a><button type="button" class="rc-btn" data-example>${esc(x.openExample)}</button></div>` : "";
      return `<p>${esc(x[view])}</p>${links}<div class="rc-row"><button type="button" class="rc-btn" data-go="home">${esc(x.back)}</button></div>`;
    }
    if (view === "story") {
      const total = x.story.length + 2; // المقدمة + القيود + الخلاصة
      let body;
      if (step === 0) body = `<p>${esc(x.storyIntro)}</p>`;
      else if (step === total - 1) body = `<p><b>${esc(x.storyEnd)}</b></p>`;
      else { const [title, text] = x.story[step - 1]; body = `<h4>${step}. ${esc(title)}</h4><p>${esc(text)}</p>`; }
      const dots = Array.from({ length: total }, (_, i) => `<i class="${i === step ? "on" : ""}"></i>`).join("");
      return `${body}<div class="rc-dots" aria-hidden="true">${dots}</div>
        <div class="rc-row"><button type="button" class="rc-btn" data-step="-1">${esc(step === 0 ? x.back : x.prev)}</button>
        <span class="rc-step">${esc(x.step(step + 1, total))}</span>
        ${step === total - 1 ? `<button type="button" class="rc-btn primary" data-go="home">${esc(x.back)}</button>` : `<button type="button" class="rc-btn primary" data-step="1">${esc(x.next)}</button>`}</div>`;
    }
    return `<p>${esc(x.hello)}</p><div class="rc-chips">${Object.entries(x.topics).map(([k, v]) => `<button type="button" class="rc-chip" data-go="${k}">${esc(v)}</button>`).join("")}</div>`;
  }
  function renderGuide() {
    const x = t();
    box.setAttribute("aria-label", x.name);
    box.classList.toggle("rc-closed", !open);
    scrollStart = open ? (scrollStart === null ? window.scrollY : scrollStart) : null;
    box.innerHTML = `<button type="button" class="rc-mascot" data-toggle aria-expanded="${open}" aria-label="${esc(x.toggle)}">${window.RC ? window.RC.mascot(view === "story" ? "turn" : "look") : ""}</button>
      <div class="rc-panel" role="region" aria-live="polite"><button type="button" class="rc-x" data-hide aria-label="${esc(x.hide)}">×</button><b class="rc-name">${esc(x.name)}</b>${panel()}</div>`;
  }
  box.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.hasAttribute("data-example")) {
      const modal = document.getElementById("sample-recall-modal");
      if (modal) modal.showModal();
      return;
    }
    if (b.hasAttribute("data-toggle")) {
      open = !open;
      scrollStart = open ? window.scrollY : null; // نقطة البداية لحظة الفتح
      try { sessionStorage.setItem("rc:guide-open", open ? "1" : "0"); } catch (err) { /* بلا حفظ */ }
    }
    else if (b.hasAttribute("data-hide")) { prefs.guide = false; savePrefs(); return; }
    else if (b.dataset.go) { view = b.dataset.go; step = 0; }
    else if (b.dataset.step) {
      const next = step + Number(b.dataset.step);
      if (next < 0) view = "home"; else step = next;
    }
    renderGuide();
  });

  window.addEventListener("rc:lang", () => { renderGuide(); if (dialog.open) renderSettings(); });
  // على الموبايل تغطي الفقاعة المفتوحة أزرار الصفحة، فتنطوي عند التمرير
  window.addEventListener("scroll", () => {
    if (!open || window.innerWidth >= 760) { scrollStart = null; return; }
    if (scrollStart === null) { scrollStart = window.scrollY; return; }
    if (Math.abs(window.scrollY - scrollStart) > 80) { open = false; scrollStart = null; renderGuide(); }
  }, { passive: true });
  window.addEventListener("storage", (e) => {
    if (e.key !== PREFS_KEY) return;
    try { Object.assign(prefs, JSON.parse(e.newValue || "{}")); } catch (err) { return; }
    applyPrefs();
  });
  applyPrefs();
  renderGuide();
})();
