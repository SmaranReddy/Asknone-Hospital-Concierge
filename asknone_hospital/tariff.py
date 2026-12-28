"""Demo price list for the AskNone Demo Hospital: OPD consultations, common tests and health-check packages.

Departments: the 9 specialties plus General Medicine, ENT, Dermatology, Paediatrics and Gynaecology (all have doctors in scheduling.DOCTORS).
Provenance: indicative December 2026 rates for a metro private multi-speciality hospital in India, set inside the ranges published by
hospitals and price guides (specialist visit about Rs 800-2,500; plain MRI brain Rs 5,000-12,500; ECG Rs 750-1,500 at a premium chain;
hospital master health checks Rs 3,500-7,500). Not a real hospital's tariff and not a quote. One price per item, as a hospital tariff has.
Consultation fees are keyed by the exact `scheduling.SPECIALTIES` strings (plus General Medicine), so a lookup can never silently miss.
Two figures are tied to seeded records and must match them: Neurology consultation 1,500 and MRI brain (plain) 8,500 (patient PT-1002).
"""
import re
from typing import Optional

from .scheduling import SPECIALTIES

GENERAL = "General Medicine"
# department: (first visit, follow-up within 30 days)
CONSULT = {
    GENERAL: (800, 500), "Cardiology": (1500, 900), "Neurology / Neuro Sciences": (1500, 900), "Gastroenterology": (1300, 800),
    "Nephrology": (1300, 800), "Pulmonology": (1200, 700), "Orthopaedics": (1200, 700), "Ophthalmology": (900, 500),
    "Oncology": (1800, 1000), "Transplant": (2000, 1200),
    "ENT": (1000, 600), "Dermatology": (1000, 600), "Paediatrics": (900, 500), "Gynaecology": (1200, 700),
}
# (name, price, regex on the normalised message). The first item whose regex matches wins within a group, so list specific before general.
TESTS = [
    ("MRI brain with contrast", 12500, r"mri.*brain.*contrast|contrast.*mri.*brain"),
    ("MRI brain (plain)", 8500, r"mri.*(brain|head)|(brain|head).*mri"),
    ("MRI spine or knee (plain)", 8000, r"mri.*(spine|knee|joint)|(spine|knee).*mri"),
    ("CT brain (plain)", 5500, r"\bct\b.*(brain|head)|(brain|head).*\bct\b"),
    ("CT chest", 6500, r"\bct\b.*(chest|lung)|(chest|lung).*\bct\b"),
    ("Echocardiogram (2D echo)", 3500, r"\becho\w*|इको"),
    ("Treadmill test (TMT)", 2500, r"\btmt\b|treadmill|stress test"),
    ("ECG", 600, r"\becg\b|\bekg\b|electrocardio\w*|ईसीजी"),
    ("Chest X-ray", 500, r"x[- ]?ray|एक्स ?रे"),
    ("Pregnancy ultrasound (obstetric scan)", 1800, r"(pregnan\w*|obstetric|baby|anomaly) (ultra ?sound|scan)|ultra ?sound.*pregnan\w*|\bnt scan\b"),
    ("Ultrasound abdomen", 1800, r"ultra ?sound|\busg\b|sonograph\w*|अल्ट्रासाउंड"),
    ("EEG", 2500, r"\beeg\b"),
    ("Nerve conduction study (NCV)", 3500, r"\bncv\b|nerve conduction"),
    ("Lung function test (spirometry)", 1200, r"spirometr\w*|\bpft\b|lung function"),
    ("Nasal endoscopy", 2500, r"nasal endoscop\w*|nose endoscop\w*"),
    ("Upper GI endoscopy", 4500, r"endoscop\w*|\bgastroscop\w*"),
    ("Colonoscopy", 8000, r"colonoscop\w*"),
    ("Hearing test (audiometry)", 800, r"audiometr\w*|hearing test"),
    ("Skin allergy patch test", 3500, r"patch test|allergy test|skin allergy test"),
    ("Pap smear", 800, r"pap (smear|test)"),
    ("OCT retina scan", 1800, r"\boct\b|retina scan"),
    ("Comprehensive eye exam", 1200, r"eye (test|exam|check\w*)|eye check"),
    ("Complete blood count (CBC)", 400, r"\bcbc\b|blood count|hemogram"),
    ("Lipid profile", 700, r"lipid|cholesterol"),
    ("HbA1c (3-month sugar)", 600, r"hba1c|a1c|blood sugar|diabetes test"),
    ("Thyroid profile", 700, r"thyroid"),
    ("Kidney function test", 800, r"kidney function|renal function|\bkft\b|creatinine"),
    ("Liver function test", 800, r"liver function|\blft\b"),
    ("Urine routine", 150, r"urine (test|routine|exam)"),
]
PACKAGES = [
    ("Cardiac health check", 5500, r"cardiac (health )?check\w*|heart (health )?check\w*"),
    ("Executive health check", 7500, r"executive|comprehensive (health|check)"),
    ("Master health check", 4500, r"master (health )?check\w*"),
    ("Basic health check", 2500, r"basic (health )?check\w*|full body|health (check|screen)\w*|हेल्थ चेक|पूरे शरीर"),
]
# A bare modality with no body part: quote its common variants rather than guess one.
BARE = [(r"\bmri\b|एमआरआई", ["MRI brain (plain)", "MRI spine or knee (plain)"]), (r"\bct\b|सीटी", ["CT brain (plain)", "CT chest"])]
OVERVIEW = ["ECG", "Chest X-ray", "Complete blood count (CBC)", "Ultrasound abdomen", "Echocardiogram (2D echo)", "MRI brain (plain)"]
BLOOD = ["Complete blood count (CBC)", "Lipid profile", "HbA1c (3-month sugar)", "Thyroid profile", "Kidney function test", "Liver function test"]
GENERIC_TEST = r"\b(scan|scans|test|tests|investigation|investigations|lab|blood)\b"
CONSULT_WORDS = r"\b(opd|consult\w*|check ?up|check-up|appointment|doctor|visit|fee|fees|physician)\b|डॉक्टर|ओपीडी|परामर्श|फीस"
# A message about the patient's own admission, bill or estimate stays on their record.
OWN_BILL = (r"\b(my|our|his|her)\b.*\b(bill|estimate|package|surgery|treatment|admission|stay|deposit|room|claim)\b|bill so far|overall|\btotal\b|"
            r"\bfinal\b|running bill|\bwhy\b|\bhigher\b|\bextra\b|\bdeposit\b")


