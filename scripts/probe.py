import httpx,json,collections
B="https://site.api.espn.com/apis/site/v2/sports/soccer"
S="por.1 por.taca.portugal por.taca.liga eng.fa eng.league_cup esp.copa_del_rey ita.coppa_italia ger.dfb_pokal fra.coupe_de_france ned.cup bel.cup tur.cup sco.cup sco.cis sco.tennents por.super_cup esp.super_cup ita.super_cup uefa.champions uefa.europa uefa.europa.conf uefa.champions_qual uefa.europa_qual uefa.europa.conf_qual uefa.super_cup uefa.nations uefa.euro uefa.euroq fifa.world fifa.worldq.uefa fifa.friendly esp.2 ita.2 ger.2 fra.2".split()
c=httpx.Client(timeout=40,headers={"User-Agent":"futebol-predictor/2.0"})
ex={}
for s in S:
    o=[]
    for d in ("20250701-20260630","20260701-20261222","20261223-20270131"):
        try:
            r=c.get(f"{B}/{s}/scoreboard",params={"dates":d,"limit":1000}); e=r.json().get("events",[]) if r.status_code==200 else None
        except Exception as x: e=None; r=x
        if e is None: o.append(str(getattr(r,'status_code',r))); continue
        st=collections.Counter(k["competitions"][0]["status"]["type"]["name"] for k in e); o.append((len(e),dict(st)))
        for k in e:
            n=k["competitions"][0]["status"]["type"]["name"]
            if n in("STATUS_FINAL_AET","STATUS_FINAL_PEN") : ex.setdefault(n,k)
        if e and d.startswith("20261223"): o.append(sorted({k["date"][:10] for k in e})[:6])
    print(s,o,flush=True)
for n,k in ex.items():
    q=k["competitions"][0]; print(n,q["date"],q.get("neutralSite"),[ (t["homeAway"],t["team"]["id"],t["team"]["displayName"],t.get("score"),t.get("linescores"),t.get("shootoutScore")) for t in q["competitors"]]); print(json.dumps(q.get("details"))[:1800]); print(list(q),list(k))
