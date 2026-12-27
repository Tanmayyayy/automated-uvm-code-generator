# The graphical interface. It only collects the settings and shows the results:
# every action runs the Python tool in the background, and the command is shown
# in the log. gui.py starts this script with three arguments: the Python program,
# the folder that holds the uvmgen package, and a config file or nothing.

package require Tk

lassign $argv python root first_config

set env(PYTHONPATH) $root
set env(PYTHONUNBUFFERED) 1         ;# show each line at once
set env(PYTHONUTF8) 1

set windows [expr {$tcl_platform(platform) eq "windows"}]

# What the window shows. Every widget that edits one of these is linked to it.
array set design {config "" module "" files "" outputs ""}
array set form {clock none period 10 reset none active low async false value ""}
array set option {seed 1 seeds 1 jobs 1 every 0 sample "" force 0}
array set setting {simulator auto vivado "" uvm "" last ""}
array set job {channel "" stopped 0}
set values [dict create]            ;# parameters that can be changed
set packages 1                      ;# this Python can read RTL and configs
set dirty 0                         ;# the form has changes that are not saved
set loading 0
set logs [dict create]              ;# table row -> log file
set details [dict create]           ;# table row -> its whole text
set reports [dict create]           ;# runs, bugs -> web page
set status "Open a config file, or start with an RTL file."

# ------------------------------------------------------------ running the tool

# Start a uvmgen command. The window stays usable, because Tcl calls read_line
# only when there is output. `done` is called with the exit code at the end.
proc start {title arguments done} {
    global job python status
    if {$job(channel) ne ""} return
    # These two need no packages, so they also work next to Vivado.
    if {[lindex $arguments 0] eq "run"} {
        set command [list $python -m uvmgen.run {*}[lrange $arguments 1 end]]
    } elseif {[lindex $arguments 0] eq "score"} {
        set command [list $python -m uvmgen.run {*}$arguments]
    } elseif {[lindex $arguments 0] eq "python"} {
        set command [list $python {*}[lrange $arguments 1 end]]
    } else {
        set command [list $python -m uvmgen {*}$arguments]
    }
    say "\n> python [join [lmap word [lrange $command 1 end] {
        expr {[regexp {[\s"]} $word] || $word eq "" ? "\"$word\"" : $word}}]]" command
    if {[catch {open |[concat $command [list 2>@1]] r} channel]} {
        say $channel error
        set status "Python could not be started"
        return
    }
    array set job [list channel $channel done $done title $title stopped 0 count 0]
    fconfigure $channel -blocking 0 -encoding utf-8
    fileevent $channel readable [list read_line $channel]
    set status "$title..."
    .progress configure -mode indeterminate
    .progress start 15
    update_buttons
}

proc read_line {channel} {
    if {[gets $channel line] >= 0} {
        if {[string index $line 0] eq "@"} {
            set fields [split $line \t]
            on_event [string range [lindex $fields 0] 1 end] [lrange $fields 1 end]
        } else {
            set tag [expr {[regexp {^(error|warning):} $line -> kind] ? $kind : ""}]
            say $line $tag
        }
    } elseif {[eof $channel]} {
        finish $channel
    }
}

proc finish {channel} {
    global job status
    fconfigure $channel -blocking 1     ;# so that close waits for the exit code
    set code 0
    if {[catch {close $channel} message options]} {
        set reason [dict get $options -errorcode]
        set code [expr {[lindex $reason 0] eq "CHILDSTATUS" ? [lindex $reason 2] : -1}]
    }
    set job(channel) ""
    .progress stop
    .progress configure -mode determinate -value 0
    if {$job(stopped)} {
        set status "$job(title): stopped"
        say "stopped" warning
    } else {
        set status "$job(title): [expr {$code == 0 ? "done" : "ended with code $code, see the log"}]"
    }
    update_buttons
    if {!$job(stopped)} {
        {*}$job(done) $code
    }
}

# Stop the tool and the simulator that it started.
proc stop {} {
    global job windows status
    if {$job(channel) eq ""} return
    set job(stopped) 1
    set status "Stopping..."
    foreach process [pid $job(channel)] {
        if {$windows} {
            catch {exec taskkill /t /f /pid $process}
        } else {
            catch {exec kill -TERM $process}
        }
    }
}

# One line of results. The fields are described in results.py, run.py and score.py.
proc on_event {kind fields} {
    global job logs details reports status
    switch $kind {
        plan {
            set job(count) 0
            .progress stop
            .progress configure -mode determinate -maximum [lindex $fields 0] -value 0
        }
        result {
            lassign $fields bench test seed verdict coverage message log
            set row [.tabs.tests.results.table insert {} end -tags $verdict \
                         -values [list $test $seed $verdict $coverage $message]]
            remember $row "$test, seed $seed: $verdict\n$message" $log
            count_one
        }
        bug {
            lassign $fields key place before after result by message log
            set table .tabs.bugs.results.table
            if {$result eq ""} {set result [expr {$message eq "" ? "not run" : "marked"}]}
            set values [list $place "$before  \u2192  $after" $result $by]
            set tag [string map {{ } _} $result]
            if {[$table exists $key]} {
                $table item $key -values $values -tags $tag
            } else {
                $table insert {} end -id $key -values $values -tags $tag
            }
            remember $key "$key at $place: $before  \u2192  $after\n$result[expr \
                {$by eq "" ? "" : " by $by"}][expr {$message eq "" ? "" : ": $message"}]" $log
            count_one
        }
        summary { set job(summary) [lindex $fields 0] }
        report { dict set reports $job(kind) [lindex $fields 0] }
    }
}