def money(v: int) -> str:
    return f"₹{v:,}"


def _find(rows, t):
    return [(n, p) for n, p, pat in rows if re.search(pat, t)]


def lookup(t: str, specialty: Optional[str] = None) -> Optional[dict]:
    """What a price question names: {"items": [(name, price)], "consult": (department, first, followup) | None, "generic_opd": bool}.

    None when the message is about the patient's own bill, or names no priced item and no consultation.
    """
    if re.search(OWN_BILL, t):
        return None
    items = _find(PACKAGES, t)[:1]                # packages overlap ("executive health check"): the most specific, listed first, wins
    for n, p, pat in TESTS:                     # one test per message is the common case; the first (most specific) match wins
        if re.search(pat, t):
            items.append((n, p))
            break
    if not items:
        for pat, names in BARE:
            if re.search(pat, t):
                items = [(n, p) for n, p, _ in TESTS if n in names]
                break
    if items:      # a consultation named alongside ("cardiology consultation and an ECG") is quoted too
        consult = (specialty, *CONSULT[specialty]) if specialty in CONSULT and re.search(CONSULT_WORDS, t) else None
        return {"items": items, "consult": consult, "generic_opd": False}
    if specialty in CONSULT and re.search(CONSULT_WORDS, t + " consult"):
        return {"items": [], "consult": (specialty, *CONSULT[specialty]), "generic_opd": False}
    if re.search(CONSULT_WORDS, t):
        return {"items": [], "consult": (GENERAL, *CONSULT[GENERAL]), "generic_opd": True}
    if re.search(GENERIC_TEST, t):
        names = BLOOD if re.search(r"blood|lab", t) else OVERVIEW
        return {"items": [(n, p) for n, p, _ in TESTS + PACKAGES if n in names], "consult": None, "generic_opd": False, "overview": True}
    return None


def specialist_range() -> tuple:
    fees = [v[0] for k, v in CONSULT.items() if k != GENERAL]
    return min(fees), max(fees)


assert set(SPECIALTIES) <= set(CONSULT), "every department with doctors needs a consultation fee"


def quote_text(lang: str, q: dict) -> str:
    """The reply for what `lookup` found: listed prices, always with the not-a-quote line."""
    from . import self_service
    from .replies import say
    m, lines = money, []
    if self_service.on_request():
        if q["generic_opd"]:
            lo, hi = specialist_range()
            return say(lang, "price_visit_range", first=m(q["consult"][1]), lo=m(lo), hi=m(hi))
        items = [f"{n}: {m(p)}" for n, p in q["items"]]
        if q["consult"]:
            items.append(say(lang, "price_visit", dept=q["consult"][0], first=m(q["consult"][1]), fu=m(q["consult"][2])))
        return say(lang, "price_brief_which" if q.get("overview") else "price_brief", items="; ".join(items))
    lines += [say(lang, "price_item", name=n, price=m(p)) for n, p in q["items"]]
    if q["consult"]:
        d, first, fu = q["consult"]
        lines.append(say(lang, "price_consult", dept=d, first=m(first), fu=m(fu)))
    if q["generic_opd"]:
        lo, hi = specialist_range()
        lines.append(say(lang, "price_opd_more", lo=m(lo), hi=m(hi)))
    if q.get("overview"):
        lines.append(say(lang, "price_which"))
    return say(lang, "price_info", lines="\n\n".join(lines), boundary=say(lang, "price_boundary"))
