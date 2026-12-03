# Shared Make rules for genesispy demos.
#
# Per-demo layout (mirrors Genesis2/demo/<name>/):
#   <demo>/Makefile          # 3-line shim (TOP, INPUTS, include ../genesispy.mk)
#   <demo>/genesis_src/*.vpy # Verilog-py sources
#   <demo>/config.{json,py}  # optional, demo root (not all demos have these)
#
# A per-demo Makefile sets:
#   TOP         := top
#   INPUTS      := top.vpy ...   # bare names; resolved via --src-path genesis_src
#   JSON_CONFIG := config.json   # optional
# then `include ../genesispy.mk`.
#
# Legacy XML configs: convert once with `genesispy-xml2json in.xml out.json`.
#
# Optional overrides:
#   OUTPUTDIR     (default: genesis_synth)
#   EXTRA_FLAGS   (passed verbatim to genesispy)
#   SIMULATOR     (xrun | vcs | vlog | verilator | iverilog; default: verilator)
#   SIM_TOP       (default: $(TOP))
#   VERILINT      (slang | verilator; default: verilator)
#   VERILATOR_FLAGS, SLANG_FLAGS
#                 (extra flags for the matching `vlint` linter, e.g. a
#                  warning waiver for generated code that lints clean
#                  elsewhere)

ifeq ($(strip $(TOP)),)
$(error genesispy.mk: TOP is not set)
endif
ifeq ($(strip $(INPUTS)),)
$(error genesispy.mk: INPUTS is not set)
endif
ifeq ($(wildcard genesis_src/.),)
$(error genesispy.mk: expected sources under ./genesis_src/ -- did you forget to move them?)
endif
ifneq ($(strip $(JSON_CONFIG)),)
CONFIG_FLAG := --json-cfg $(JSON_CONFIG)
CONFIG_DEP  := $(JSON_CONFIG)
else
CONFIG_FLAG :=
CONFIG_DEP  :=
endif

# CFG_CONFIG is composable: layered on top of JSON, or used standalone.
ifneq ($(strip $(CFG_CONFIG)),)
CONFIG_FLAG += --cfg $(CFG_CONFIG)
CONFIG_DEP  += $(CFG_CONFIG)
endif

OUTPUTDIR ?= genesis_synth
RAWDIR    := genesis_raw
SIM_TOP   ?= $(TOP)
SIMULATOR ?= verilator
VERILINT  ?= verilator

VERILATOR_FLAGS ?=
SLANG_FLAGS     ?=

GENESISPY ?= genesispy
PYTHON    ?= python3

GEN_INPUT_FLAGS := $(addprefix --input ,$(INPUTS))
SRC_FILES      := $(addprefix genesis_src/,$(INPUTS))
DEPEND         := $(OUTPUTDIR)/$(TOP).depend
CLEAN_SH       := $(OUTPUTDIR)/genesispy_clean.sh
VLOG_VF        ?= genesis_vlog.vf

# Jinja2-flavour twin sources (opt-in via `make gen-j2`). genesis_src.j2/
# carries the same INPUTS rewritten with {% %}/{{ }}/{# #} delimiters;
# outputs land in a parallel genesis_synth.j2/ tree so the default genesis
# flow is untouched. The generated Python modules get their own directory too:
# the generator imports them back, so under make -j a shared one would let one
# flavour's run elaborate the other's modules.
SRCDIR_J2      ?= genesis_src.j2
OUTPUTDIR_J2   ?= genesis_synth.j2
RAWDIR_J2      := genesis_raw.j2
SRC_FILES_J2   := $(addprefix $(SRCDIR_J2)/,$(INPUTS))
DEPEND_J2      := $(OUTPUTDIR_J2)/$(TOP).depend
CLEAN_SH_J2    := $(OUTPUTDIR_J2)/genesispy_clean.sh
VLOG_VF_J2     ?= genesis_vlog.j2.vf
# Each run removes the log it is given, so a shared one would lose one flavour's messages.
LOG_J2         ?= genesispy.j2.log

# Full command lines as variables so the recipe and stamp cannot drift.
# Note: a double-quote inside EXTRA_FLAGS would break the printf quoting below.
GEN_CMD    := $(GENESISPY) $(GEN_INPUT_FLAGS) --top $(TOP) $(CONFIG_FLAG) \
	    --src-path genesis_src --out-dir $(OUTPUTDIR) \
	    --vf-out $(VLOG_VF) $(EXTRA_FLAGS)
