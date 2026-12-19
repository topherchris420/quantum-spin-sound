"""Run standalone with no Ollama or Signal Room processes on the default ports."""
import asyncio
import json
import math
import os
import statistics
import subprocess
import sys
from pathlib import Path

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

ROOT = Path(__file__).parent
BASE = "http://127.0.0.1:8000"
URL = "ws://127.0.0.1:8000/ws"


async def synthetic_ollama(reader, writer):
    try:
        header = await reader.readuntil(b"\r\n\r\n")
        size = next(int(line.split(b":",1)[1]) for line in header.split(b"\r\n")
                    if line.lower().startswith(b"content-length:"))
        packet = json.loads(await reader.readexactly(size))
        assert header.startswith(b"POST /api/generate HTTP/")
        assert packet["model"] == "llama3.2" and packet["stream"] is False
        await asyncio.sleep(.40)
        data = b'{"response":"UNCERTAIN: The packet does not identify a cause."}'
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n" +
                     b"Content-Length: " + str(len(data)).encode() + b"\r\n\r\n" + data)
        await writer.drain()
    finally:
        writer.close()
        await writer.wait_closed()


async def exercise(expected_mode):
    loop=asyncio.get_running_loop()
    async with connect(URL,origin=BASE) as ws:
        async def feed():
            start=loop.time()
            def pulse(t):
                return .5+.22*math.cos(2*math.pi*.91*t)+.12*math.sin(2*math.pi*1.47*t)
            while True:
                t=loop.time()-start
                if t<6:
                    a,b=pulse(t),pulse(t-.233)
                else:
                    a,b=.5+.4*math.sin(2*math.pi*8*t),.5+.4*math.sin(2*math.pi*10*t)
                await ws.send(json.dumps(dict(source="demo",t=t,a=a,b=b)))
                await asyncio.sleep(1/30)
        sender=asyncio.create_task(feed())
        intervals, receipts, prior, resolved=[],[],None,False
        try:
            async with asyncio.timeout(19):
                while len(receipts)<4:
                    d=json.loads(await ws.recv())
                    if d["type"]=="receipt":
                        assert d["mode"]==expected_mode, d
                        receipts.append(d)
                        continue
                    now=loop.time()
                    if prior is not None: intervals.append(now-prior)
                    prior=now
                    if d["lag_ms"] is not None and abs(d["lag_ms"]-233)<=34: resolved=True
                    for k in ("sync_score","phase_lag","tension_index"): assert 0<=d[k]<=1
            median=statistics.median(intervals)
            assert resolved and .025 < median < .047 and len(intervals)>180
            assert [r["agent"] for r in receipts]==["James","Jasmine","Luca","Elena"]
            assert receipts[-1]["verdict"]=="UNCERTAIN"
            if expected_mode=="ollama":
                # With four delayed responses, telemetry must keep flowing during inference.
                assert max(intervals) < .35, max(intervals)
            print(f"{expected_mode}: {len(intervals)} intervals, median {median*1000:.1f} ms, four ordered receipts")
        finally:
            sender.cancel()
            await asyncio.gather(sender,return_exceptions=True)


async def main():
    env={**os.environ,"SIGNAL_PORT":"8000","SIGNAL_MOCK":"0","SIGNAL_MODEL":"llama3.2"}
    process=subprocess.Popen([sys.executable,"server.py"],cwd=ROOT,env=env)
    try:
        async with httpx.AsyncClient(trust_env=False) as client:
            for _ in range(50):
                if process.poll() is not None:
                    raise RuntimeError("server.py exited during startup")
                try:
                    r=await client.get(BASE)
                    if r.is_success: break
                except httpx.TransportError:
                    pass
                await asyncio.sleep(.15)
            else: raise RuntimeError("could not reach http://127.0.0.1:8000")
            assert "Signal Room" in r.text and "camera=(self)" in r.headers["Permissions-Policy"]
        try:
            async with connect(URL,origin="https://unrelated.example"): pass
        except InvalidStatus as e:
            assert e.response.status_code==403
        else: raise AssertionError("cross-origin connection was accepted")
        await exercise("rules")
        async with await asyncio.start_server(synthetic_ollama,"127.0.0.1",11434):
            await exercise("ollama")
    finally:
        process.terminate()
        try: process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

if __name__=="__main__":
    asyncio.run(main())