proc count_one {} {
    global job status
    incr job(count)
    if {[.progress cget -mode] eq "determinate"} {
        .progress configure -value $job(count)
        set status "$job(title): $job(count) of [expr {int([.progress cget -maximum])}]"
    }
}

proc remember {row text log} {
    dict set ::details $row $text
    dict set ::logs $row $log
}

proc say {text {tag ""}} {
    set at_end [expr {[lindex [.bottom.log yview] 1] >= 0.999}]
    .bottom.log configure -state normal
    .bottom.log insert end "$text\n" $tag
    .bottom.log configure -state disabled
    # Don't jump away from a place that somebody is reading.
    if {$at_end} {.bottom.log see end}
}

# ------------------------------------------------------------ the design

proc folder {} {
    return [file dirname $::design(config)]
}

proc choose_config {} {
    set path [tk_getOpenFile -title "Open a config file" -parent . \
                  -filetypes {{{Config files} {.yaml .yml}} {{All files} *}}]
    if {$path ne "" && [may_lose_changes]} {open_config $path}
}

proc may_lose_changes {} {
    return [expr {!$::dirty || [tk_messageBox -parent . -type yesno -icon question \
        -message "The config has changes that are not saved. Continue without them?"] eq "yes"}]
}

proc open_config {path} {
    global design setting logs details reports
    if {$::job(channel) ne ""} return
    if {$path ne $design(config)} {
        foreach table {.tabs.tests.results.table .tabs.bugs.results.table} {
            $table delete [$table children {}]
        }
        set logs [dict create]
        set details [dict create]
        set reports [dict create]
        set ::test_summary ""
        set ::bug_summary ""
        .tabs.tests.options.tests delete 0 end
    }
    array set design [list config $path module "" files "" outputs ""]
    set setting(last) $path
    save_settings
    set ::shown ""
    if {!$::packages} {
        say "Opened $path. Its settings can't be shown without the packages."
        set ::status "The tests can be run. The other steps need the packages."
        refresh_files
        list_tests
        return
    }
    start "Reading the config" [list show $path] config_read
    # `show` prints plain lines, so take them before they reach the log.
    if {$::job(channel) ne ""} {
        fileevent $::job(channel) readable [list read_setting $::job(channel)]
    }
}

proc read_setting {channel} {
    if {[gets $channel line] >= 0} {
        lappend ::shown $line
    } elseif {[eof $channel]} {
        finish $channel
    }
}

proc config_read {code} {
    global shown design form values dirty loading
    if {$code != 0} {
        foreach line $shown {say $line error}
        refresh_files
        list_tests
        return
    }
    set loading 1
    set values [dict create]
    set inputs none
    set parameters .tabs.config.parameters.table
    set ports .tabs.config.ports.table
    $parameters delete [$parameters children {}]
    $ports delete [$ports children {}]
    foreach line $shown {
        set fields [lassign [split $line \t] kind]
        switch $kind {
            module { set design(module) [lindex $fields 0] }
            file { lappend design(files) [lindex $fields 0] }
            clock {
                set form(clock) [name_or_none [lindex $fields 0]]
                set form(period) [lindex $fields 1]
            }
            reset {
                set form(reset) [name_or_none [lindex $fields 0]]
                lassign [lrange $fields 1 end] form(active) form(async)
            }
            parameter {
                lassign $fields name type value fixed
                if {$fixed eq "true"} continue
                dict set values $name $value
                $parameters insert {} end -id $name -values [list $name $type $value]
            }
            port {
                lassign $fields name direction type dims
                if {$direction eq "input"} {
                    lappend inputs $name
                } else {
                    lappend design(outputs) $name
                }
                $ports insert {} end -tags $direction \
                    -values [list $name $direction [string trim "$type $dims"]]
            }
        }
    }
    .tabs.config.form.clock configure -values $inputs
    .tabs.config.form.reset configure -values $inputs
    set form(value) ""
    set loading 0
    set dirty 0
    refresh_files
    list_tests
}

proc name_or_none {name} {
    return [expr {$name eq "" ? "none" : $name}]
}

# Tell somebody without the packages what still works.
proc check_packages {} {
    global python packages
    set packages [expr {![catch {exec $python -c "import pyslang, yaml, jinja2" 2>@1}]}]
    if {$packages} {
        pack forget .packages
        place forget .tabs.config.missing
    } else {
        pack .packages -after .top -fill x -padx 8 -pady {0 6}
        place .tabs.config.missing -relwidth 1 -relheight 1
        raise .tabs.config.missing
    }
    update_buttons
}

