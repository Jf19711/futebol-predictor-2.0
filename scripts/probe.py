import httpx,json,collections,time
from concurrent.futures import ThreadPoolExecutor
print("LAB>")
B="https://site.api.espn.com/apis/site/v2/sports/soccer"
S="""por.1 por.2 por.taca.portugal por.taca.liga por.super_cup eng.1 eng.2 eng.3 eng.4 eng.fa eng.league_cup eng.charity esp.1 esp.2 esp.copa_del_rey esp.super_cup ita.1 ita.2 ita.coppa_italia ita.super_cup
ger.1 ger.2 ger.dfb_pokal ger.super_cup ger.playoff.relegation fra.1 fra.2 fra.coupe_de_france fra.super_cup ned.1 ned.2 ned.cup ned.supercup bel.1 bel.cup tur.1 tur.cup sco.1 sco.2 sco.cis sco.tennents sco.challenge
gre.1 aut.1 den.1 nor.1 swe.1 sui.1 cyp.1 isr.1 ukr.1 srb.1 pol.1 cze.1 cro.1 rou.1 hun.1 rus.1 irl.1 bul.1 svk.1 svn.1 aze.1
uefa.champions uefa.europa uefa.europa.conf uefa.champions_qual uefa.europa_qual uefa.europa.conf_qual uefa.super_cup
uefa.nations uefa.euro uefa.euroq fifa.world fifa.worldq.uefa fifa.worldq.conmebol fifa.worldq.concacaf fifa.worldq.afc fifa.worldq.caf fifa.worldq.ofc fifa.friendly conmebol.america concacaf.gold concacaf.nations.league caf.nations caf.nations_qual afc.asian.cup""".split()
months=[f"{y}{m:02d}" for y in (2024,2025,2026,2027) for m in range(1,13) if "202407"<=f"{y}{m:02d}"<="202701"]
c=httpx.Client(timeout=40,headers={"User-Agent":"futebol-predictor/2.0"},limits=httpx.Limits(max_connections=16))
def get(j):
    s,m=j
    for k in range(3):
        try:
            r=c.get(f"{B}/{s}/scoreboard",params={"dates":m,"limit":500})
            if r.status_code==200: return s,m,r.json().get("events",[]) or []
            if r.status_code in(400,404): return s,m,None
        except Exception: pass
        time.sleep(1)
    return s,m,None
with ThreadPoolExecutor(12) as x: ok=[s for s,_,e in x.map(get,[(s,"202610") for s in S]) if e is not None]
print("sem liga:",[s for s in S if s not in ok])
t=time.time(); rows={}; ex={}; bad=0
with ThreadPoolExecutor(12) as x:
    for s,m,ev in x.map(get,[(s,m) for s in ok for m in months]):
        if ev is None: bad+=1; continue
        for e in ev:
            q=e["competitions"][0]; n=q["status"]["type"]["name"]
            try: T={k["homeAway"]:k for k in q["competitors"]}; h,a=T["home"],T["away"]
            except Exception: continue
            g=lambda k:[k["team"].get("id"),k["team"].get("displayName"),k.get("score"),[l.get("value",l.get("displayValue")) for l in k.get("linescores") or []]]
            late=[[d.get("team",{}).get("id"),d.get("clock",{}).get("value"),d.get("clock",{}).get("displayValue"),d.get("ownGoal"),d.get("shootout")] for d in q.get("details") or [] if d.get("scoringPlay")] if n in("STATUS_FINAL_AET","STATUS_FINAL_PEN") else None
            rows.setdefault(s,[]).append([e["id"],e["date"],n,bool(q.get("neutralSite")),g(h),g(a),late,(q.get("notes") or [{}])[0].get("headline") if q.get("notes") else None])
print("erros",bad,"tempo",round(time.time()-t))
for s in ok:
    r=rows.get(s,[]); print(s,len(r),min((k[1][:10] for k in r),default=""),max((k[1][:10] for k in r),default=""),dict(collections.Counter(k[2].replace("STATUS_","") for k in r)))
json.dump(rows,open("/tmp/lab.json","w"),ensure_ascii=False,separators=(",",":"))
print("<LAB")
