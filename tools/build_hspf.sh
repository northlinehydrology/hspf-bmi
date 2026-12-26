#!/bin/bash
# Build stock HSPF 12.5 with gfortran, and the same HSPF with hspf-bmi's driver hooks.
#
#   tools/build_hspf.sh [build-dir]        (default: build/ in this checkout)
#
# Downloads RESPEC's HSPF source (github.com/respec/FORTRAN, tag 12.5.3.0), checks its SHA-256, and compiles
# RESPEC's lib3.0 libraries as the Windows build does, choosing the gfortran / Unix variant of each
# system-dependent file. Nothing in HSPF is changed. Both programs link fortran/crintp.f, which defines COMMON
# /CRINTP/ at the largest size RESPEC's include files declare it, so every linker gives it that size. Writes:
#
#   <build>/stock/hspf    HSPF's batch program (HSPFBAT.FOR with Hspsta.for), as RESPEC's batch build
#   <build>/step/hspf     the same library objects, with HSPF_INI and EXT_UPDATE from fortran/hspf_bmi_hooks.f90
#                         and the main program fortran/hspf_bmi_main.f90 (HSPFBAT's calls, UCI name as argument)
#   <build>/hspfmsg.wdm   HSPF's message file, from the source
#   <build>/osvmap.json   where each variable sits in an operation's OSV (tools/osvmap.py)
#   <build>/BUILD.txt     source, checksum, compiler, flags and whether the build has HEC-DSS
#
# HEC-DSS (HSPFBMI_DSS): both programs read and write HEC-DSS files when they link RESPEC's HSPDSS library and the
# HEC-DSS library in RESPEC's source (lib3.0/SRC/hec) in place of HSPNODSS; the build then also writes
# <build>/dssdump, which prints a DSS file's time series (docs/hecdss.md). Unset (the default), the build tries it and,
# if that library doesn't compile or link with this compiler, builds without it and says so. HSPFBMI_DSS=1 requires
# it (the build fails instead), and HSPFBMI_DSS=0 leaves it out.
#
# Needs bash, curl, tar, Python 3 ($HSPFBMI_PYTHON, else python3 or python) and gfortran. On Windows, an MSYS2 or
# Git bash with gfortran on the PATH; the programs are hspf.exe.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
B=$(mkdir -p "${1:-$ROOT/build}" && cd "${1:-$ROOT/build}" && pwd)
TAG=12.5.3.0
URL=https://codeload.github.com/respec/FORTRAN/tar.gz/refs/tags/$TAG
SHA256=6963b1004576b39859a3dfcaf803302fd023cced10b00b3e15732c13309931c0
FC=${FC:-gfortran}
PY=${HSPFBMI_PYTHON:-$(command -v python3 || command -v python)}
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) EXE=.exe ;; *) EXE= ;; esac
# -fno-automatic: HSPF is Fortran 77 written for compilers that keep local variables between calls.
# No -std=legacy for the main program: under it gfortran's runtime ends an A-edit read into an INTEGER at a
# comma, and HSPF reads format text from its message file that way (DISPLY tables). The one file that needs
# legacy argument checking has no formatted I/O, and the runtime's I/O options come from the main program.
FFLAGS=${FFLAGS:--O2 -fno-automatic -fallow-argument-mismatch -w}
read -r -a FF <<< "$FFLAGS"   # the flags as words; every path below is quoted, so the build folder may have spaces
DSS=${HSPFBMI_DSS:-auto}
case "$DSS" in 0|1|auto) ;; *) echo "HSPFBMI_DSS is 0, 1 or unset; got $DSS" >&2; exit 1 ;; esac
DSS_NOTE=""

mkdir -p "$B/download"
TGZ="$B/download/FORTRAN-$TAG.tar.gz"
if [ ! -f "$TGZ" ]; then
  echo "downloading $URL"
  curl -fsSL -o "$TGZ.part" "$URL"
  mv "$TGZ.part" "$TGZ"