proc install_packages {} {
    start "Installing the packages" \
        [list python -m pip install "pyslang>=11,<12" "PyYAML>=6" "Jinja2>=3"] {apply {{code} {
            check_packages
            if {$code == 0 && $::design(config) ne ""} {open_config $::design(config)}
        }}}
}

proc changed {args} {
    if {!$::loading && $::design(module) ne ""} {
        set ::dirty 1
        update_buttons
    }
}

proc select_parameter {} {
    global form values loading
    set name [.tabs.config.parameters.table selection]
    if {$name eq ""} return
    set loading 1
    set form(value) [dict get $values $name]
    set loading 0
    update_buttons
}

proc value_typed {args} {
    global form values loading
    set table .tabs.config.parameters.table
    set name [$table selection]
    if {$loading || $name eq ""} return
    dict set values $name $form(value)
    $table set $name value $form(value)
    changed
}

# Save the form, and then run the command `next`.
proc save_config {{next refresh_files}} {
    global design form values dirty
    if {!$dirty} {
        {*}$next
        return
    }
    set arguments [list set $design(config) --clock $form(clock) --period $form(period) \
                       --reset $form(reset) --reset-active $form(active) --reset-async $form(async)]
    dict for {name value} $values {
        lappend arguments --param "$name=$value"
    }
    start "Saving the config" $arguments [list saved $next]
}

proc saved {next code} {
    if {$code == 0} {
        set ::dirty 0
        update_buttons
        {*}$next
    }
}

proc check_config {} {
    start "Checking the config against the RTL" [list check $::design(config)] nothing
}

proc update_config {} {
    start "Updating the config from the RTL" [list update $::design(config)] {apply {{code} {
        if {$code == 0} {open_config $::design(config)}
    }}}
}

proc nothing {code} {}

# ------------------------------------------------------------ a new config

proc new_design {} {
    if {[winfo exists .new]} {
        raise .new
        return
    }
    if {![may_lose_changes]} return
    toplevel .new
    wm title .new "New design from RTL"
    wm transient .new .
    ttk::frame .new.f -padding 12
    pack .new.f -fill both -expand 1
    ttk::label .new.f.help -text "SystemVerilog files, packages first:"
    listbox .new.f.files -width 70 -height 7 -selectmode browse -exportselection 0
    ttk::frame .new.f.side
    ttk::button .new.f.side.add -text "Add..." -command add_files
    ttk::button .new.f.side.remove -text "Remove" -command {
        catch {.new.f.files delete [.new.f.files curselection]}
    }
    ttk::button .new.f.side.up -text "Up" -command {move_file -1}
    ttk::button .new.f.side.down -text "Down" -command {move_file 1}
    pack {*}[winfo children .new.f.side] -fill x -pady 2
    ttk::label .new.f.module_label -text "Module:"
    ttk::entry .new.f.module -textvariable new_module
    ttk::label .new.f.module_help -text "Only needed if the files have several top modules" \
        -style Hint.TLabel
    ttk::label .new.f.config_label -text "Config file:"
    ttk::entry .new.f.config -textvariable new_config
    ttk::button .new.f.browse -text "Browse..." -command {
        set path [tk_getSaveFile -parent .new -title "Config file" -defaultextension .yaml \
                      -confirmoverwrite 0 -initialfile [file tail $new_config]]
        if {$path ne ""} {set new_config $path}
    }
    ttk::frame .new.f.buttons
    ttk::button .new.f.buttons.create -text "Create the config" -command create_config
    ttk::button .new.f.buttons.cancel -text "Cancel" -command {destroy .new}
    pack .new.f.buttons.cancel .new.f.buttons.create -side right -padx {6 0}
    grid .new.f.help - - -sticky w
    grid .new.f.files - .new.f.side -sticky nsew -pady 4 -padx {0 6}
    grid .new.f.module_label .new.f.module - -sticky we -pady {8 0}
    grid x .new.f.module_help - -sticky w
    grid .new.f.config_label .new.f.config .new.f.browse -sticky we -pady 8
    grid .new.f.buttons - - -sticky e -pady {8 0}
    grid columnconfigure .new.f 1 -weight 1
    grid rowconfigure .new.f 1 -weight 1
    set ::new_module ""
    set ::new_config ""
}

proc add_files {{paths ""}} {
    if {$paths eq ""} {
        set paths [tk_getOpenFile -parent .new -multiple 1 -title "RTL files" -filetypes {
            {{Verilog files} {.sv .v}} {{All files} *}}]
    }
    foreach path $paths {
        if {$path ni [.new.f.files get 0 end]} {.new.f.files insert end $path}
    }
    # Suggest a place next to the rtl folder, with the name of the last file.
    set last [.new.f.files get end]
    if {$last ne "" && $::new_config eq ""} {
        set folder [file dirname $last]
        if {[file tail $folder] in {rtl src hdl}} {set folder [file dirname $folder]}
        set ::new_config [file join $folder [file rootname [file tail $last]].yaml]
    }
}

proc move_file {step} {
    set list .new.f.files
    set from [$list curselection]
    if {$from eq ""} return
    set to [expr {$from + $step}]
    if {$to < 0 || $to >= [$list size]} return
    set path [$list get $from]
    $list delete $from
    $list insert $to $path
    $list selection set $to
}

