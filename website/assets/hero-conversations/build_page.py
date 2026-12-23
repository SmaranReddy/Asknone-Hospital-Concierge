"""Copies the original page and adds only the hero video (new lines; no existing line is edited)."""
import base64, sys
src, video, out = sys.argv[1:4]
lines = open(src, encoding="utf8", newline="").read().split("\n")
vid = base64.b64encode(open(video, "rb").read()).decode()
poster = base64.b64encode(open(sys.argv[4], "rb").read()).decode()   # shown when the video is paused or autoplay is blocked

css = ("<style>/* hero video: fills the hero, behind the original hero copy */\n"
       ".pg-home .hero{position:relative;overflow:hidden}\n"
       ".pg-home .hero>.wrap{position:relative;z-index:1}\n"
       ".pg-home .hero-video{position:absolute;inset:0;z-index:0;pointer-events:none}\n"
       ".pg-home .hero-video video{display:block;width:100%;height:100%;object-fit:cover}\n"
       ".pg-home .hero-video::after{content:\"\";position:absolute;inset:0;background:linear-gradient(90deg,rgba(31,66,52,.5) 0%,rgba(31,66,52,.28) 50%,rgba(31,66,52,0) 85%)}\n"
       ".pg-home .hero h1,.pg-home .hero .sub{text-shadow:0 2px 18px rgba(0,0,0,.35)}\n"
       "</style>")
block = ('  <div class="hero-video"><video autoplay muted loop playsinline preload="auto" '
         'aria-hidden="true" '
         f'poster="data:image/jpeg;base64,{poster}" src="data:video/mp4;base64,{vid}"></video></div>\n'
         "  <script>(function(){var box=document.querySelector('.pg-home .hero-video'),hero=box.closest('.hero'),v=box.querySelector('video');hero.insertBefore(box,hero.firstChild);if(window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches){v.pause();}else{var go=function(){if(v.paused){var r=v.play();if(r&&r.catch)r.catch(function(){});}};go();v.addEventListener('loadeddata',go);}})();</script>")

model = ("<script>/* DemoPal: typed questions go to our model (demopal_server.py) when it is running; otherwise the widget works exactly as before */\n"
         "(function(){var API='http://127.0.0.1:8765';if(!window.fetch)return;"
         "fetch(API+'/health').then(function(r){if(!r.ok)return;window.__demopalAskFn=function(q,hist){return fetch(API+'/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:q,history:hist||[]})})"
         ".then(function(r){if(!r.ok)throw new Error(r.status);return r.json();});};}).catch(function(){});})();\n"
         "</script>")
i_foot = next(i for i, l in enumerate(lines) if l == "</footer>")
lines[i_foot + 1:i_foot + 1] = model.split("\n")   # last in the file, so the indexes below are unaffected
i_css = next(i for i, l in enumerate(lines) if l == "</style>" and lines[i + 1].startswith("</head><body>"))
i_cta = next(i for i, l in enumerate(lines) if l.lstrip().startswith('<div class="hero-cta">'))
assert lines[i_cta + 1] == "</div></div></div>", lines[i_cta + 1][:80]
lines[i_cta + 1:i_cta + 1] = block.split("\n")      # later index first, so i_css stays valid
lines[i_css + 1:i_css + 1] = css.split("\n")
open(out, "w", encoding="utf8", newline="").write("\n".join(lines))
print("css after line", i_css + 1, "video after line", i_cta + 1)