GEN_CMD_J2 := $(GENESISPY) --j2 $(GEN_INPUT_FLAGS) --top $(TOP) $(CONFIG_FLAG) \
	    --src-path $(SRCDIR_J2) --out-dir $(OUTPUTDIR_J2) --raw-dir $(RAWDIR_J2) \
	    --vf-out $(VLOG_VF_J2) --log $(LOG_J2) $(EXTRA_FLAGS)

# Stamp files record the last command line used; rewritten only when content
# changes. A changed command line also removes the product, and both happen
# while make reads this file: make reads a target's mtime before it runs any
# prerequisite's recipe, so a product removed by a stamp recipe would still
# count as up to date whenever the new stamp's coarse mtime ties with it.
# Only goals that build the product do this, and not under make -n.
FLAGSTAMP    := $(VLOG_VF).flags
FLAGSTAMP_J2 := $(VLOG_VF_J2).flags

GOALS   := $(or $(MAKECMDGOALS),gen)
DRY_RUN := $(findstring n,$(firstword -$(MAKEFLAGS)))

# $(call differ,A,B) is non-empty unless the two strings are equal.
differ = $(subst $(1),,$(2))$(subst $(2),,$(1))

# $(call restamp,STAMP,CMD,PRODUCT,GOALS-THAT-BUILD-IT). $(file) rather than
# the shell, which would strip quotes and expand $VAR in the stamp it writes.
restamp = $(if $(DRY_RUN),,$(if $(filter $(4),$(GOALS)),\
    $(if $(call differ,$(file <$(1)),$(strip $(2))),\
        $(file >$(1),$(strip $(2)))$(shell rm -f $(3)))))

$(call restamp,$(FLAGSTAMP),$(GEN_CMD),$(VLOG_VF),gen pylint lint vlint sim $(VLOG_VF))
$(call restamp,$(FLAGSTAMP_J2),$(GEN_CMD_J2),$(VLOG_VF_J2),gen-j2 $(VLOG_VF_J2))

# Lets make -n, which writes no stamp, still plan the build.
$(FLAGSTAMP) $(FLAGSTAMP_J2): ;

.PHONY: gen gen-j2 cleangen cleansim clean pylint vlint lint sim help

# The stamp rule and depfile rules precede gen textually; set default goal explicitly.
.DEFAULT_GOAL := gen

# A failed recipe must not leave a partial, up-to-date product behind.
.DELETE_ON_ERROR:

# Pull in the generated depfiles so include()'d leaves also trigger rebuilds.
# First build: files absent -> -include skips silently; $(SRC_FILES) drives it.
-include $(DEPEND)
-include $(DEPEND_J2)

gen: $(VLOG_VF)

# Genesis2-style product list at the demo root, written directly by
# genesispy via --vf-out. Suppresses the default <top>.vlist pair.
# genesispy leaves an output file alone when its content is unchanged, so the
# rule touches its target: otherwise a newer stamp keeps re-running it forever.
$(VLOG_VF): $(SRC_FILES) $(CONFIG_DEP) $(FLAGSTAMP)
	$(GEN_CMD)
	@touch $@

gen-j2: $(VLOG_VF_J2)

$(VLOG_VF_J2): $(SRC_FILES_J2) $(CONFIG_DEP) $(FLAGSTAMP_J2)
	$(GEN_CMD_J2)
	@touch $@

cleangen:
	rm -rf $(RAWDIR) $(OUTPUTDIR) genesis_verif
	rm -rf $(RAWDIR_J2) $(OUTPUTDIR_J2)
	rm -f $(DEPEND) $(CLEAN_SH) $(VLOG_VF) $(FLAGSTAMP)
	rm -f $(DEPEND_J2) $(CLEAN_SH_J2) $(VLOG_VF_J2) $(FLAGSTAMP_J2)

cleansim:
	rm -rf obj_dir csrc simv.daidir work
	rm -rf xcelium.d INCA_libs cov_work .simvision *.shm
	rm -rf *.daidir
	rm -f $(SIM_TOP).vvp
	rm -f simv ucli.key vc_hdrs.h transcript vsim.wlf
	rm -f xrun.log xrun.history xrun.key xmsim.key xmverilog.key
	rm -f irun.log irun.history irun.key
	rm -f ncsim.log ncvlog.log ncelab.log
	rm -f *.wlf *.vcd *.fst *.log

