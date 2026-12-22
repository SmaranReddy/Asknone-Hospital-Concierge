# Products page tasks (from Imroze, 17 Dec 2026)

The reference is https://sierra.ai/product. The page we build is `website/asknone-landing.html`, view `#product` (live URL to be asknone.com/product).

| # | Request | Status |
|---|---------|--------|
| 1 | Replace "DemoPal" in the header with "Products", and put DemoPal under Products | Done. Changed 17 Dec: the old DemoPal page was removed, so "Products" is a plain link to the new Products page, and the widget's "What is DemoPal?" opens that page too |
| 2 | Products page like sierra.ai/product, URL `/product` | Done as `#product` (the site is one file, so pages are `#` links) |
| 3 | "Meet Sierra / The best platform and partner on your AI journey" with asknone wording | Done |
| 4 | A hero video like Sierra's product page (chat widget over a blurred gradient, "Ask anything…" box, pause button) | Done as an animated, looping chat widget built in HTML/CSS (no copied video) |
| 5 | "Your AI agent" section with the three items: keep the content the same | Done, with "Sierra" and "Tandem Voice" swapped for asknone wording |
| 6 | A widget interaction video on the right of that section | Done as the same kind of animated widget |
| 7 | The "Unity: Bring your own harness" section | Skipped, as asked |
| 8 | "The asknone difference": drop the "40% of the Fortune 50" line, keep the four right-hand items as they are, and put a video like Sierra's on the left | Done. The video is a free Mixkit stock clip (Mixkit License) of a woman on a phone call: `website/assets/asknone-difference-phone-call.mp4` |
| 9 | "Outcome-based pricing": keep it the same as Sierra | Done: the same text with "Sierra" changed to "asknone", and a gradient tile with a chart and dollar button drawn in CSS |
| 10 | "Related products" (Ghostwriter, Explorer) | Removed completely, as asked |
| 11 | "Discover what Sierra can do for you": keep it, with "Sierra" changed to "asknone" | Done; "Learn more" goes to the contact page |

Open questions for Imroze:
- "60+ locales" and "available 24/7/365" are Sierra's claims, copied as instructed. Confirm they are true for asknone.
- The difference and pricing sections copy Sierra's claims: "proven at scale…", "only pay for the value delivered", "we've pioneered… outcome-based pricing". Confirm each is true for asknone before going live, since the site's own Pricing page may describe a different model.
- Is a real recorded video wanted later, or is the animated widget fine?

- 17 Dec, Imroze: change "hundreds of deployments" to a few deployments; keep the rest as is. Done.

- 17 Dec, Imroze: About us = sierra.ai/about up to the values (founders onwards left out). Done; the photo is a free Unsplash stock photo, not Sierra's team photo.
- 17 Dec, Imroze: home page "Trust and reliability" with all 11 standards (SOC 2, ISO 27001, ISO 42001, HIPAA, GDPR, EU AI Act, STAR Level One, FedRAMP, PCI DSS, Cyber Essentials, AIUC-1). Done as plain text badges. Open question: does asknone actually hold each one?
- 17 Dec: Products hero is now a video like Sierra's: a free Mixkit stock clip (Mixkit License, clip 1783, woman using a tablet) at `website/assets/product-hero-tablet.mp4`, with a frosted question box that types customer questions. It replaces the animated widget at the top; the tall animated widget in "Your AI agent" is unchanged.
- 17 Dec: the Products hero now follows Sierra's whole video story (about 15 s, looping): typing on a tablet → background blurs into a chat → "Of course, let me look it up for you!" → "Your order: In transit, Friday, May 8" card → the card's picture grows into a shoe clip → a trail runner with "Happy trails!". Three free Mixkit clips (Mixkit License): 1783 tablet, 15060 lacing shoes, 44361 trail run, in `website/assets/product-hero-*.mp4`. Brand "Orbit Shoes" and customer "Rohan" are made up.
