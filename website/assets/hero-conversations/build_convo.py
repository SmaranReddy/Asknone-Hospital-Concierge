"""Original page + hero video (build_page.py) + a Sierra-style conversation card synced to the video. Additions only.

    python3 -I build_convo.py ORIG VIDEO OUT POSTER ASSET_DIR
ASSET_DIR holds orb.png (the widget's asknone mark) and av_<name>.jpg avatars.
"""
import base64, json, os, subprocess, sys

src, video, out, poster, adir = sys.argv[1:6]
here = os.path.dirname(os.path.abspath(__file__))
bp = os.path.join(here, "build_page.py")
bp = bp if os.path.exists(bp) else os.path.join(here, "..", "build_page.py")
subprocess.run([sys.executable, "-I", bp, src, video, out, poster], check=True)

def b64(p): return base64.b64encode(open(os.path.join(adir, p), "rb").read()).decode()

# Times are seconds in the joined hero video (opens on Mariam, healthcare; Aisha's clip was cut): who speaks (a = asknone agent, else the persona key) and what they say.
PEOPLE = {n: b64(f"av_{n}.jpg") for n in ("mariam", "harpreet", "karim", "ravi")}
# (person, speaker a=agent/p=person, channel, start, end, text)
LINES = [
    ("mariam", "a", "chat", 0, 2.7, "Hi Mariam, it’s Lotus Clinic. Dr. Haddad is running late — can we move your 3pm to 3:30?"),
    ("mariam", "p", "chat", 2.7, 5.3, "3:30 works. Thanks for the heads-up!"),
    ("mariam", "a", "chat", 5.3, 7.6, "Done — moved to 3:30. See you then!"),
    ("harpreet", "a", "call", 8.3, 11.7, "Hi Harpreet, it’s Ambar Mobile. Looks like you’ve just landed in London — want roaming on?"),
    ("harpreet", "p", "call", 11.7, 15.0, "Yes, please! I completely forgot about that."),
    ("harpreet", "a", "call", 15.0, 18.1, "All set — 10GB for 7 days, added to your monthly bill."),
    ("karim", "a", "chat", 18.8, 21.2, "Hi Karim, it’s Tamarind Bank. Was that AED 2,400 at the Gold Souk you?"),
    ("karim", "p", "chat", 21.2, 23.6, "Yes, that was me."),
    ("karim", "a", "call", 23.9, 26.7, "Thanks, Karim! I’ve raised your travel limit — enjoy Dubai."),
    ("ravi", "a", "call", 26.9, 29.9, "Hi Ravi, it’s Cedar Homes. Great news — the seller accepted your offer!"),
    ("ravi", "p", "call", 29.9, 33.3, "Wait, really? That’s amazing — thank you!"),
    ("ravi", "a", "call", 33.3, 36.2, "Congratulations! I’ll send the papers to sign today."),
]
data = json.dumps([{"who": w, "sp": sp, "ch": ch, "s": s, "e": e, "t": t} for w, sp, ch, s, e, t in LINES], ensure_ascii=False)

CHAT = '<svg viewBox="0 0 24 24" fill="#fff" aria-hidden="true"><path d="M4 3h16a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H9l-5 4v-4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/></svg>'
PHONE = ('<svg viewBox="0 0 24 24" fill="#fff" aria-hidden="true"><path d="M6.6 10.8a15.2 15.2 0 0 0 6.6 6.6l2.2-2.2a1 1 0 0 1 1-.25 '
         '11.4 11.4 0 0 0 3.6.57 1 1 0 0 1 1 1V20a1 1 0 0 1-1 1A17 17 0 0 1 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1c0 1.25.2 2.45.57 3.57a1 1 0 0 1-.25 1z"/></svg>')

