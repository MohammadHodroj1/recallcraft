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
