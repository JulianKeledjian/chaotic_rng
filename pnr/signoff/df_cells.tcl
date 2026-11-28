read_db /work/chaotic_rng/pnr/run/results/gf180/chaotic_rng/base/6_final.odb
set block [ord::get_db_block]
set dbu [[ord::get_db_tech] getDbUnitsPerMicron]
set f [open /work/chaotic_rng/pnr/signoff/df_points.txt]
set hist [dict create]
while {[gets $f line] >= 0} {
  lassign $line rule x y
  set px [expr {int($x*$dbu)}]; set py [expr {int($y*$dbu)}]
  set found "none"
  foreach inst [$block getInsts] {
    set b [$inst getBBox]
    if {$px >= [$b xMin] && $px <= [$b xMax] && $py >= [$b yMin] && $py <= [$b yMax]} { set found [[$inst getMaster] getName]; break }
  }
  dict incr hist "$rule $found"
}
foreach k [dict keys $hist] { puts "$k: [dict get $hist $k]" }
