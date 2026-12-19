"""Historical floorsheet sources + dividend/AGM history depth (run on GitHub Actions)"""
import json, re, sys, time
import requests
from bs4 import BeautifulSoup
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
def mero(date_mdY, sym):
    s = requests.Session(); s.headers.update(H)
    r = s.get("https://merolagani.com/Floorsheet.aspx", timeout=30)
    soup = BeautifulSoup(r.text, "lxml")
    form = {i.get("name"): i.get("value", "") for i in soup.select("input") if i.get("name")}
    names = [k for k in form if "Date" in k or "AutoSuggest" in k or "Search" in k or "hdn" in k.lower()]
    print("  form fields:", names[:20])
    for k in form:
        if "txtFloorsheetDateFilter" in k: form[k] = date_mdY
        if "ASCompanyFilter" in k and "txtAutoSuggest" in k: form[k] = sym
    btn = next((a.get("id") for a in soup.select("a") if a.get("id") and "Search" in a.get("id")), None)
    print("  search button:", btn)
    form["__EVENTTARGET"] = (btn or "ctl00_ContentPlaceHolder1_lbtnSearchFloorsheet").replace("_", "$")
    r2 = s.post("https://merolagani.com/Floorsheet.aspx", data=form, timeout=60)
    sp = BeautifulSoup(r2.text, "lxml")
    rows = sp.select("table.table tr")
    print(f"  merolagani {date_mdY} {sym}: status {r2.status_code}, rows {len(rows)}")
    for tr in rows[:4]: print("   ", [td.get_text(strip=True) for td in tr.select("td,th")])
    pag = sp.find(string=re.compile("Total|Showing|records", re.I))
    print("  paging hint:", (pag or "")[:200])
for d in ("12/18/2026", "06/15/2025", "06/12/2023"):
    try: mero(d, "NABIL")
    except Exception as e: print("mero ERR", d, repr(e)[:200])
# sharesansar
try:
    r = requests.get("https://www.sharesansar.com/floorsheet", headers=H, timeout=30)
    print("\nsharesansar floorsheet page", r.status_code, len(r.text))
    print("  ajax/urls:", sorted(set(re.findall(r"https?://www\.sharesansar\.com/[a-z\-/]*floorsheet[a-z\-/]*", r.text)))[:15])
    print("  date inputs:", re.findall(r'<input[^>]*date[^>]*>', r.text, re.I)[:5])
    tok = re.search(r'name="_token" value="([^"]+)"', r.text)
    print("  csrf:", bool(tok))
    for u in ["https://www.sharesansar.com/floorsheet-data?date=2025-06-15&company=NABIL",
              "https://www.sharesansar.com/ajaxfloorsheet?date=2025-06-15&company=NABIL&draw=1&start=0&length=50"]:
        rr = requests.get(u, headers={**H, "X-Requested-With": "XMLHttpRequest", "Referer": "https://www.sharesansar.com/floorsheet"}, timeout=30)
        print("  GET", u, rr.status_code, rr.text[:400].replace("\n", " "))
except Exception as e:
    print("sharesansar ERR", repr(e)[:300])
# NEPSE dividend + AGM history depth
from nepse import Nepse
n = Nepse(); n.setTLSVerification(False); com = n.getCompanyIDKeyMap()
for s in ["NABIL", "UPPER", "NLIC", "SHL", "CHCL", "SKBBL"]:
    for kind in ("dividend", "agm"):
        try:
            res = n.requestGETAPI(url=f"/api/nots/application/{kind}/{com[s]}")
        except Exception as e:
            print(s, kind, "ERR", e); continue
        print(f"\n{s} {kind}: {len(res)}")
        for x in res:
            cn = x.get("companyNews") or {}
            print("   ", cn.get("addedDate") or x.get("modifiedDate") or x.get("createdDate"), "|", (cn.get("newsBody") or "").replace("\n", " ; ")[:200])
print("\nKEYS:", list(res[0].keys()), list((res[0].get("companyNews") or {}).keys()))
