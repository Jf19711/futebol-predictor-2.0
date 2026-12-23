import httpx
print("LAB>")
B="https://site.api.espn.com/apis/site/v2/sports/soccer"
c=httpx.Client(timeout=40,headers={"User-Agent":"futebol-predictor/2.0"})
for s in ("por.1","uefa.champions"):
  for p in ({"dates":"20261221"},{"dates":"20261201-20261222"},{"dates":"20261201-20261222","limit":300},{"dates":"20261221","limit":1000},{"dates":"202612"},{"dates":"2026"},{"dates":"20260801-20261222"},{"dates":"20260801-20261031"},{"dates":"20250701-20260630"},{"dates":"20250701-20260630","limit":500}):
    r=c.get(f"{B}/{s}/scoreboard",params=p); print(s,p,r.status_code, len(r.json().get("events",[])) if r.status_code==200 else r.text[:200])
print("<LAB")