proc create_config {} {
    global new_module new_config
    set files [.new.f.files get 0 end]
    if {$files eq "" || $new_config eq ""} {
        tk_messageBox -parent .new -message "Add at least one RTL file and choose a config file."
        return
    }
    set arguments [list parse {*}$files -o $new_config]
    if {$new_module ne ""} {lappend arguments -m $new_module}
    if {[file exists $new_config]} {
        set answer [tk_messageBox -parent .new -type yesno -icon warning -message \
            "[file tail $new_config] exists and may have your edits. Replace it?"]
        if {$answer ne "yes"} return
        lappend arguments --force
    }
    start "Reading the RTL" $arguments [list created $new_config]
}

proc created {path code} {
    if {$code == 0} {
        destroy .new
        set ::dirty 0
        .tabs select .tabs.config
        open_config $path
    }
}

# ------------------------------------------------------------ the testbench

proc generate {} {
    global design option
    set arguments [list generate $design(config)]
    if {$option(force)} {lappend arguments --force}
    start "Generating the testbench" $arguments {apply {{code} {
        refresh_files
        if {$code == 0} {list_tests}
    }}}
}

proc refresh_files {} {
    set table .tabs.testbench.results.table
    $table delete [$table children {}]
    if {$::design(config) ne ""} {
        foreach path [lsort [glob -nocomplain [folder]/uvm/{tb,sim}/*]] {
            if {![file isfile $path] || [file extension $path] in {.log .pb .jou}} continue
            set purpose [purpose [file tail $path]]
            $table insert {} end -id $path -tags [expr {$purpose eq "" ? "" : "yours"}] -values \
                [list [file tail [file dirname $path]]/[file tail $path] $purpose]
        }
    }
    update_buttons
}

proc purpose {name} {
    foreach {pattern text} {
        *_scoreboard.svh "Your model: what the outputs should be"
        *_seq_lib.svh "Your sequences"
        *_test_lib.svh "Your tests"
        *_coverage.svh "Your bins and crosses"
        *_if.sv "Your assertions"
    } {
        if {[string match $pattern $name]} {return $text}
    }
}

# Open a file or a web page in the program that the system uses for it.
proc open_file {path} {
    global windows tcl_platform
    if {$path eq "" || ![file exists $path]} return
    if {$windows} {
        set command [list {*}[auto_execok start] {} [file nativename $path]]
    } elseif {$tcl_platform(os) eq "Darwin"} {
        set command [list open $path]
    } else {
        set command [list xdg-open $path]
    }
    if {[catch {exec {*}$command >& [expr {$windows ? "NUL" : "/dev/null"}] &} message]} {
        say "$path could not be opened: $message" error
    }
}

# ------------------------------------------------------------ tests and bugs

proc list_tests {} {
    global python
    if {![file isdirectory [folder]/uvm/tb]} return
    set list .tabs.tests.options.tests
    set chosen [lmap n [$list curselection] {$list get $n}]
    # Short enough to wait for: it only reads the testbench's files.
    if {[catch {exec $python -m uvmgen.run --list-tests [folder]/uvm} names]} {
        say $names error
        return
    }
    $list delete 0 end
    foreach name $names {
        $list insert end $name
        if {$name in $chosen} {$list selection set end}
    }
}

proc simulator_options {} {
    global setting
    set arguments [list --simulator $setting(simulator)]
    if {$setting(vivado) ne ""} {lappend arguments --vivado $setting(vivado)}
    if {$setting(uvm) ne ""} {lappend arguments --uvm $setting(uvm)}
    return $arguments
}

proc test_options {} {
    global option
    set arguments [list --seed $option(seed) --seeds $option(seeds) \
                       -o [folder]/uvm_report --events {*}[simulator_options]]
    set list .tabs.tests.options.tests
    foreach n [$list curselection] {
        lappend arguments --test [$list get $n]
    }
    return $arguments
}

proc clear {table} {
    $table delete [$table children {}]
}

proc run_tests {} {
    global job reports
    clear .tabs.tests.results.table
    dict unset reports runs
    set ::test_summary ""
    array set job {kind runs summary ""}
    start "Running the tests" [list run [folder]/uvm {*}[test_options]] {show_summary test_summary}
}

proc inject {} {
    clear .tabs.bugs.results.table
    dict unset ::reports bugs
    set ::bug_summary ""
    start "Injecting bugs into a copy" [list inject $::design(config) --events] nothing
}

proc score {} {
    global job option
    dict unset ::reports bugs
    set ::bug_summary ""
    array set job {kind bugs summary ""}
    set arguments [list score [folder]/bugs {*}[test_options] --jobs $option(jobs)]
    if {$option(every)} {lappend arguments --every-test}
    if {$option(sample) ne ""} {lappend arguments --sample $option(sample)}
    start "Scoring the testbench" $arguments {show_summary bug_summary}
}

proc show_summary {variable code} {
    set ::$variable $::job(summary)
}

proc mark_bug {} {
    set key [.tabs.bugs.results.table selection]
    if {$key eq "" || [winfo exists .mark]} return
    toplevel .mark
    wm title .mark "Mark $key as having no effect"
    wm transient .mark .
    ttk::frame .mark.f -padding 12
    ttk::label .mark.f.text -wraplength 480 -text \
        "Only do this if no test could ever see the change. Marked bugs leave the score, \
         but the report always shows them with your reason.\n\n[dict get $::details $key]"
    ttk::label .mark.f.label -text "Reason:"
    ttk::entry .mark.f.reason -width 60 -textvariable mark_reason
    ttk::button .mark.f.save -text "Mark" -command [list save_mark $key]
    pack .mark.f -fill both -expand 1
    pack .mark.f.text .mark.f.label .mark.f.reason -anchor w -fill x -pady 3
    pack .mark.f.save -anchor e -pady {6 0}
    set ::mark_reason ""
    focus .mark.f.reason
}

proc save_mark {key} {
    if {[string trim $::mark_reason] eq ""} return
    destroy .mark
    # Inject again, so that the copy knows about the mark.
    start "Marking the bug" [list mark $::design(config) $key --reason $::mark_reason] \
        {apply {{code} {if {$code == 0} inject}}}
}

# ------------------------------------------------------------ settings

proc settings_file {} {
    global env windows
    if {$windows && [info exists env(APPDATA)]} {
        return [file join $env(APPDATA) uvmgen gui.conf]
    }
    if {[info exists env(XDG_CONFIG_HOME)]} {
        return [file join $env(XDG_CONFIG_HOME) uvmgen gui.conf]
    }
    return [file join $env(HOME) .config uvmgen gui.conf]
}

proc load_settings {} {
    global setting
    catch {
        set file [open [settings_file] r]
        fconfigure $file -encoding utf-8
        set saved [read $file]
        close $file
        foreach name [array names setting] {
            if {[dict exists $saved $name]} {set setting($name) [dict get $saved $name]}
        }
    }
}

proc save_settings {} {
    if {[catch {
        file mkdir [file dirname [settings_file]]
        set file [open [settings_file] w]
        fconfigure $file -encoding utf-8
        puts $file [array get ::setting]
        close $file
    } message]} {
        say "the settings were not saved: $message" warning
    }
}

proc choose_settings {} {
    if {[winfo exists .settings]} {
        raise .settings
        return
    }
    toplevel .settings
    wm title .settings "Simulator"
    wm transient .settings .
    ttk::frame .settings.f -padding 12
    pack .settings.f -fill both -expand 1
    ttk::label .settings.f.l1 -text "Simulator:"
    ttk::combobox .settings.f.simulator -textvariable setting(simulator) -state readonly \
        -values {auto vivado verilator}
    ttk::label .settings.f.h1 -style Hint.TLabel -text "auto uses Vivado if it finds it"
    ttk::label .settings.f.l2 -text "Vivado folder:"
    ttk::entry .settings.f.vivado -textvariable setting(vivado) -width 50
    ttk::button .settings.f.b2 -text "Browse..." -command {choose_folder vivado}
    ttk::label .settings.f.h2 -style Hint.TLabel -text "Only if it is not found, such as C:\\Xilinx\\Vivado\\2024.1"
    ttk::label .settings.f.l3 -text "UVM source folder:"
    ttk::entry .settings.f.uvm -textvariable setting(uvm)
    ttk::button .settings.f.b3 -text "Browse..." -command {choose_folder uvm}
    ttk::label .settings.f.h3 -style Hint.TLabel -text "Only for Verilator, such as uvm-core"
    ttk::button .settings.f.ok -text "Close" -command close_settings
    grid .settings.f.l1 .settings.f.simulator -sticky we -pady 2 -padx 3
    grid x .settings.f.h1 -sticky w
    grid .settings.f.l2 .settings.f.vivado .settings.f.b2 -sticky we -pady 2 -padx 3
    grid x .settings.f.h2 - -sticky w
    grid .settings.f.l3 .settings.f.uvm .settings.f.b3 -sticky we -pady 2 -padx 3
    grid x .settings.f.h3 - -sticky w
    grid .settings.f.ok - - -sticky e -pady {10 0}
    grid columnconfigure .settings.f 1 -weight 1
    wm protocol .settings WM_DELETE_WINDOW close_settings
}

proc choose_folder {name} {
    set path [tk_chooseDirectory -parent .settings -mustexist 1]
    if {$path ne ""} {set ::setting($name) $path}
}

proc close_settings {} {
    destroy .settings
    save_settings
}

# ------------------------------------------------------------ the window

# A table with a scroll bar. `columns` is a list of name, title, width, stretch.
proc table {path columns} {
    ttk::frame $path
    set names [lmap {name title width stretch} $columns {set name}]
    ttk::treeview $path.table -columns $names -show headings -selectmode browse \
        -yscrollcommand [list $path.scroll set]
    foreach {name title width stretch} $columns {
        $path.table heading $name -text $title -anchor w
        $path.table column $name -width $width -minwidth 40 -stretch $stretch
    }
    ttk::scrollbar $path.scroll -command [list $path.table yview]
    grid $path.table $path.scroll -sticky nsew
    grid columnconfigure $path 0 -weight 1
    grid rowconfigure $path 0 -weight 1
    return $path
}

proc show_details {table label} {
    set row [$table selection]
    $label configure -text [expr {[dict exists $::details $row] ? [dict get $::details $row] : ""}]
    update_buttons
}

proc open_log {table} {
    set row [$table selection]
    if {[dict exists $::logs $row]} {open_file [dict get $::logs $row]}
}

proc enable {condition args} {
    foreach widget $args {
        $widget state [expr {$condition ? "!disabled" : "disabled"}]
    }
}

# The only place that decides which buttons can be used.
proc update_buttons {} {
    global job design dirty reports packages
    set idle [expr {$job(channel) eq ""}]
    set have [expr {$idle && $design(config) ne ""}]
    set read [expr {$have && $design(module) ne ""}]
    set bench [expr {$have && [file isdirectory [folder]/uvm/sim]}]
    set bugs [expr {$have && [file exists [folder]/bugs/bugs.json]}]
    set bug [.tabs.bugs.results.table selection]

    enable [expr {!$idle && !$job(stopped)}] .top.stop
    enable $idle .top.open .packages.install
    enable [expr {$idle && $packages}] .top.new
    enable $read .tabs.config.buttons.check .tabs.config.buttons.update \
        .tabs.testbench.buttons.generate
    enable [expr {$design(config) ne ""}] .tabs.config.buttons.edit
    enable [expr {$read && $dirty}] .tabs.config.buttons.save
    enable [expr {[.tabs.config.parameters.table selection] ne ""}] .tabs.config.parameters.edit.value
    enable $bench .tabs.tests.options.run
    enable [expr {$read && $bench}] .tabs.bugs.options.inject
    enable $bugs .tabs.bugs.options.score
    enable [expr {[dict exists $reports runs]}] .tabs.tests.options.report
    enable [expr {[dict exists $reports bugs]}] .tabs.bugs.options.report
    enable [expr {$read && $bug ne "" && [.tabs.bugs.results.table set $bug result] eq "missed"}] \
        .tabs.bugs.options.mark
    .top.path configure -text [expr {$design(config) eq "" ? "" : \
        ".../[join [lrange [file split $design(config)] end-2 end] /]"}]
    wm title . "[expr {$design(config) eq "" ? "" : "[file tail $design(config)][expr {
        $dirty ? " (not saved)" : ""}] - "}]UVM testbench generator"
}

proc build_config_tab {tab} {
    ttk::frame $tab -padding 10
    set f [ttk::labelframe $tab.form -text "Clock and reset" -padding 8]
    ttk::label $f.l1 -text "Clock:"
    ttk::combobox $f.clock -textvariable form(clock) -state readonly -width 16
    ttk::label $f.l2 -text "Period (ns):"
    ttk::entry $f.period -textvariable form(period) -width 8
    ttk::label $f.l3 -text "Reset:"
    ttk::combobox $f.reset -textvariable form(reset) -state readonly -width 16
    ttk::label $f.l4 -text "Active:"
    ttk::combobox $f.active -textvariable form(active) -state readonly -width 8 -values {low high}
    ttk::checkbutton $f.async -text "Works without a clock edge (asynchronous)" \
        -variable form(async) -onvalue true -offvalue false
    ttk::label $f.hint -style Hint.TLabel -wraplength 330 \
        -text "The tool guesses these from the RTL, so check them."
    grid $f.l1 $f.clock $f.l2 $f.period -sticky w -pady 3 -padx 3
    grid $f.l3 $f.reset $f.l4 $f.active -sticky w -pady 3 -padx 3
    grid $f.async - - - -sticky w -pady 3 -padx 3
    grid $f.hint - - - -sticky w -padx 3

    set p [ttk::labelframe $tab.parameters_frame -text "Parameters" -padding 8]
    # The table's name is short because other procedures use it.
    table $tab.parameters {name Name 120 0 type Type 90 0 value Value 120 1}
    $tab.parameters.table configure -height 5
    ttk::frame $tab.parameters.edit
    ttk::label $tab.parameters.edit.label -text "Value of the selected parameter:"
    ttk::entry $tab.parameters.edit.value -textvariable form(value) -width 14
    pack $tab.parameters.edit.label -side left
    pack $tab.parameters.edit.value -side left -fill x -expand 1 -padx 6
    grid $tab.parameters.edit - -sticky we -pady {6 0}
    pack $tab.parameters -in $p -fill both -expand 1

    set o [ttk::labelframe $tab.ports_frame -text "Ports" -padding 8]
    table $tab.ports {name Name 130 0 direction Direction 95 0 type Type 240 1}
    pack $tab.ports -in $o -fill both -expand 1

    ttk::frame $tab.buttons
    ttk::button $tab.buttons.save -text "Save" -command save_config
    ttk::button $tab.buttons.check -text "Check against RTL" -command check_config
    ttk::button $tab.buttons.update -text "Update from RTL" -command {
        if {[may_lose_changes]} update_config
    }
    ttk::button $tab.buttons.edit -text "Open the file" -command {open_file $design(config)}
    pack {*}[winfo children $tab.buttons] -side left -padx {0 6}

    grid $f $o -sticky nsew -padx 4 -pady 4
    grid $p ^ -sticky nsew -padx 4 -pady 4
    grid $tab.buttons - -sticky w -padx 4 -pady {6 0}
    grid columnconfigure $tab 1 -weight 1
    grid rowconfigure $tab 1 -weight 1
    raise $tab.parameters
    raise $tab.ports
    bind $tab.parameters.table <<TreeviewSelect>> select_parameter

    # Covers the tab while there is nothing to show in it.
    ttk::label $tab.missing -anchor center -justify center -text \
        "The settings can't be shown, because this Python lacks some packages.\n\
         Use \"Install them\" above, or go on with the tabs Tests and Injected bugs."
}

proc build_testbench_tab {tab} {
    ttk::frame $tab -padding 10
    ttk::label $tab.help -wraplength 900 -text \
        "Generating again keeps the code that you wrote between the \"uvmgen user\" lines. The\
         model in the scoreboard is yours to write: until then, tests end as INCOMPLETE.\
         Double-click a file to open it."
    ttk::frame $tab.buttons
    ttk::button $tab.buttons.generate -text "Generate" -command {save_config generate}
    ttk::checkbutton $tab.buttons.force -variable option(force) \
        -text "Replace files edited outside the user lines (keeps a .bak copy)"
    pack $tab.buttons.generate $tab.buttons.force -side left -padx {0 10}
    table $tab.results {file File 280 0 purpose "Where your code goes" 400 1}
    pack $tab.help -anchor w -pady {0 6}
    pack $tab.buttons -anchor w -pady 6
    pack $tab.results -fill both -expand 1
    bind $tab.results.table <Double-1> {open_file [%W identify row %x %y]}
}

proc build_tests_tab {tab} {
    ttk::frame $tab -padding 10
    set f [ttk::frame $tab.options]
    ttk::label $f.l1 -text "Tests (none selected: all)"
    listbox $f.tests -selectmode multiple -height 6 -width 28 -exportselection 0
    ttk::frame $f.seeds
    ttk::label $f.seeds.l1 -text "First seed:"
    ttk::spinbox $f.seeds.first -textvariable option(seed) -from 0 -to 999999 -width 6
    ttk::label $f.seeds.l2 -text "Seeds:"
    ttk::spinbox $f.seeds.count -textvariable option(seeds) -from 1 -to 99 -width 4
    pack {*}[winfo children $f.seeds] -side left -padx {0 4}
    ttk::button $f.run -text "Run the tests" -command run_tests
    ttk::button $f.report -text "Open the report" -command {open_file [dict get $reports runs]}
    pack {*}[winfo children $f] -fill x -pady 3
    table $tab.results {test Test 190 0 seed Seed 50 0 verdict Result 100 0
        coverage Coverage 95 0 message "First problem" 260 1}
    ttk::label $tab.summary -textvariable test_summary -style Summary.TLabel
    ttk::label $tab.details -wraplength 700
    layout_results $tab
}

proc build_bugs_tab {tab} {
    ttk::frame $tab -padding 10
    set f [ttk::frame $tab.options]
    ttk::button $f.inject -text "1. Inject bugs into a copy" -command inject
    ttk::label $f.hint -style Hint.TLabel -wraplength 220 -text \
        "The original RTL is never changed. The score uses the tests and seeds of the Tests tab."
    ttk::checkbutton $f.every -variable option(every) -text "Run every test on each bug"
    ttk::frame $f.sample
    ttk::label $f.sample.l1 -text "Only"
    ttk::entry $f.sample.count -textvariable option(sample) -width 6
    ttk::label $f.sample.l2 -text "bugs (empty: all)"
    ttk::frame $f.jobs
    ttk::spinbox $f.jobs.count -textvariable option(jobs) -from 1 -to 32 -width 4
    ttk::label $f.jobs.l1 -text "at a time (Verilator only)"
    pack {*}[winfo children $f.sample] -side left -padx {0 4}
    pack {*}[winfo children $f.jobs] -side left -padx {0 4}
    ttk::button $f.score -text "2. Score the tests" -command score
    ttk::button $f.report -text "Open the report" -command {open_file [dict get $reports bugs]}
    ttk::button $f.mark -text "Mark as no effect..." -command mark_bug
    pack {*}[winfo children $f] -fill x -pady 3
    table $tab.results {place Place 130 0 change Change 330 1 result Result 80 0 by "Caught by" 180 1}
    ttk::label $tab.summary -textvariable bug_summary -style Summary.TLabel
    ttk::label $tab.details -wraplength 700
    layout_results $tab
}

proc layout_results {tab} {
    grid $tab.options $tab.summary -sticky nw -padx 4
    grid ^ $tab.results -sticky nsew -padx 4 -pady 4
    grid ^ $tab.details -sticky w -padx 4
    grid columnconfigure $tab 1 -weight 1
    grid rowconfigure $tab 1 -weight 1
    bind $tab.results.table <<TreeviewSelect>> [list show_details %W $tab.details]
    bind $tab.results.table <Double-1> {open_log %W}
}

proc build_window {} {
    global windows
    if {!$windows && [tk windowingsystem] eq "x11"} {
        ttk::style theme use clam
        foreach font {TkDefaultFont TkTextFont TkHeadingFont TkMenuFont} {
            font configure $font -family "DejaVu Sans" -size 10
        }
        ttk::style configure . -background #f3f4f6 -bordercolor #c4c8ce \
            -lightcolor #f3f4f6 -darkcolor #f3f4f6 -troughcolor #e2e5e9
        ttk::style configure TButton -background #ffffff -padding {10 4}
        ttk::style map TButton -background {disabled #f3f4f6 active #e8eefc}
        ttk::style configure TNotebook.Tab -background #e2e5e9 -padding {12 5}
        ttk::style map TNotebook.Tab -background {selected #ffffff}
        ttk::style configure Treeview.Heading -background #e8eaee -padding {4 3}
        ttk::style configure TProgressbar -background #2563eb
        . configure -background #f3f4f6
        option add *Toplevel.background #f3f4f6
    }
    ttk::style configure Hint.TLabel -foreground #666666
    ttk::style configure Summary.TLabel -font TkHeadingFont
    # Rows must be tall enough for the font on every display.
    ttk::style configure Treeview -rowheight [expr {[font metrics TkDefaultFont -linespace] + 5}]

    ttk::frame .top -padding 8
    ttk::button .top.new -text "New from RTL..." -command new_design
    ttk::button .top.open -text "Open config..." -command choose_config
    ttk::label .top.path -style Summary.TLabel
    ttk::button .top.settings -text "Simulator..." -command choose_settings
    ttk::button .top.stop -text "Stop" -command stop
    pack .top.new .top.open -side left -padx {0 6}
    pack .top.stop .top.settings -side right -padx {6 0}
    pack .top.path -side left -padx 6

    ttk::frame .packages -padding 6 -relief solid
    ttk::label .packages.text -wraplength 760 -text \
        "This Python has no pyslang, PyYAML and Jinja2, or is older than 3.10. Running and\
         scoring still work. Reading RTL, generating and injecting need those packages."
    ttk::button .packages.install -text "Install them" -command install_packages
    pack .packages.text -side left
    pack .packages.install -side right

    ttk::notebook .tabs
    build_config_tab .tabs.config
    build_testbench_tab .tabs.testbench
    build_tests_tab .tabs.tests
    build_bugs_tab .tabs.bugs
    .tabs add .tabs.config -text "1. Config"
    .tabs add .tabs.testbench -text "2. Testbench"
    .tabs add .tabs.tests -text "3. Tests"
    .tabs add .tabs.bugs -text "4. Injected bugs"

    ttk::frame .bottom
    text .bottom.log -height 9 -wrap word -state disabled -font TkFixedFont \
        -yscrollcommand {.bottom.scroll set} -borderwidth 1 -relief solid
    ttk::scrollbar .bottom.scroll -command {.bottom.log yview}
    pack .bottom.scroll -side right -fill y
    pack .bottom.log -side left -fill both -expand 1
    .bottom.log tag configure command -foreground #0550ae
    .bottom.log tag configure error -foreground #cf222e
    .bottom.log tag configure warning -foreground #9a6700

    ttk::frame .status -padding {8 4}
    ttk::label .status.text -textvariable status
    pack .status.text -side left
    ttk::progressbar .progress -length 220
    pack .progress -in .status -side right
    raise .progress

    pack .top -fill x
    pack .status -side bottom -fill x
    pack .bottom -side bottom -fill both -padx 8
    pack .tabs -fill both -expand 1 -padx 8 -pady {0 8}

    foreach {tag color} {PASSED #1a7f37 FAILED #cf222e ERROR #cf222e INCOMPLETE #9a6700
                         TIMEOUT #9a6700 caught #1a7f37 missed #cf222e unclear #9a6700
                         no_effect #666666 marked #666666 not_run #666666} {
        .tabs.tests.results.table tag configure $tag -foreground $color
        .tabs.bugs.results.table tag configure $tag -foreground $color
    }
    .tabs.testbench.results.table tag configure yours -foreground #0550ae

    foreach name {clock period reset active async} {
        trace add variable ::form($name) write changed
    }
    trace add variable ::form(value) write value_typed
    wm protocol . WM_DELETE_WINDOW quit
    wm minsize . 860 600
    wm geometry . 1060x760
}

proc quit {} {
    if {$::job(channel) ne ""} {
        if {[tk_messageBox -parent . -type yesno -icon question \
                 -message "\"$::job(title)\" is still running. Stop it and close?"] ne "yes"} return
        stop
        # Wait for the simulators to end, but not forever.
        set timer [after 10000 {set ::job(channel) ""}]
        while {$::job(channel) ne ""} {vwait ::job(channel)}
        after cancel $timer
    } elseif {![may_lose_changes]} return
    destroy .
}

set test_summary ""
set bug_summary ""
load_settings
build_window
update_buttons
check_packages
if {$first_config ne ""} {
    open_config $first_config
} elseif {$setting(last) ne "" && [file exists $setting(last)]} {
    open_config $setting(last)
}
