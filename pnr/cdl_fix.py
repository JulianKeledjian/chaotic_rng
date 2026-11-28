#!/usr/bin/env python3
"""Rewrite the PDK standard-cell CDL for KLayout LVS: antenna-cell diode lines
'dN a b model AREA PERIM $m=M' (positional) -> 'DN a b model AREA=.. PJ=.. M=..'."""
import re
import sys
t = open(sys.argv[1]).read()
t = re.sub(r"(?m)^([dD]\S*)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+\$m=(\d+)\s*$",
           lambda m: f"D{m[1][1:]} {m[2]} {m[3]} {m[4]} AREA={m[5]} PJ={m[6]} M={m[7]}", t)
open(sys.argv[2], "w").write(t)