fi
if command -v sha256sum >/dev/null; then GOT=$(sha256sum "$TGZ" | cut -d' ' -f1)
else GOT=$(shasum -a 256 "$TGZ" | cut -d' ' -f1); fi
if [ "$GOT" != "$SHA256" ]; then
  echo "checksum mismatch for $TGZ: $GOT (expected $SHA256)" >&2
  exit 1
fi

rm -rf "$B/src" "$B/obj" "$B/stock" "$B/step"
mkdir -p "$B/src" "$B/obj" "$B/stock" "$B/step"
tar -xzf "$TGZ" -C "$B/src"
SRC="$B/src/FORTRAN-$TAG"
S="$SRC/lib3.0/SRC"
D="$SRC/f90apps/Hspf12.5Intel/src"
# RESPEC's source includes files by names that differ in case from the files (Windows ignores case; Linux doesn't)
"$PY" -I "$ROOT/tools/include_case.py" "$S/HSPF125" "$S/HSPNODSS" "$S/HSPDSS" "$S/hec" "$S/WDM" "$S/ADWDM" "$S/UTIL" \
  "$S/AIDE" "$D"

# HEC-DSS's library (lib3.0/SRC/hec) is HEC's 1988 DSS version 6 Fortran library as RESPEC ships it, with variants of
# its system-dependent files for several machines. The build takes the Unix variant (..DG.FOR) of each in place of
# the PC and Intel ones RESPEC's Windows build uses: 32-bit words, '/' in paths and file names kept as given. It
# leaves out four files gfortran rejects and nothing in HSPF or the library calls.
HEC_FILES=$(ls "$S/hec" | tr 'A-Z' 'a-z')
hec_skip() {
  case "$1" in
    bkdatwdg.for) return 0 ;;  # PUTHOLDG.FOR holds BKDATW too
    chrio1dg.for|pufbfw.for|subdat.for|zfver_dg.for) return 0 ;;
    *dg.for) return 1 ;;
  esac
  local base
  base=$(echo "$1" | sed -E 's/(in90|pc|90)\.for$//')
  # a here-string, not a pipe: under pipefail, grep -q leaving early can fail the echo writing to it (SIGPIPE)
  [ "$base" != "$1" ] && grep -qx "${base}dg.for" <<< "$HEC_FILES"
}

