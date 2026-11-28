read_db /work/chaotic_rng/pnr/run/results/gf180/chaotic_rng/base/2_4_floorplan_pdn.odb
set block [ord::get_db_block]
set dbu [[ord::get_db_tech] getDbUnitsPerMicron]
set inst [$block findInst analog]
set ib [$inst getBBox]
puts "analog bbox um: [expr {[$ib xMin]/double($dbu)}] [expr {[$ib yMin]/double($dbu)}] [expr {[$ib xMax]/double($dbu)}] [expr {[$ib yMax]/double($dbu)}] orient [$inst getOrient]"
proc boxes {net} {
  set out {}
  foreach sw [$net getSWires] { foreach b [$sw getWires] { if {[$b isVia]} continue; lappend out [list [[$b getTechLayer] getName] [$b xMin] [$b yMin] [$b xMax] [$b yMax]] } }
  return $out
}
proc ov {a b} { lassign $a la ax0 ay0 ax1 ay1; lassign $b lb bx0 by0 bx1 by1; expr {$la eq $lb && $ax0 < $bx1 && $bx0 < $ax1 && $ay0 < $by1 && $by0 < $ay1} }
set ana {}; foreach n {VDDA VSSA} { foreach b [boxes [$block findNet $n]] { lappend ana [concat $n $b] } }
set clash 0; set over_macro 0; set layers {}
foreach n {VDD VSS} {
  foreach b [boxes [$block findNet $n]] {
    foreach a $ana { if {[ov $b [lrange $a 1 end]]} { incr clash; puts "  clash: $n $b with $a" } }
    lassign $b l x0 y0 x1 y1
    if {$x0 < [$ib xMax] && [$ib xMin] < $x1 && $y0 < [$ib yMax] && [$ib yMin] < $y1} { incr over_macro; if {$over_macro <= 3} { puts "  over macro: $n $b" } }
    # ring sides: long shapes outside the core
    if {($x1-$x0) > 900*$dbu} { dict lappend layers h $l } elseif {($y1-$y0) > 900*$dbu} { dict lappend layers v $l }
  }
}
puts "VDD/VSS shapes overlapping VDDA/VSSA straps: $clash"
puts "VDD/VSS shapes overlapping the analog macro: $over_macro"
puts "long horizontal shapes on: [lsort -unique [dict get $layers h]]; long vertical on: [lsort -unique [dict get $layers v]]"
foreach n {VDDA VSSA VDD VSS} { set bt [$block findBTerm $n]; puts "$n bterm: [expr {$bt ne "NULL"}] pins [expr {$bt ne "NULL" ? [llength [$bt getBPins]] : 0}]" }
