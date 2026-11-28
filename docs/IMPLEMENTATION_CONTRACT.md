# Electrical implementation contract

## 1. Physical state and map

The held differential state is

```text
x[n] = H+ - H-
```

The two input pairs share the same differential current output nodes:

```text
Pair A (normal):        gate(MA+) = H+, gate(MA-) = H-
Pair B (anti-parallel): gate(MB+) = H-, gate(MB-) = H+
```

In the approximately linear region:

```text
i_delta = (gA - gB) * x[n]
```

During the fold:

```text
Q=1: gA=gH, gB=gL
Q=0: gA=gL, gB=gH
```

Therefore the destination bank should see approximately

```text
i_delta = (gH-gL) * abs(x[n])
x[n+1] = Vref - a*abs(x[n])
a = (gH-gL)*Tupdate/Cstate
```

The implementation must demonstrate this from transistor currents; an output XOR is not an acceptable substitute.

## 2. StrongARM timing

The dynamic latch is precharged through four PMOS reset devices. The pair-current nodes connect to LP/LN only during `PHI_L`.

Required sequence:

```text
precharge -> route arm -> evaluate -> static digital capture -> isolate
```

The dynamic outputs are level-restored by CMOS inverters. Static retention resides in the digital capture registers unless an explicit SR+DONE circuit is added.

## 3. Ping-pong banks

At any time:

- one bank is the held source through `H0/H1`;
- the other bank may be preset and written through `W0/W1`;
- source and destination selections must not short the two banks;
- bank selection changes only after the integration path is isolated.

Use break-before-make controls and verify charge injection.

## 4. State isolation buffers

The buffers are present for reverse isolation from latch and routing kickback, not for DC gate current. They may be replaced by a passive sampled replica only after transient simulations show that the held state and fold branch remain correct.

## 5. Integration and common-mode loop

`PHI_U` connects D+/D- to W+/W-. The PMOS sourcing paths restore common-mode current while the anti-parallel pairs generate the differential sink current. The CMFB must be stable for every bank voltage, pair mode and PVT corner.

## 6. V4 binary trim DAC

The digital code is offset-binary:

```text
c in [-200,200]
d = 256 + c
```

For bit k:

```text
sPk = ET & !d[k]
sNk = ET &  d[k]
```

A fixed +1 branch is included. Ideally:

```text
I(LP)-I(LN) = -2*c*Iunit
I(LP)+I(LN) = 512*Iunit
```

The DAC is active only during the entropy comparison and must be disabled for the coarse comparison and physical fold.

## 7. V5 stochastic slow path (retained reference)

Each lane receives a deterministic bipolar product bit `z_j`. It sources one accumulator node and sinks the other. The four lane currents sum on A+/A-.

Required sequence:

```text
R_A=1: reset A+/A- to VCM
R_A=0, E_A=1: accumulate product stream
E_A=0: non-overlap guard
E_H=1: held gm cell applies constant correction to LP/LN
```

Mandatory invariants:

```text
!(E_A && E_H)
!(R_A && (E_A || E_H))
z_b[j] == !z[j]
```

The LFSR/SNG is deterministic. It receives no entropy credit. Its phase is part of the known system state when computing conditional entropy.

## 8. V4 versus V5

Unchanged from V4 to V5:

- StrongARM and anti-parallel pairs;
- storage banks;
- state buffers;
- fold/integration/CMFB path;
- binary trim DAC;
- coarse and entropy comparison modes.

Added in V5:

- `BSCN/BSCP` references;
- four SC current lanes;
- differential A+/A- accumulator;
- held complementary gm cell;
- reset/accumulate/hold controls and deterministic product streams.

## 9. Current digital correction implementation

The selected system uses `CHAOTIC_RNG_ANALOG`: the V4 physical circuitry and
binary DAC, with no analogue SC lanes or accumulator. All corrections are
computed in `rtl/digital/`, combined digitally, range-checked to +/-200 and
held as one DAC code throughout the entropy comparison. Physical state,
folding, isolation and CMFB requirements above still apply.

SPI selects bypass, fast DFE, binary multiscale or stochastic multiscale
arithmetic. A validated configuration is committed only at idle or an isolated
iteration boundary, then restarts physical preset, history and training.
`DIGITAL_SYSTEM.md` defines the exact fixed-point formats, serial protocol,
registered pin binding, timing and fault contract. The original V4/V5 tops
remain comparison fixtures; the new system top is `chaotic_rng_system`.
