"""Binance-only monotonic time calibration. Never adjust the OS clock."""
from dataclasses import dataclass
import time

@dataclass(frozen=True)
class Clock:
    server_ms: float
    mono_ns: int
    wall_ms: float
    rtt_ms: float
    uncertainty_ms: float
    samples: tuple
    def at(self, mono_ns):
        return self.server_ms+(mono_ns-self.mono_ns)/1e6
    def now(self):
        return self.at(time.monotonic_ns())
    def age_ms(self):
        return (time.monotonic_ns()-self.mono_ns)/1e6
    def healthy(self):
        # One bounded trial; do not silently keep using an old anchor.
        return 0<=self.age_ms()<=30*60*1000 and self.uncertainty_ms<=500
    def report(self):
        return {"anchor_server_ms":self.server_ms,"anchor_mono_ns":self.mono_ns,
                "anchor_wall_ms":self.wall_ms,"offset_ms":self.server_ms-self.wall_ms,
                "rtt_ms":self.rtt_ms,"uncertainty_ms":self.uncertainty_ms,
                "age_ms":self.age_ms(),"samples":list(self.samples)}

def choose(samples):
    if not samples:raise ValueError("No Binance clock samples")
    # serverTime observed somewhere in request interval, midpoint is an estimate.
    valid=[s for s in samples if s[1]>=s[0] and s[2]>=1_000_000_000_000
           and abs((s[4]-s[3])-(s[1]-s[0])/1e6)<=50]
    if not valid:raise ValueError("Clock samples invalid or wall jumped")
    a,b,server,w0,w1=min(valid,key=lambda s:s[1]-s[0])
    rtt=(b-a)/1e6
    return Clock(float(server),(a+b)//2,(w0+w1)/2,rtt,rtt/2+2,tuple(valid))

def calibrate(fetch, count=7):
    samples=[]
    for _ in range(count):
        a=time.monotonic_ns();w0=time.time_ns()/1e6
        result=fetch()
        w1=time.time_ns()/1e6;b=time.monotonic_ns()
        samples.append((a,b,int(result["serverTime"]),w0,w1))
        time.sleep(.1)
    c=choose(samples)
    if not c.healthy():raise ValueError("Binance clock uncertainty too high")
    return c
