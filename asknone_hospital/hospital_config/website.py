"""The optional `website` section of a hospital manifest: branding, public text and approved answers of the hospital's own website and chat
(ADR-024). It is configuration like everything else in the manifest: proposed, approved by a second person and bound to its content hash.

An answer here is what the hospital approved saying to anybody. The website shows it word for word; nothing is added to it."""
import re

ICONS = ("ear", "nose", "throat", "general")
COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")


def validate(site, text, keys) -> list:
    """`text` and `keys` are the manifest validator's own helpers."""
    p = []
    if not keys(p, "website", site, {"brand", "theme", "uhid_prefix", "hero", "specialities", "faqs", "notice"}):
        return p
    if keys(p, "website.brand", site["brand"], {"name", "short_name", "assistant_name", "city"}):
        p += [f"website.brand.{k} must be text of at most 60 characters" for k, v in site["brand"].items() if not text(v) or len(v) > 60]
    if keys(p, "website.theme", site["theme"], {"navy", "primary", "accent"}):
        p += [f"website.theme.{k} must be a colour like #0B4DB5" for k, v in site["theme"].items() if not (isinstance(v, str) and COLOUR.match(v))]
    if not (isinstance(site["uhid_prefix"], str) and re.match(r"^[A-Z]{2,5}$", site["uhid_prefix"])):
        p.append("website.uhid_prefix must be 2 to 5 capital letters")
    if keys(p, "website.hero", site["hero"], {"title", "text"}):
        p += [f"website.hero.{k} must be text" for k, v in site["hero"].items() if not text(v)]
    if not text(site["notice"]):
        p.append("website.notice must be text")
    for name, wanted in (("specialities", {"id", "name", "text", "icon"}), ("faqs", {"question", "answer", "keywords"})):
        rows = site[name]
        if not (isinstance(rows, list) and rows):
            p.append(f"website.{name} must be a non-empty list")
            continue
        for i, row in enumerate(rows):
            if not keys(p, f"website.{name}[{i}]", row, wanted):
                continue
            p += [f"website.{name}[{i}].{k} must be text" for k in wanted - {"keywords"} if not text(row[k])]
            if name == "specialities" and row["icon"] not in ICONS:
                p.append(f"website.specialities[{i}].icon must be one of {list(ICONS)}")
            if name == "faqs" and not (isinstance(row["keywords"], list) and row["keywords"] and all(text(k) for k in row["keywords"])):
                p.append(f"website.faqs[{i}].keywords must be a non-empty list of text")
    return p