clean: cleangen cleansim

# The j2 modules are compiled when a gen-j2 run has left them.
pylint: gen
	@echo "Compiling generated Python modules..."
	$(PYTHON) -m py_compile $(RAWDIR)/*.py $$(find $(RAWDIR_J2) -name '*.py' 2>/dev/null)

lint: pylint vlint

vlint: gen
ifeq ($(VERILINT),slang)
	slang --lint-only -Weverything -Wpedantic $(SLANG_FLAGS) --top $(SIM_TOP) -f $(VLOG_VF)
else ifeq ($(VERILINT),verilator)
	verilator --lint-only $(VERILATOR_FLAGS) --top-module $(SIM_TOP) -f $(VLOG_VF)
else
	$(error vlint: unknown VERILINT='$(VERILINT)' (slang|verilator))
endif

# GENESISPY_SIM_STOP enables the `$finish` in demos that have no stimulus of
# their own, so their `sim` run terminates instead of waiting on a clock edge
# that never arrives.
sim: gen
ifeq ($(SIMULATOR),xrun)
	xrun -sv -access +rwc -64bit +define+SIMULATION+GENESISPY_SIM_STOP -f $(VLOG_VF) -top $(SIM_TOP)
else ifeq ($(SIMULATOR),vcs)
	vcs -sverilog +define+SIMULATION+GENESISPY_SIM_STOP -f $(VLOG_VF) -top $(SIM_TOP) -o simv && ./simv
else ifeq ($(SIMULATOR),vlog)
	vlog -sv +define+SIMULATION+GENESISPY_SIM_STOP -f $(VLOG_VF) && vsim -c -do "run -all; quit" $(SIM_TOP)
else ifeq ($(SIMULATOR),verilator)
	verilator --binary -Wno-fatal --timing --assert -CFLAGS -std=c++20 \
	    +define+SIMULATION+GENESISPY_SIM_STOP --top-module $(SIM_TOP) -f $(VLOG_VF) \
	    -Mdir obj_dir && obj_dir/V$(SIM_TOP)
else ifeq ($(SIMULATOR),iverilog)
	iverilog -g2012 -DSIMULATION -DGENESISPY_SIM_STOP -s $(SIM_TOP) -o $(SIM_TOP).vvp -f $(VLOG_VF) && vvp $(SIM_TOP).vvp
else
	$(error sim: unknown SIMULATOR='$(SIMULATOR)' (xrun|vcs|vlog|verilator|iverilog))
endif

# Per-demo Makefiles can set HELP_LOCAL := 1 before the include and provide
# their own `help:` recipe.
ifndef HELP_LOCAL
help:
	@echo "genesispy demo targets:"
	@echo "  gen     - elaborate $(TOP) from genesis_src/$(INPUTS) (default)"
	@echo "  gen-j2  - elaborate $(TOP) from $(SRCDIR_J2)/$(INPUTS) using --j2 (outputs under $(OUTPUTDIR_J2)/)"
	@echo "  pylint  - py_compile generated Python modules"
	@echo "  vlint   - lint generated Verilog (VERILINT=slang|verilator; default verilator)"
	@echo "  lint    - run pylint + vlint"
	@echo "  sim     - run simulation (SIMULATOR=xrun(cadence)|vcs(synopsys)|vlog(mentor)|verilator|iverilog; default verilator)"
	@echo "  cleangen - remove genesispy elaboration outputs"
	@echo "  cleansim - remove simulator intermediates (all engines)"
	@echo "  clean    - cleangen + cleansim"
	@echo ""
	@echo "Variables (current values):"
	@echo "  TOP         = $(TOP)"
	@echo "  INPUTS      = $(INPUTS)"
	@echo "  JSON_CONFIG = $(JSON_CONFIG)"
	@echo "  OUTPUTDIR   = $(OUTPUTDIR) (only genesis_synth is git-ignored)"
	@echo "  SIMULATOR   = $(SIMULATOR)"
	@echo "  VERILINT    = $(VERILINT)"
	@echo "  VERILATOR_FLAGS = $(VERILATOR_FLAGS)"
	@echo "  SLANG_FLAGS     = $(SLANG_FLAGS)"
endif
