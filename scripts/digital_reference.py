"""Independent integer oracle; direct history slicing instead of rolling sums.

Vector line (op 1): coarse raw code fault capture_fault eligible weights seeds
history sums samples out probe saturation. `out` is the output-stream bit
(CONTROL 11:10), `probe` marks a noise-monitor probe acquisition (CONTROL 18),
`saturation` is the sticky saturation flag after the sample.
"""
from __future__ import annotations
import random
from pathlib import Path

BANDS = ((2,6),(6,14),(14,30),(30,62))
SEEDS = [0x1ace,0xbeef,0x5317,0xcafe]
WORDS = 25            # configuration words carried by the vectors (0..24)
TAILS = 0x8614a1      # rev-7 tail codes (word 13)
HEALTH = 0x018040     # RCT 64, APT max 768 (word 15)
MONITOR = 0x3d1898    # every 2^8, delta 9, 2^6 pairs, band 4..15/16 (word 24)
BOUNDS = (32512, 25600, 25600, 25600, 16384, 16384, 16384, 16384)


def monitor_word(period=8, delta=9, pairs=6, lo=4, hi=15):
    return period | (delta << 4) | (pairs << 10) | (lo << 14) | (hi << 18)


def configuration(mode=1, weights=None, adapt=False, window=8, training=16, mux=0,
                  extra=0, monitor=MONITOR):
    """extra: additional CONTROL bits (rev 8: 11:10 output, 13 overlap,
    16 hold on saturation, 18 noise monitor, 22:19 background adaptation)."""
    words=[0]*WORDS
    words[:13]=[1|2|4|(24 if adapt else 0)|(mode<<5)|(mux<<7)|extra,13,7,window,training,
                *SEEDS,256,64,1,100]
    words[13]=TAILS; words[15]=HEALTH; words[24]=monitor
    words[16:24]=[(w & 65535) for w in (weights or [0]*8)]
    return words


def packed(values, bits):
    return sum((v & ((1<<bits)-1)) << (bits*i) for i,v in enumerate(values))


