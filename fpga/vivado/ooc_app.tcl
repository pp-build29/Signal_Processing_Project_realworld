# ooc_app.tcl -- out-of-context synthesis + place + route of the receiver chain on the XC7S50 at 100 MHz, for the cost of the
# application extension: top rx_chain_app (gearbox, random fading and decision-directed path all present, driven from free
# inputs) against rx_chain_syn (the same chain with every extension tied off, i.e. the original design).  Level L4 (chain only,
# no UART or board I/O).
# Responsible member: Bhavyam Shankar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
#
# Usage (from fpga/vivado):  vivado -mode batch -nojournal -log build/ooc_app.log -source ooc_app.tcl -tclargs rx_chain_app
# Reports in build/ooc_<top>/ ; a summary line is appended to reports/ooc_app_summary.txt
set here [file dirname [file normalize [info script]]]
set top  [expr {[llength $argv] > 0 ? [lindex $argv 0] : "rx_chain_app"}]
set part xc7s50csga324-1
set out  [file join $here build ooc_$top]
file mkdir $out
file mkdir [file join $here reports]
cd $here

set rtl [file join $here .. rtl]
set mid [file join $here .. .. midterm_mtr-22 2_code_and_results_by_phase 09_P7-P8_RTL code]
foreach f {rx_chain_syn.v rx_chain_app.v mu_ctrl_syn.v sos_fading_syn.v lms_rx_syn.v chan_front_syn.v var_ctrl_syn.v} {
    read_verilog [file join $rtl $f]
}
foreach f {lfsr_noise.v prbs15.v} { read_verilog [file join $mid $f] }
read_xdc -mode out_of_context [file join $here ooc_clk.xdc]
synth_design -top $top -part $part -mode out_of_context -generic B_MUL=12 -generic B_ACC=16 -generic RND=1
report_utilization -file [file join $out util_synth.rpt]
opt_design
place_design
route_design
report_utilization          -file [file join $out util_routed.rpt]
report_utilization -hierarchical -file [file join $out util_routed_hier.rpt]
report_timing_summary       -file [file join $out timing_routed.rpt] -max_paths 10
report_timing               -file [file join $out worst_path.rpt] -max_paths 1 -nworst 1

set wns  [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
set util [report_utilization -return_string]
regexp {\| Slice LUTs\s+\|\s+(\d+)}      $util -> lut
regexp {\| Slice Registers\s+\|\s+(\d+)} $util -> ff
regexp {\| DSPs\s+\|\s+(\d+)}            $util -> dsp
set line [format "%s  %s B_MUL=12 B_ACC=16 RND=1  DSP48E1=%d  LUT=%d  FF=%d  WNS@100MHz=%.3f ns  (routed, out-of-context, chain only)" \
          [clock format [clock seconds] -format {%Y-%m-%d %H:%M}] $top $dsp $lut $ff $wns]
puts $line
set fh [open [file join $here reports ooc_app_summary.txt] a]
puts $fh $line
close $fh