css = ("<style>/* hero conversation card: what the person in the video is saying, as a call with asknone */\n"
       ".pg-home .hc-card{position:absolute;z-index:1;right:6%;top:60%;width:340px;box-sizing:border-box;padding:22px 26px 24px;border-radius:18px;"
       "background:rgba(16,24,20,.34);-webkit-backdrop-filter:blur(18px) saturate(1.15);backdrop-filter:blur(18px) saturate(1.15);"
       "border:1px solid rgba(255,255,255,.18);box-shadow:0 12px 40px rgba(0,0,0,.18);color:#fff;text-align:center;pointer-events:none;opacity:0;"
       "font-family:'Helvetica Neue',Arial,sans-serif}\n"
       ".pg-home .hc-av{position:relative;width:54px;height:54px;margin:0 auto 14px}\n"
       ".pg-home .hc-av .hc-ag,.pg-home .hc-av .hc-pp{position:absolute;inset:0;border-radius:50%;overflow:hidden;border:1.5px solid rgba(255,255,255,.55);display:flex;align-items:center;justify-content:center}\n"
       ".pg-home .hc-av .hc-ag{background:#3d7d65}.pg-home .hc-av .hc-ag img{width:54%;height:54%;object-fit:contain}\n"
       ".pg-home .hc-av .hc-pp img{width:100%;height:100%;object-fit:cover}\n"
       ".pg-home .hc-call{position:absolute;right:-5px;bottom:-3px;width:20px;height:20px;border-radius:50%;background:rgba(30,40,35,.75);"
       "border:1.5px solid rgba(255,255,255,.7);display:flex;align-items:center;justify-content:center}.pg-home .hc-call svg{width:10px;height:10px;display:block}.pg-home .hc-call i{display:none}.pg-home .hc-card[data-ch=call] .hc-ph,.pg-home .hc-card[data-ch=chat] .hc-ch{display:block}\n"
       ".pg-home .hc-text{font-size:16px;line-height:1.45;min-height:69px;text-shadow:0 1px 8px rgba(0,0,0,.25)}\n"
       ".pg-home .hc-text span{display:inline-block;white-space:pre}\n"
       "@media (max-width:760px){.pg-home .hero{padding-bottom:232px}.pg-home .hc-card{right:auto;left:24px;top:auto;bottom:24px;width:calc(100% - 128px);max-width:360px;padding:16px 18px 18px}"
       ".pg-home .hc-text{font-size:14.5px;min-height:63px}}\n"
       "</style>")
block = (f'  <div class="hc-card" aria-hidden="true"><div class="hc-av"><span class="hc-ag"><img alt="" src="data:image/png;base64,{b64("orb.png")}"></span>'
         f'<span class="hc-pp"><img alt=""></span><span class="hc-call"><i class="hc-ph">{PHONE}</i><i class="hc-ch">{CHAT}</i></span></div><div class="hc-text"></div></div>\n'
         "  <script>(function(){var card=document.querySelector('.pg-home .hc-card'),hero=card&&card.closest('.hero'),v=hero&&hero.querySelector('.hero-video video');if(!v)return;"
         f"hero.appendChild(card);var P={json.dumps({k: 'data:image/jpeg;base64,' + v for k, v in PEOPLE.items()})},L={data};"
         "var ag=card.querySelector('.hc-ag'),pp=card.querySelector('.hc-pp'),pimg=pp.querySelector('img'),tx=card.querySelector('.hc-text'),cur=-1,words=[];"
         "var still=window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches;"
         "function c(x){return x<0?0:x>1?1:x}"
         "function show(i){cur=i;tx.textContent='';words=[];if(i<0)return;var l=L[i];if(l.sp==='p')pimg.src=P[l.who];card.setAttribute('data-ch',l.ch);"
         "l.t.split(' ').forEach(function(w,k){var s=document.createElement('span');s.textContent=(k?' ':'')+w;tx.appendChild(s);words.push(s);});}"
         "function render(t){var i=-1;for(var k=0;k<L.length;k++)if(t>=L[k].s&&t<L[k].e){i=k;break;}if(i!==cur)show(i);"
         "if(i<0){card.style.opacity=0;return;}var l=L[i],first=!L[i-1]||L[i-1].who!==l.who,last=!L[i+1]||L[i+1].who!==l.who;"
         "var a=c((t-l.s)/.25),z=c((l.e-t)/.25),op=(first?c((t-l.s)/.35):1)*(last?c((l.e-t)/.35):1);"
         "card.style.opacity=op;card.style.transform='translateY('+((1-op)*8).toFixed(1)+'px)';"
         "var av=a*z;ag.style.opacity=l.sp==='a'?av:0;pp.style.opacity=l.sp==='p'?av:0;tx.style.opacity=z;"
         "words.forEach(function(s,k){var o=c((t-l.s-.12-k*.055)/.32);s.style.opacity=o;s.style.filter='blur('+((1-o)*5).toFixed(1)+'px)';s.style.transform='translateY('+((1-o)*4).toFixed(1)+'px)';});}"
         "if(still){render(3);return;}(function tick(){render(v.currentTime);requestAnimationFrame(tick);})();})();</script>")

lines = open(out, encoding="utf8", newline="").read().split("\n")
i_vid = next(i for i, l in enumerate(lines) if l.startswith('  <div class="hero-video">'))
assert lines[i_vid + 1].startswith("  <script>"), lines[i_vid + 1][:60]
lines[i_vid + 2:i_vid + 2] = block.split("\n")
i_css = next(i for i, l in enumerate(lines) if l == "</style>" and lines[i + 1].startswith("</head><body>"))
lines[i_css + 1:i_css + 1] = css.split("\n")
open(out, "w", encoding="utf8", newline="").write("\n".join(lines))
print("card added after line", i_vid + 2)