class Reference:
    def __init__(self, cfg):
        self.cfg=cfg
        self.weights=[v if v<32768 else v-65536 for v in cfg[16:24]]
        self.seeds=cfg[5:9].copy()
        self.history=[1]*62  # reset to bipolar +1, the model's convention
        self.samples=0
        self.acquisitions=0   # every capture, probes included (wraps at 2^16)
        self.accepted=0       # non-probe captures (wraps at 2^16)
        self.saturation=0

    def sample(self, coarse, raw):
        control=self.cfg[0]
        mode=(control>>5)&3 if control&2 else 0
        out_select=(control>>10)&3
        hold=(control>>16)&1
        monitor=(control>>18)&1
        background_log2=(control>>19)&15
        probe_log2=self.cfg[24]&15
        delta=(self.cfg[24]>>4)&63
        fast_features=[1,*self.history[:2],coarse]
        sums=[sum(2*b-1 for b in self.history[a:b]) for a,b in BANDS]
        total=sum(w*(2*f-1) for w,f in zip(self.weights[:4],fast_features)) if mode else 0
        if mode==2:
            total+=sum(w*s//(b-a) for w,s,(a,b) in zip(self.weights[4:],sums,BANDS))
        elif mode==3:
            products=0
            generator=(control>>7)&3
            pipes=[0]*4
            def pipelined(j):  # generator 2: flip-flop after every MUX, stage i <- state bit 15-i
                code=min(65535,32768+2*self.weights[j+4]); state=self.seeds[j]; now=0
                for i in range(16):
                    previous=(pipes[j]>>(i-1))&1 if i else 0
                    now|=((code>>i)&1 if (state>>(15-i))&1 else previous)<<i
                pipes[j]=now
                return now>>15
            def advance(j):
                state=self.seeds[j]
                self.seeds[j]=((state<<1)&65535)|(((state>>15)^(state>>13)^(state>>12)^(state>>10))&1)
            if generator==2:
                for t in range(16):
                    for j in range(4): pipelined(j); advance(j)
            for t in range(1<<self.cfg[3]):
                for j,(a,b) in enumerate(BANDS):
                    code=32768+2*self.weights[j+4]
                    if generator==1:  # MUX chain: the highest set state bit picks the code bit
                        top=self.seeds[j].bit_length()-1
                        bit=1 if code>65535 else (code>>top)&1
                    elif generator==2: bit=pipelined(j)
                    else: bit=int(self.seeds[j] < code)
                    products+=1 if bit==self.history[a+t%(b-a)] else -1
                    advance(j)
            total+=products*16384//(1<<self.cfg[3])
        code=((abs(total)+128)//256)*(1 if total>=0 else -1)
        training=self.samples<self.cfg[4]
        learning=training and ((mode and control&8) or (mode>=2 and control&16))
        warmed=self.samples >= (62 if mode>=2 else 2)
        mask=(1<<probe_log2)-1
        probe=bool(monitor and not learning and warmed and (self.acquisitions & mask)==mask)
        probe_sign=(self.acquisitions>>probe_log2)&1
        over=abs(code)>200
        fault=over and not hold
        if over and hold:
            self.saturation=1
        applied=max(-200,min(200,code))
        if probe:
            applied=max(-200,min(200,applied+(delta if probe_sign else -delta)))
        if not fault:
            code=applied
        else:
            self.saturation=1
        eligible=int(not learning and warmed)
        capture_fault=0
        out=raw
        if not fault:
            self.acquisitions=(self.acquisitions+1)&65535
            if probe:
                eligible=0
            else:
                out=coarse if out_select==1 else raw^coarse if out_select==2 else raw
                background=background_log2 and not training and \
                    (self.accepted & ((1<<background_log2)-1))==0
                for k in range(8):
                    if (learning or background) and ((k<4 and mode and control&8) or (k>=4 and mode>=2 and control&16)):
                        if k<4:
                            delta_w=self.cfg[1]*(1 if raw==fast_features[k] else -1)
                        else:
                            numerator=self.cfg[2]*sums[k-4]
                            length=BANDS[k-4][1]-BANDS[k-4][0]
                            delta_w=((abs(numerator)+length//2)//length)*(1 if numerator>=0 else -1)
                            delta_w*=2*raw-1
                        new=self.weights[k]+delta_w
                        if abs(new)>BOUNDS[k]:
                            self.saturation=1
                            capture_fault|=int(not hold)
                        self.weights[k]=max(-BOUNDS[k],min(BOUNDS[k],new))
                self.history=[raw]+self.history[:-1]
                self.samples=min(65535,self.samples+1)
                self.accepted=(self.accepted+1)&65535
        after_sums=[sum(2*bit-1 for bit in self.history[a:b]) for a,b in BANDS]
        return f"1 {coarse} {raw} {code} {int(fault)} {capture_fault} {eligible} " + \
            f"{packed(self.weights,16):032x} {packed(self.seeds,16):016x} " + \
            f"{packed(self.history,1):016x} {packed(after_sums,7):07x} {self.samples} " + \
            f"{out} {int(probe)} {self.saturation}\n", fault or capture_fault


def vectors(path: Path):
    rng=random.Random(0x180)
    lines=[]
    def case(cfg,count=80,pattern=None,coarse_pattern=None):
        lines.append(f"0 {packed(cfg,24):0{6*WORDS}x}\n")
        model=Reference(cfg)
        for n in range(count):
            coarse=coarse_pattern(n) if coarse_pattern else rng.randrange(2)
            raw=pattern(n) if pattern else rng.randrange(2)
            line,fault=model.sample(coarse,raw)
            lines.append(line)
            if fault: break
    for mode in range(4):
        case(configuration(mode,[173,-371,503,-239,800,-1211,1973,333],True,5),100)
    # Each lag boundary and both signed SC endpoints, seeded phase and holds.
    for sign in (-1,1):
        for mode in (2,3):
            case(configuration(mode,[0,0,0,0,sign*16384,0,0,0],window=6),70,lambda n:int(n%7==0))
    for window in (5,8,12):
        case(configuration(3,[128,-128,0,0,8101,-7357,128,-128],window=window),5)
    # CONTROL bits 8:7: both MUX-chain generators, learning, both endpoints, windows, random weights.
    for mux in (1,2):
        case(configuration(3,[173,-371,503,-239,800,-1211,1973,333],True,5,mux=mux),100)
        for sign in (-1,1):
            case(configuration(3,[0,0,0,0,sign*16384,0,0,0],window=6,mux=mux),70,lambda n:int(n%7==0))
        for window in (5,8,12):
            case(configuration(3,[128,-128,0,0,8101,-7357,128,-128],window=window,mux=mux),5)
        for n in range(6):
            case(configuration(3,[rng.randrange(-2000,2001) for _ in range(4)]+
                               [rng.randrange(-16384,16385) for _ in range(4)],bool(n&1),
                               rng.choice((5,6,8)),mux=mux),10)
        case(configuration(2,[173,-371,503,-239,800,-1211,1973,333],True,5,mux=mux),20)  # ignored outside mode 3
    for n in range(12):
        case(configuration(rng.choice((1,2,3)),[rng.randrange(-2000,2001) for _ in range(8)],
                           bool(n&1),rng.choice((5,6,8))),10)
    # Trim overflow, fast/slow learning saturation, symmetric half-code rounding.
    case(configuration(1,[25600,-25600,-25600,0,0,0,0,0]),1)
    case(configuration(1,[32512,0,0,0,0,0,0,0],True),1,lambda n:1)      # w0 bound +/-127 codes
    case(configuration(1,[0,25600,0,0,0,0,0,0],True),1,lambda n:1)      # w1 bound +/-100 codes
    case(configuration(2,[0,0,0,0,16384,0,0,0],True),1,lambda n:0)
    for weight in (128,-128,384,-384):
        case(configuration(1,[weight,0,0,0,0,0,0,0]),1)
    # Revision 8. Slow-path overlap (CONTROL 13) is bit-identical: same oracle.
    for mux in (0,1,2):
        case(configuration(3,[173,-371,503,-239,800,-1211,1973,333],True,5,mux=mux,extra=1<<13),40)
    case(configuration(2,[173,-371,503,-239,800,-1211,1973,333],True,5,extra=1<<13),80)
    # Hold on saturation (CONTROL 16): clamp code and weights, flag, continue.
    case(configuration(1,[25600,-25600,-25600,0,0,0,0,0],extra=1<<16),4)
    case(configuration(1,[32512,0,0,0,0,0,0,0],True,extra=1<<16),4,lambda n:1)
    case(configuration(2,[0,0,0,0,16384,0,0,0],True,extra=1<<16),4,lambda n:0)
    # Output select (CONTROL 11:10): coarse q and raw XOR q.
    for select in (1,2):
        case(configuration(2,[173,-371,503,-239,800,-1211,1973,333],True,5,extra=select<<10),30)
    # Background adaptation (CONTROL 22:19 = k): learning continues after training.
    for k in (1,3):
        case(configuration(2,[173,-371,503,-239,800,-1211,1973,333],True,5,training=70,
                           extra=k<<19),120)
    # Noise-alive probes (CONTROL 18): every 4th post-training acquisition, +/-9 codes.
    for mode in (1,2):
        case(configuration(mode,[2560,-371,503,-239,800,-1211,1973,333],False,5,
                           extra=1<<18,monitor=monitor_word(2,9,2)),120)
    case(configuration(1,[0]*8,False,extra=1<<18,monitor=monitor_word(2,63,2)),20)
    # Overflowing code held at +200 (CONTROL 16): probes clamp at +/-200.
    case(configuration(1,[25600,25600,25600,0,0,0,0,0],False,extra=(1<<18)|(1<<16),
                       monitor=monitor_word(2,40,2)),16,lambda n:1,lambda n:1)
    for opcode in (2,3):
        lines.append(f"0 {packed(configuration(3),24):0{6*WORDS}x}\n{opcode}\n")
    path.write_text("".join(lines))
    return sum(line.startswith("1 ") for line in lines)
