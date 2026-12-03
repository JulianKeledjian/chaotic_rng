# POST_PDN: bring the analogue macro's supply ring (pins VDD/VSS -> nets
# VDDA/VSSA) to the cell's left edge as Metal5 straps and boundary pins.
# The macro's Metal5 stubs on its (placed) left edge are extended to x = 0.
# They cross the digital ring's vertical sides, which are on Metal4.
set block [ord::get_db_block]
set tech  [ord::get_db_tech]
set m5    [$tech findLayer Metal5]
set inst  [$block findInst analog]
set ibox  [$inst getBBox]
set xleft [$ibox xMin]
set ylow  [$ibox yMin]
set mw    [[$inst getMaster] getWidth]
set orient [$inst getOrient]
if {$orient ni {R0 MY}} { error "analog_supply.tcl handles R0/MY placements only (got $orient)" }
foreach {net_name pin_name sig} {VDDA VDD POWER VSSA VSS GROUND} {
  set net [$block findNet $net_name]
  if {$net == "NULL"} { set net [odb::dbNet_create $block $net_name] }
  $net setSpecial
  $net setSigType $sig
  set iterm [$inst findITerm $pin_name]
  if {[$iterm getNet] == "NULL"} { $iterm connect $net }
  $iterm setSpecial
  set swire [odb::dbSWire_create $net ROUTED]
  set bterm [$block findBTerm $net_name]
  if {$bterm == "NULL"} { set bterm [odb::dbBTerm_create $net $net_name] }
  $bterm setSigType $sig
  $bterm setIoType INOUT
  set n 0
  foreach mpin [[[$inst getMaster] findMTerm $pin_name] getMPins] {
    foreach geom [$mpin getGeometry] {
      if {[$geom getTechLayer] != $m5} { continue }
      # master -> design coordinates (LEF origin 0 0; R0 or MY)
      if {$orient == "R0"} {
        set x0 [expr {$xleft + [$geom xMin]}]
      } else {
        set x0 [expr {$xleft + $mw - [$geom xMax]}]
      }
      set y0 [expr {$ylow + [$geom yMin]}]
      set y1 [expr {$ylow + [$geom yMax]}]
      # stubs that touch the placed macro's left edge
      if {$x0 != $xleft} { continue }
      odb::dbSBox_create $swire $m5 0 $y0 $xleft $y1 STRIPE
      set bpin [odb::dbBPin_create $bterm]
      odb::dbBox_create $bpin $m5 0 $y0 [expr {[$tech getDbUnitsPerMicron] * 2}] $y1
      $bpin setPlacementStatus FIRM
      incr n
    }
  }
  puts "analog supply: $net_name -> $n Metal5 straps to the left cell edge"
  if {$n == 0} { error "no $pin_name stubs found on the analogue macro's left edge" }
}
# Digital Metal5 strap stubs left between the core ring and the macro (the
# macro blocks the rest of the strap) can coincide with an analogue strap:
# remove any that lie left of the macro within 3 um of a VDDA/VSSA strap
# (revision 13: 1 um left two orphan Via4 half-arrays on the ring 1.8 um from
# the VSSA strap, with no Metal5 wire over their 0.24 um gap: MT.2a),
# together with their Via4 stacks onto the ring and the boundary-pin copies
# the PDN made of them (define_pdn_grid -pins). DEF pin shapes are drawn as
# metal in the GDS, so a leftover pin shape alone shorts VDD to VDDA.
set gap [expr {[$tech getDbUnitsPerMicron] * 3}]
set corridors {}
foreach n {VDDA VSSA} {
  foreach sw [[$block findNet $n] getSWires] {
    foreach b [$sw getWires] { lappend corridors [list [expr {[$b yMin] - $gap}] [expr {[$b yMax] + $gap}]] }
  }
}
proc in_corridor {b corridors} {
  foreach c $corridors {
    if {[$b yMin] < [lindex $c 1] && [lindex $c 0] < [$b yMax]} { return 1 }
  }
  return 0
}
set removed 0
set vias 0
set pins 0
foreach n {VDD VSS} {
  foreach sw [[$block findNet $n] getSWires] {
    foreach b [$sw getWires] {
      if {[$b xMax] > $xleft || ![in_corridor $b $corridors]} { continue }
      if {[$b isVia]} {
        # only Via4 (Metal4-Metal5) stacks belong to a Metal5 stub
        set v [$b getBlockVia]
        if {$v == "NULL"} { set v [$b getTechVia] }
        if {$v == "NULL" || [$v getTopLayer] != $m5} { continue }
        odb::dbSBox_destroy $b; incr vias
      } elseif {[$b getTechLayer] == $m5} {
        odb::dbSBox_destroy $b; incr removed
      }
    }
  }
  # the PDN makes one pin per net with a box per shape: remove only the box
  foreach bpin [[$block findBTerm $n] getBPins] {
    foreach b [$bpin getBoxes] {
      if {[$b getTechLayer] == $m5 && [$b xMax] <= $xleft && [in_corridor $b $corridors]} {
        odb::dbBox_destroy $b; incr pins
      }
    }
  }
}
puts "analog supply: removed $removed digital Metal5 stub(s), $vias Via4 stack(s) and $pins pin shape(s) beside the analogue straps"
