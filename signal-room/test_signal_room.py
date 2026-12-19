import asyncio
import json
import unittest

import numpy as np

import server

class EngineTests(unittest.TestCase):
    def test_both_lead_directions(self):
        rng=np.random.default_rng(2026)
        motion=rng.normal(size=150)
        for k in (-11,-3,0,5,15):
            with self.subTest(k=k):
                result=server.analyze(motion,np.roll(motion,k))
                self.assertEqual(result["lag_ms"],round(1000*k/30))
                self.assertGreater(result["sync_score"],.999)
                self.assertAlmostEqual(result["phase_lag"], .5+k/30, places=4)

    def test_periodic_ambiguous_flat_and_inverse(self):
        t=np.arange(150)/30
        wave=np.cos(2*np.pi*3*t)
        self.assertIsNone(server.analyze(wave,wave)["lag_ms"])
        self.assertEqual(server.analyze(wave,np.ones(150))["quality"],"quiet / flat")
        motion=np.random.default_rng(4).normal(size=150)
        r=server.analyze(motion,-np.roll(motion,4))
        self.assertAlmostEqual(r["correlation"],-1)
        self.assertEqual(r["lag_ms"],133)

    def test_tension_and_spectral_phase(self):
        t=np.arange(150)/30
        def low(s): return np.cos(2*np.pi*1.2*s)+.15*np.cos(2*np.pi*.82*s)
        p=server.analyze(low(t),low(t-.2))
        self.assertLess(p["tension_index"],.03)
        self.assertAlmostEqual(p["phase_deg"],-86,delta=8)
        r=server.analyze(np.sin(2*np.pi*8*t),np.sin(2*np.pi*10*t))
        self.assertGreater(r["tension_index"],.95)

    def test_window_gap_and_validation(self):
        s=server.Stream()
        for j in range(161):
            s.ingest(dict(source="demo",a=.5,b=.5,t=j/30),j/30)
        self.assertEqual(s.snapshot(5.4)["quality"],"quiet / flat")
        s.ingest(dict(source="demo",a=float('nan'),b=.5,t=5.4),5.4)
        self.assertEqual(s.snapshot(6)["quality"],"waiting for samples")
        s.ingest(dict(source="live",a=.5,b=.5,t=.01),6)
        self.assertLess(s.snapshot(6)["progress"],.01)

    def test_trigger_rules(self):
        g=server.Trigger()
        m=dict(quality="observable lag", progress=1, tension_index=.2,sync_score=.1)
        fired=[]
        for k in range(121):  # 2 s near zero, then 2 s of clear evidence
            t=k/30
            fired.append(g.check(dict(m,sync_score=.1 if t<2 else .9),t))
        reasons=[r for r in fired if r]
        self.assertEqual(len(reasons),1)
        self.assertIn("sync shifted: rose",reasons[0])
        self.assertIsNone(g.check(dict(m,tension_index=.8,sync_score=.9),4.1))  # cooldown
        self.assertIn("tension crossed",g.check(dict(m,tension_index=.8,sync_score=.9),9.1))

    def test_ollama_contract_and_verdict_guard(self):
        class Client:
            def __init__(self): self.packets=[]
            async def post(self,url,json):
                self.packets.append((url,json))
                class Reply:
                    def raise_for_status(self): pass
                    def json(self): return {"response":"PASS: This caused that."}
                return Reply()
        async def run():
            q,r=asyncio.Queue(),asyncio.Queue()
            client=Client()
            m={"lag_ms":200,"sync_score":.8,"phase_deg":None}
            await q.put((1,"test",m))
            worker=asyncio.create_task(server.tribunal(q,r,client))
            try:
                records=[await asyncio.wait_for(r.get(),1) for i in range(4)]
                self.assertEqual([x["agent"] for x in records],["James","Jasmine","Luca","Elena"])
                self.assertEqual(records[-1]["verdict"],"UNCERTAIN")
                self.assertTrue(records[-1]["message"].startswith("UNCERTAIN"))
                self.assertEqual(len(client.packets),4)
                self.assertEqual(client.packets[0][0],server.OLLAMA)
                self.assertEqual(len(json.loads(client.packets[-1][1]["prompt"])["prior_roles"]),3)
            finally:
                worker.cancel()
                await asyncio.gather(worker,return_exceptions=True)
        original=server.FORCE_RULES
        try:
            server.FORCE_RULES=False
            asyncio.run(run())
        finally:
            server.FORCE_RULES=original

class FakeWifi:
    """Stands in for server.WIFI so these tests need no radio."""
    enabled=True
    def __init__(self,levels): self.levels=iter(levels)
    def level(self,now=None): return next(self.levels,None)
    def status(self): return dict(source="synthetic",label="simulated room",state="live",motion=.4,moving=True)


class WifiServerTests(unittest.TestCase):
    def setUp(self):
        self.original=server.WIFI
    def tearDown(self):
        server.WIFI=self.original

    def test_wifi_source_takes_a_from_the_sensor(self):
        rng=np.random.default_rng(8)
        wifi=rng.uniform(.1,.9,175)
        server.WIFI=FakeWifi(wifi)
        # The sensor's level trails the movement by DELAY_S (12 frames at 30 Hz):
        # a sound made with the movement arrives 12 frames before its level.
        shift=round(server.wifi_motion.DELAY_S*30)
        self.assertAlmostEqual(shift,server.wifi_motion.DELAY_S*30)
        mic=np.concatenate([wifi[shift:],np.full(shift,.5)])
        s=server.Stream()
        for j in range(175):
            # The page's own "a" is ignored in Wi-Fi mode.
            s.ingest(dict(source="wifi",a=.99,b=float(mic[j]),t=j/30),j/30)
        m=s.snapshot(175/30)
        self.assertEqual(m["source"],"wifi")
        self.assertEqual(m["wifi"]["state"],"live")
        self.assertAlmostEqual(m["trace"][-1][0],round(wifi[-1],3),places=3)
        self.assertEqual(m["lag_ms"],0)
        self.assertGreater(m["sync_score"],.99)

    def test_no_wifi_reading_means_no_sample(self):
        server.WIFI=FakeWifi([])
        s=server.Stream()
        s.ingest(dict(source="wifi",a=.5,b=.5,t=1),1)
        self.assertEqual(s.snapshot(1)["quality"],"waiting for samples")

    def test_wifi_rules_and_config(self):
        m={"lag_ms":200,"sync_score":.8,"phase_deg":None,"source":"wifi"}
        lines=[server.rules(i,m) for i in range(4)]
        self.assertIn("radio channel",lines[0])
        self.assertIn("Wi-Fi motion leads sound",lines[2])
        self.assertTrue(lines[3].startswith("UNCERTAIN"))
        from fastapi.testclient import TestClient
        client=TestClient(server.app,base_url="http://127.0.0.1:8000")
        self.assertEqual(client.get("/config").json(),{"wifi":None})
        server.WIFI=FakeWifi([])
        self.assertEqual(client.get("/config").json()["wifi"]["label"],"simulated room")


if __name__=="__main__":
    unittest.main()