shopt -s nullglob
# compile_lib <library>: each of its files into $B/obj/<library>, then lib<library>.a; returns 1 (with the compiler's
# message on stderr) if a file doesn't compile
compile_lib() {
  local d=$1
  mkdir -p "$B/obj/$d"
  ex=""
  [ -f "$S/$d/exclude.lis" ] && ex=$(tr 'A-Z' 'a-z' < "$S/$d/exclude.lis" | tr -d '\r')
  for f in "$S/$d"/*.FOR "$S/$d"/*.for; do
    b=$(basename "$f"); lb=$(echo "$b" | tr 'A-Z' 'a-z')
    case "$d/$lb" in
      # gfortran and Unix variants, and the no-screen routines RESPEC's DLL builds use
      ADWDM/wdopgf95.for|ADWDM/usysux.for|UTIL/utscindl.for|UTIL/utscxxdl.for|HSPF125/hbinux.for) ;;
      # the Lahey and console variants they replace; HBINLH writes compiler-specific record markers,
      # HBINUX writes the .hbn layout HSPF writes on Windows
      ADWDM/wdoplf90.for|ADWDM/usyslf90.for|UTIL/utsclf90.for|UTIL/utscxx.for|HSPF125/hbinlh.for) continue ;;
      hec/*) if hec_skip "$lb"; then continue; fi ;;
      *) if grep -qx "$lb" <<< "$ex"; then continue; fi ;;
    esac
    o="$B/obj/$d/${b%.*}.o"
    inc=(-I"$S/$d" -I"$S/HSPF125" -I"$S/ADWDM" -I"$S/UTIL" -I"$S/AIDE" -J "$B/obj/$d")
    # these call the library's CTIME, which gfortran's own CTIME (a GNU extension) would stand in for
    case "$d/$lb" in hec/when.for|hec/namlst.for) inc+=(-std=f95) ;; esac
    if ! "$FC" "${FF[@]}" "${inc[@]}" -c "$f" -o "$o" 2> "$o.err"; then
      # argument-shape mismatches gfortran accepts only under -std=legacy
      if ! "$FC" "${FF[@]}" -std=legacy "${inc[@]}" -c "$f" -o "$o" 2> "$o.err"; then
        echo "failed to compile $d/$b:" >&2
        cat "$o.err" >&2
        return 1
      fi
      echo "  -std=legacy: $d/$b"
    fi
  done
  ar rcs "$B/obj/lib$d.a" "$B/obj/$d"/*.o
}

# without_dss <why>: under the default, carry on without HEC-DSS; under HSPFBMI_DSS=1, fail
without_dss() {
  if [ "$DSS" = 1 ]; then
    echo "HEC-DSS: $1 (HSPFBMI_DSS=1 requires it; unset HSPFBMI_DSS to build without it)" >&2
    exit 1
  fi
  DSS=0
  DSS_NOTE=" ($1)"
  echo "HEC-DSS left out: $1; the build carries on without it, and models that read or write DSS files won't run" >&2
}

if [ "$DSS" != 0 ]; then   # HEC-DSS first, so the rest is built once either way
  if compile_lib hec && compile_lib HSPDSS; then DSS=1; else without_dss "its library didn't compile"; fi
fi
if [ "$DSS" = 0 ]; then compile_lib HSPNODSS || exit 1; fi
for d in HSPF125 WDM ADWDM UTIL AIDE; do compile_lib "$d" || exit 1; done

DRV="$B/obj/drv"
mkdir -p "$DRV"
"$FC" "${FF[@]}" -I"$D" -c "$D/HSPFBAT.FOR" -o "$DRV/HSPFBAT.o"
"$FC" "${FF[@]}" -I"$D" -c "$D/Hspsta.for" -o "$DRV/Hspsta.o"
"$FC" "${FF[@]}" -c "$ROOT/fortran/changedirqq.f90" -o "$DRV/changedirqq.o"
# COMMON /CRINTP/ defined at its largest size: Apple's linker would otherwise size it from one of RESPEC's smaller
# declarations, and HSPF's time series linkage interpreter would write past its end (fortran/crintp.f)
"$FC" "${FF[@]}" -I"$S/HSPF125" -c "$ROOT/fortran/crintp.f" -o "$DRV/crintp.o"
"$PY" -I "$ROOT/tools/strip_hooks.py" "$D/Hspsta.for" "$DRV/Hspsta_nohooks.for"
"$FC" "${FF[@]}" -I"$D" -c "$DRV/Hspsta_nohooks.for" -o "$DRV/Hspsta_nohooks.o"
# where each operation type keeps its date, for the hooks; the OSV map from the same include files
"$PY" -I "$ROOT/tools/osvmap.py" "$S/HSPF125" "$B/osvmap.json" "$DRV/hspf_bmi_dates.inc"
"$FC" "${FF[@]}" -I"$DRV" -J "$DRV" -c "$ROOT/fortran/hspf_bmi_hooks.f90" -o "$DRV/hspf_bmi_hooks.o"
"$FC" "${FF[@]}" -I"$DRV" -c "$ROOT/fortran/hspf_bmi_main.f90" -o "$DRV/hspf_bmi_main.o"

rm -f "$B/dssdump$EXE"
if [ "$DSS" = 1 ]; then
  # Lahey's TIME and DATE, which the HEC-DSS library calls to stamp its writes
  "$FC" "${FF[@]}" -c "$ROOT/fortran/lahey_time.f90" -o "$DRV/lahey_time.o"
  ar rcs "$B/obj/liblahey.a" "$DRV/lahey_time.o"
  "$FC" "${FF[@]}" -c "$ROOT/fortran/dssdump.f90" -o "$DRV/dssdump.o"
  "$FC" -o "$B/dssdump$EXE" "$DRV/dssdump.o" "$B/obj/libhec.a" "$B/obj/liblahey.a" 2>&1 | grep -v 'ld: warning' || true
  if [ ! -x "$B/dssdump$EXE" ]; then   # the library compiled but doesn't link: the stubs in its place
    without_dss "its library didn't link"
    compile_lib HSPNODSS || exit 1
  fi
fi
if [ "$DSS" = 1 ]; then LIBS="HSPF125 HSPDSS WDM ADWDM UTIL AIDE hec"; else LIBS="HSPF125 HSPNODSS WDM ADWDM UTIL AIDE"; fi
A=()
for d in $LIBS; do A+=("$B/obj/lib$d.a"); done
[ "$DSS" = 1 ] && A+=("$B/obj/liblahey.a")
# the WDM writer (hspf_bmi.wdm): a small program on RESPEC's WDM library, linked as HSPF is
rm -f "$B/hspf-bmi-wdm$EXE"
"$FC" "${FF[@]}" -c "$ROOT/fortran/hspf_bmi_wdm.f90" -o "$DRV/hspf_bmi_wdm.o"
"$FC" -o "$B/hspf-bmi-wdm$EXE" "$DRV/hspf_bmi_wdm.o" "${A[@]}" "${A[@]}" 2>&1 | grep -v 'ld: warning' || true
test -x "$B/hspf-bmi-wdm$EXE"
# the libraries call each other in both directions: list them twice
"$FC" -o "$B/stock/hspf$EXE" "$DRV/HSPFBAT.o" "$DRV/Hspsta.o" "$DRV/changedirqq.o" "$DRV/crintp.o" "${A[@]}" "${A[@]}" \
  2>&1 | grep -v 'ld: warning' || true
"$FC" -o "$B/step/hspf$EXE" "$DRV/hspf_bmi_main.o" "$DRV/Hspsta_nohooks.o" "$DRV/hspf_bmi_hooks.o" "$DRV/crintp.o" \
  "${A[@]}" "${A[@]}" 2>&1 | grep -v 'ld: warning' || true
test -x "$B/stock/hspf$EXE" && test -x "$B/step/hspf$EXE"
# HSPF declares some COMMON blocks at several lengths, and the linker must give each its largest (on macOS, Apple's
# newer linker doesn't); a block left short is overrun without any error, so check
if [ "$(uname -s)" = Darwin ]; then
  for p in stock/hspf step/hspf hspf-bmi-wdm; do
    "$PY" -I "$ROOT/tools/check_commons.py" "$B/$p" "$B/obj" || {
      echo "the linker gave a COMMON block less room than HSPF declares (tools/check_commons.py)" >&2
      exit 1
    }
  done
fi

cp "$SRC/lib3.0/hspfmsg.wdm" "$B/hspfmsg.wdm"

{
  echo "source: $URL"
  echo "sha256: $SHA256"
  echo "hspf: $(grep -h 'Version' "$D/versn.inc" | sed "s/.*-- //;s/'//")"
  echo "compiler: $("$FC" --version | head -1)"
  echo "fflags: $FFLAGS"
  if [ "$DSS" = 1 ]; then echo "hec-dss: yes (HSPDSS and lib3.0/SRC/hec)"; else echo "hec-dss: no (HSPNODSS)$DSS_NOTE"; fi
  echo "platform: $(uname -sm)"
} > "$B/BUILD.txt"
cat "$B/BUILD.txt"
echo "built $B/stock/hspf$EXE, $B/step/hspf$EXE and $B/hspf-bmi-wdm$EXE"
