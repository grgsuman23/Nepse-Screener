"""How far back does NEPSE serve floorsheets and corporate actions? (run on GitHub Actions)"""
import json, sys, time
from nepse import Nepse
n = Nepse(); n.setTLSVerification(False)
sec = n.getSecurityIDKeyMap(); com = n.getCompanyIDKeyMap()
sym = (sys.argv[1:] or ["NABIL"])[0]
for d in ["2026-12-18", "2026-12-17", "2026-11-18", "2026-09-15", "2026-06-15", "2025-12-15", "2025-06-12", "2024-06-12", "2023-06-14", "2021-06-14"]:
    t = time.time()
    try:
        rows = n.getFloorSheetOf(sym, d)
        print(f"{sym} {d}: {len(rows)} trades ({time.time()-t:.1f}s)", json.dumps(rows[0], default=str)[:400] if rows else "")
    except Exception as e:
        print(sym, d, "ERR", repr(e)[:300])
# whole-market floorsheet with a businessDate
for d in ["2026-12-18", "2026-06-15", "2024-06-12"]:
    t = time.time()
    try:
        url = f"{n.api_end_points['floor_sheet']}?&businessDate={d}&size=500&sort=contractId,desc"
        sh = n.requestPOSTAPI(url=url, payload_generator=n.getPOSTPayloadIDForFloorSheet)
        fs = sh.get("floorsheets", {}) if sh else {}
        print(f"MARKET {d}: totalElements={fs.get('totalElements')} pages={fs.get('totalPages')} ({time.time()-t:.1f}s)",
              json.dumps((fs.get('content') or [{}])[0], default=str)[:300])
    except Exception as e:
        print("MARKET", d, "ERR", repr(e)[:300])
# corporate actions / company details
cid = com.get(sym); sid = sec.get(sym)
for u in [f"/api/nots/security/{sid}", f"/api/nots/application/dividend/{cid}", f"/api/nots/security/corporate-action/{sid}",
          f"/api/nots/company/corporate-action/{cid}", "/api/nots/news/companies/disclosure", f"/api/nots/application/agm/{cid}",
          f"/api/nots/application/bookclose/{cid}", f"/api/nots/security/bookclose/{sid}", "/api/nots/application/promoter-lock-in",
          f"/api/nots/security/promoter/{sid}", "/api/nots/nepse-data/marketdepth/" + str(sid)]:
    try:
        r = n.requestGETAPI(url=u)
        print("\nGET", u, "->", type(r).__name__, (len(r) if hasattr(r, '__len__') else ''), json.dumps(r, default=str)[:900])
    except Exception as e:
        print("\nGET", u, "ERR", repr(e)[:200])
