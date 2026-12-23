/* Guided walk mockup: the Studio header, sub-navigation, Guide switch, hover
   definitions and the Glossary drawer, shared by every screen.
   Every value below is an example, from the Spec example trend-template-breakout
   and its run 4e0c5bef (2025-06-02 to 2025-06-30). */
(function(){
const STRAT=[['Overview.html','Overview'],['Universe.html','1 Universe'],['Alpha.html','2 Alpha'],['Portfolio.html','3 Portfolio'],['Risk.html','4 Risk'],['Execution.html','5 Execution'],['Anatomy.html','Rule language']];
const LANG=[['Anatomy.html','1 Parts of a rule'],['Reads.html','2 What a rule can read'],['Expressions.html','3 Expressions'],['Unknown.html','4 Unknown values'],['Evaluate.html','5 Check a real day'],['Order.html','6 Order and priority'],['WriteRule.html','7 Write a rule']];
const RUN=[['RunCheck.html','Run check'],['Results.html','Results'],['Trades.html','Trades']];

/* One glossary: the hovers and the drawer read the same text, so they never drift apart. */
const G={
 session:{t:'Session',d:'A day the market is open. Insight lifetimes, cooldowns and history fields count sessions, so weekends and holidays don’t count.',h:'This run has 20 sessions, 2025-06-02 to 2025-06-30. The first was skipped: its data wasn’t complete.',w:'Run check, Results, every timeline',s:'ADR 0015'},
 decision:{t:'Decision time',d:'SigmaRail decides 30 minutes before each session’s open, on data through the previous session’s close. Orders placed then fill at that session’s open.',h:'RBRK was chosen on the 06-02 close and bought at the 06-03 open.',w:'Every slot page, Why?',s:'ADR 0015'},
 member:{t:'Member',d:'A stock the Universe slot kept for this session. Only members and stocks you already hold go on to Alpha.',h:'50 members in every session: the query keeps its top 50 by RS rating.',w:'Universe',s:'ADR 0006'},
 rs:{t:'RS rating',d:'Relative strength rating: a 0–100 percentile of a stock’s price momentum over the past year, 6, 3 and 1 months, ranked against all stocks and ETFs. 99 is the strongest.',h:'Universe needs 80 or more; allocation buys the highest first; a1 sets confidence to RS ÷ 100.',w:'Universe, Alpha, Portfolio',s:'Field rs_rating'},
 atr:{t:'ATR (average true range)',d:'The average size of a day’s price range over 14 sessions, gaps included, here as a percent of the close. A volatile stock has a large ATR.',h:'The stop sits stop_atr = 2 ATRs below the entry price, and size is set so that distance risks 1% of the account.',w:'Portfolio, Risk',s:'Field atr_14_pct'},
 insight:{t:'Insight',d:'Alpha’s note that a stock shows a setup: a direction, how many sessions it lives, and an optional confidence and weight. It puts the stock in front of Portfolio. It buys nothing itself, and when it expires nothing is sold.',h:'a1 gives an up insight for 5 sessions when the stock makes a new 90-day high.',w:'Alpha, Portfolio',s:'ADR 0040'},
 setup:{t:'Setup',d:'The name of the pattern that opened a position. When a rule names none, its rule id is the setup.',h:'Every trade here has setup a1.',w:'Alpha, Trades',s:'ADR 0040'},
 candidate:{t:'Candidate',d:'A stock Portfolio looks at because it has a live insight. Portfolio rules read its insight as cand.',h:'21 candidates on 06-03, the first session.',w:'Portfolio',s:'ADR 0013'},
 target:{t:'Target',d:'How many shares, or what share of the account, Portfolio wants to hold after the allocation step has ranked and capped every wish.',h:'RBRK: p1 asked for 134.2 shares; the target was 134.',w:'Portfolio, Risk, Execution',s:'ADR 0013'},
 equity:{t:'Equity',d:'Cash plus holdings valued at the last close. Sizing reads the equity of the previous session.',h:'$100,000 at the start; $113,585 at the end.',w:'Portfolio, Results',s:'ADR 0015'},
 stop:{t:'Stop',d:'A price stored for a position. Here it is a note, not an order at the broker: a Risk rule compares the previous close with it, and the sale fills at the next open, often below the stop. Only an entry order with attach_stop places a real stop that can fill during the day.',h:'Entry − 2 ATR, moved up to the entry price at 2R. RBRK’s stop was $92.82; it sold at $87.51.',w:'Risk, Why?',s:'ADR 0015, ADR 0078'},
 r:{t:'R (R-multiple)',d:'A trade’s gain measured in units of its first risk: (last close − entry price) ÷ (entry price − first stop). 2R means the price rose twice as far as the stop sat below the entry.',h:'Stop to breakeven at 2R (r2); sell a third at 3R (r3).',w:'Risk, Why?',s:'ADR 0012'},
 cooldown:{t:'Cooldown',d:'A count of sessions stored for a stock after an exit. It blocks nothing by itself: it only makes sym.cooldown_active true, and only rules that read it change.',h:'r0 and r4 set 10 sessions. p1 reads it, so the strategy doesn’t buy the stock back while it runs.',w:'Risk, Portfolio',s:'ADR 0012'},
 pause:{t:'Pause entries',d:'Stops new buys and adds for a number of calendar days, not sessions. Positions already held are untouched.',h:'Not used in this strategy.',w:'Risk',s:'ADR 0033'},
 exposure:{t:'Exposure',d:'The share of the account invested. The room for new buys is the smaller of max_exposure and 1 − cash_buffer.',h:'max_exposure 100%, cash_buffer 0: room is 100% of equity.',w:'Portfolio',s:'ADR 0013'},
 maxpos:{t:'Most positions',d:'The most stocks held at once. A candidate that would go past it is skipped.',h:'max_positions = max_names = 6. It turned away 656 candidate-sessions in this run.',w:'Portfolio, Results',s:'ADR 0013'},
 overflow:{t:'Overflow',d:'What allocation does when new targets add up to more than the room. scale shrinks all new targets to fit. skip drops the first that doesn’t fit and every candidate after it, not only that one.',h:'scale. It never acted here: max_positions bound first.',w:'Portfolio',s:'ADR 0013'},
 once:{t:'Once per position',d:'A rule that fires at most once in the life of each position. Later sessions skip it.',h:'r2 and r3.',w:'Risk',s:'ADR 0012'},
 priority:{t:'Priority',d:'Rules run highest priority first. A terminal effect, such as an insight or selling everything, stops the lower rules for that stock in that session.',h:'Risk: r0 40, r1 30, r2 20, r3 10, r4 0.',w:'Alpha, Risk',s:'ADR 0006'},
 fill:{t:'Next-open fill',d:'A market order placed before the open fills at the open, plus slippage. The price the rule saw was the previous close, so the gap overnight is yours.',h:'RBRK: rule saw $87.55 on 06-10; the fill was $87.51 at the 06-11 open.',w:'Execution, Why?',s:'ADR 0015'},
 slippage:{t:'Slippage',d:'A cost charged against every fill, as a fraction of its price. It is a run setting, not part of the strategy.',h:'5 basis points (0.05%) in this run.',w:'Run check, Execution',s:'Run settings'},
 commission:{t:'Commission',d:'The fee per order. A run setting, so compare runs only when it matches.',h:'$0.005 a share, at least $1 an order: $16.81 in all.',w:'Run check, Results',s:'Run settings'},
 whole:{t:'Whole shares',d:'Targets are rounded down to whole shares, and a partial exit sells floor(shares × fraction). Half of one share sells nothing.',h:'RGC: p1 asked for 3.55 shares and bought 3. r3 sold 37 of 113.',w:'Portfolio, Risk, Execution',s:'Runtime'},
 unknown:{t:'Unknown',d:'A value the data doesn’t have. A condition that reads it is neither true nor false, and the rule doesn’t fire.',h:'R needs a first stop. Run 4e0c5bef shows r2 and r3 as unknown on the session the first stop was set; today Risk checks them again with the new stop, and they come out false.',w:'Every slot',s:'ADR 0003'},
 split:{t:'Split',d:'A company changes its share count and price by the same factor. SigmaRail adjusts the position, its entry price and its stop on the split day.',h:'RGC split 38 for 1 on 06-16.',w:'Why?',s:'Runtime'},
 drift:{t:'Drift',d:'A holding’s weight changes as its price moves. Held stocks are not rebalanced unless a Portfolio rule matches them.',h:'p1 matches only stocks you don’t hold, so holdings drift and pay no rebalancing commission.',w:'Portfolio',s:'ADR 0006'},
 terminal:{t:'Terminal action',d:'An action that ends the slot’s rules for that stock in that session: lower rules are skipped. An insight, a Portfolio target or exit, and selling a fraction of 1 (everything) are terminal. Setting a stop, a cooldown or selling part are not.',h:'r0 sells everything, so on 06-11 r1 to r4 were skipped for RBRK.',w:'Rule language, Risk, Portfolio, Alpha',s:'rules/effects.py, ADR 0040, ADR 0094'},
 condition:{t:'Condition (when)',d:'The true-or-false question a rule asks. The rule acts only when the answer is exactly true: false and unknown both mean it does nothing.',h:'r0 asks: is a stop known, and is the last close below it?',w:'Rule language, every slot',s:'ADR 0003, ADR 0005'},
 action:{t:'Action (then)',d:'What a rule does when its condition is true. Each slot allows its own actions; Check refuses any other.',h:'r0 has two: exit_fraction 1 (sell all) and cooldown 10.',w:'Rule language, every slot',s:'rules/slots.py'},
 param:{t:'Parameter',d:'A named value (a number, true/false or text) declared once for the strategy; a number can carry a range a test may try. Rules read it as param.name; it is never unknown.',h:'param.stop_atr = 2, read by p1 and, through stop_distance, by r1.',w:'Overview, Rule language',s:'Document, section params'},
 def:{t:'Definition',d:'A named expression written once and used by any rule as def.name. Check pastes it in where it is used, so it means exactly the same in every rule.',h:'def.stop_distance = entry price × ATR% × stop_atr ÷ 100, used by r1.',w:'Rule language',s:'document.py, inline_defs'},
 alsotrue:{t:'Also true',d:'In Alpha, a rule a higher rule’s insight stopped, whose condition was also true. It is listed in the trace, not applied.',h:'This strategy has one Alpha rule, so nothing is ever listed.',w:'Rule language, Alpha',s:'ADR 0040'},
 short:{t:'Too short to judge',d:'Fewer than 60 sessions say little about a strategy. Annual return and Sharpe are scaled up from a few weeks and can mislead.',h:'This run is 20 sessions: its 406% annual return is a 13.6% month, compounded.',w:'Run check, Results',s:'Studio guidance'}
};
window.SR_GLOSSARY=G;

const b=document.body, page=b.dataset.page||'', sub=b.dataset.sub||'';
const guideOn=()=>localStorage.getItem('sr-guide')!=='off';
function hdr(){
  const cur=b.dataset.nav||'strategies';
  const nl=(href,label,key)=>`<a class="navlink" href="${href}"${cur===key?' aria-current="page"':''}>${label}</a>`;
  const off=l=>`<a class="navlink" href="javascript:void(0)" title="Not part of this mockup">${l}</a>`;
  let h=`<header class="top"><strong>SigmaRail Studio</strong><nav class="row" style="gap:2px" aria-label="Studio pages">${off('Market')}${off('Screens')}${nl('Home.html','Strategies','strategies')}${nl('Results.html','Backtests','backtests')}${off('Deploy')}</nav><span class="sp"></span>
  <label class="guide" title="Guide on shows the tour and the new-here notes. Plain sentences and hovers stay either way."><input type="checkbox" id="guide"${guideOn()?' checked':''}> Guide</label>
  <button class="btn s" id="glo" aria-controls="gl" aria-expanded="false">? Glossary</button></header>`;
  if(sub){
    const L=sub==='run'?RUN:STRAT;
    const lead=sub==='run'?'<span class="mute small" style="align-self:center;padding-right:10px">Run 4e0c5bef · Trend template breakout</span>':'';
    h+=`<nav class="sub" aria-label="${sub==='run'?'Run':'Strategy'} pages">${lead}${L.map(([f,l])=>`<a href="${f}"${f===page+'.html'||(f==='Anatomy.html'&&b.dataset.lang)?' aria-current="page"':''}>${l}</a>`).join('')}${sub==='strategy'?'<a href="RunCheck.html" style="margin-left:auto">Run →</a>':''}</nav>`;
  }
  b.insertAdjacentHTML('afterbegin',h);
}
function glossary(){
  const items=Object.entries(G).sort((a,c)=>a[1].t.localeCompare(c[1].t));
  b.insertAdjacentHTML('beforeend',`<aside class="gl" id="gl" aria-label="Glossary"><header><div><h2>Glossary</h2><div class="mute small">The same words as every hover. Examples are from the open strategy.</div></div><button class="btn s" id="glx" aria-label="Close glossary">✕</button></header>
  <input id="glq" type="search" placeholder="Find a term" aria-label="Find a term">
  <dl id="gld">${items.map(([k,v])=>`<div data-k="${k}"><dt id="g-${k}">${v.t}</dt><dd>${v.d}<div class="here"><b>In this strategy:</b> ${v.h}</div><div class="src">Appears in: ${v.w}. Source: ${v.s}.</div></dd></div>`).join('')}
  <div style="margin-top:22px;padding-top:12px;border-top:1px solid #DDE1E6"><dt>Older screen words</dt><dd>namespace, ir_id, schema, ADR. Studio’s editor still shows these; the read view doesn’t need them.</dd></div></dl></aside>`);
  const gl=document.getElementById('gl'),btn=document.getElementById('glo');
  const set=o=>{gl.classList.toggle('open',o);btn.setAttribute('aria-expanded',o)};
  btn.onclick=()=>set(!gl.classList.contains('open'));
  document.getElementById('glx').onclick=()=>set(false);
  document.getElementById('glq').oninput=e=>{const q=e.target.value.toLowerCase();for(const d of gl.querySelectorAll('[data-k]'))d.hidden=q&&!d.textContent.toLowerCase().includes(q)};
  if(b.dataset.glossary==='open')set(true);
  window.SR_openGlossary=k=>{set(true);const e=document.getElementById('g-'+k);if(e)e.scrollIntoView({block:'center'})};
}
function tips(){
  let tip=null;
  const hide=()=>{if(tip){tip.remove();tip=null}};
  const show=e=>{
    const el=e.target.closest('.term');if(!el)return;const g=G[el.dataset.t];if(!g)return;
    hide();tip=document.createElement('div');tip.className='tip';tip.setAttribute('role','tooltip');
    tip.innerHTML=`<b>${g.t}</b><div>${g.d}</div><div class="here">In this strategy: ${g.h}</div>`;
    document.body.appendChild(tip);
    const r=el.getBoundingClientRect(),w=tip.offsetWidth,hh=tip.offsetHeight;
    let x=Math.min(Math.max(8,r.left),innerWidth-w-8),y=r.bottom+6;if(y+hh>innerHeight-8)y=r.top-hh-6;
    tip.style.left=x+'px';tip.style.top=y+'px';
  };
  for(const el of document.querySelectorAll('.term')){el.tabIndex=0;el.setAttribute('role','button');el.title='Show the definition';
    el.addEventListener('click',()=>window.SR_openGlossary(el.dataset.t));}
  document.addEventListener('mouseover',show);document.addEventListener('focusin',show);
  document.addEventListener('mouseout',e=>{if(e.target.closest('.term'))hide()});document.addEventListener('focusout',hide);
}
function lang(){
  if(!b.dataset.lang)return;const m=document.querySelector('.main');if(!m)return;
  m.insertAdjacentHTML('afterbegin',`<nav class="lsteps" aria-label="Rule language parts">${LANG.map(([f,l])=>`<a href="${f}"${f===page+'.html'?' aria-current="page"':''}>${l}</a>`).join('')}</nav>`);
}
hdr();lang();glossary();tips();
b.classList.toggle('guide-off',!guideOn());
document.getElementById('guide').onchange=e=>{localStorage.setItem('sr-guide',e.target.checked?'on':'off');b.classList.toggle('guide-off',!e.target.checked)};
for(const a of document.querySelectorAll('[data-guide-off]'))a.addEventListener('click',e=>{e.preventDefault();localStorage.setItem('sr-guide','off');b.classList.add('guide-off');document.getElementById('guide').checked=false});
addEventListener('message',e=>{if(e.data&&e.data.hint!==undefined)b.classList.toggle('hint',!!e.data.hint)});
})();
