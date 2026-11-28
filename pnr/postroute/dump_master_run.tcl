read_db /work/chaotic_rng/pnr/run/results/gf180/chaotic_rng/base/6_final.odb
set m [[ord::get_db] findMaster CHAOTIC_RNG_ANALOG]
set u [[[ord::get_db] getTech] getDbUnitsPerMicron]
set f [open /work/chaotic_rng/pnr/postroute/master_run.txt w]
puts $f "SIZE [expr {[$m getWidth]/double($u)}] [expr {[$m getHeight]/double($u)}]"
foreach t [$m getMTerms] { foreach p [$t getMPins] { foreach g [$p getGeometry] {
  puts $f [format "PIN %s %s %.3f %.3f %.3f %.3f" [$t getName] [[$g getTechLayer] getName] [expr {[$g xMin]/double($u)}] [expr {[$g yMin]/double($u)}] [expr {[$g xMax]/double($u)}] [expr {[$g yMax]/double($u)}]]
} } }
foreach g [$m getObstructions] { puts $f [format "OBS %s %.3f %.3f %.3f %.3f" [[$g getTechLayer] getName] [expr {[$g xMin]/double($u)}] [expr {[$g yMin]/double($u)}] [expr {[$g xMax]/double($u)}] [expr {[$g yMax]/double($u)}]] }
close $f
