#!/usr/bin/env bash
#
# prep-raspberrypi-os.test.sh: runs prep-raspberrypi-os.sh against fixture
# config.txt files in a temp directory. Every host path the script touches is
# overridden into that directory, and modprobe, useradd, usermod, id and getent
# are stubs that keep their state there, so nothing on the machine running the
# test is read for its answer or changed.
#
#   bash projects/bioreactor-twin-vessel/host/prep-raspberrypi-os.test.sh
#
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="${HERE}/prep-raspberrypi-os.sh"
FAILED=0
PI4="Raspberry Pi 4 Model B Rev 1.5"
OVERLAY="dtoverlay=i2c-gpio,bus=1,i2c_gpio_sda=2,i2c_gpio_scl=3,i2c_gpio_delay_us=10"

fail() { printf 'FAIL %s\n' "$*"; FAILED=1; }
pass() { printf 'PASS %s\n' "$*"; }

tmp="$(mktemp -d)"
trap 'rm -rf "${tmp}"' EXIT

# new_host <name> <model>: a fake host under ${tmp}/<name>, with an empty
# config.txt, the device-tree model, an I2C node and stub commands.
new_host() {
  local h="${tmp}/$1"
  mkdir -p "${h}/boot" "${h}/modules-load.d" "${h}/sys-module" "${h}/stub" "${h}/state"
  : >"${h}/boot/config.txt"
  : >"${h}/etc-modules"
  : >"${h}/dev-i2c-1"
  : >"${h}/state/calls"
  printf '%s\0' "$2" >"${h}/model"
  # useradd and usermod record the user and its groups; id and getent answer
  # from that record; modprobe loads i2c_dev into the fake /sys/module.
  cat >"${h}/stub/useradd" <<'STUB'
#!/usr/bin/env bash
echo "useradd $*" >>"${STATE}/calls"; touch "${STATE}/user"
STUB
  cat >"${h}/stub/usermod" <<'STUB'
#!/usr/bin/env bash
echo "usermod $*" >>"${STATE}/calls"; echo "$2" >>"${STATE}/groups"
STUB
  cat >"${h}/stub/id" <<'STUB'
#!/usr/bin/env bash
[[ -e "${STATE}/user" ]] || exit 1
if [[ "${1:-}" == "-nG" ]]; then echo "anolis $(tr '\n' ' ' <"${STATE}/groups" 2>/dev/null)"; fi
exit 0
STUB
  cat >"${h}/stub/getent" <<'STUB'
#!/usr/bin/env bash
exit 0
STUB
  cat >"${h}/stub/modprobe" <<'STUB'
#!/usr/bin/env bash
echo "modprobe $*" >>"${STATE}/calls"; mkdir -p "${SYS_MODULE_DIR}/i2c_dev"
STUB
  chmod +x "${h}/stub/"*
}

# prep <name> [args...]: run the script against host <name>; output goes to
# ${tmp}/<name>/out.log and the exit status to ${tmp}/<name>/rc.
prep() {
  local h="${tmp}/$1"
  shift
  local rc=0
  env -i PATH="${h}/stub:/usr/bin:/bin" STATE="${h}/state" ALLOW_NON_ROOT=1 \
    CONFIG_TXT="${h}/boot/config.txt" MODEL_FILE="${h}/model" \
    MODULES_LOAD_DIR="${h}/modules-load.d" ETC_MODULES="${h}/etc-modules" \
    SYS_MODULE_DIR="${h}/sys-module" I2C_NODE="${h}/dev-i2c-1" \
    REBOOT_FLAG="${h}/reboot-required" ANOLIS_PREFIX="${h}/opt-anolis" \
    bash "${SCRIPT}" "$@" >"${h}/out.log" 2>&1 || rc=$?
  echo "${rc}" >"${h}/rc"
}

rc() { cat "${tmp}/$1/rc"; }
cfg() { echo "${tmp}/$1/boot/config.txt"; }
sum() { sha256sum "$1" | awk '{print $1}'; }
# count <file> <exact line>: how many lines of <file> are exactly <line>.
count() { grep -cxF -- "$2" "$1" || true; }

# 1. A fresh host: apply sets everything, backs up config.txt, asks for a
#    reboot; a second run changes nothing.
new_host fresh "${PI4}"
printf '%s\n' '# stock' 'dtparam=audio=on' '[cm4]' 'otg_mode=1' '[all]' >"$(cfg fresh)"
chmod 644 "$(cfg fresh)"
before="$(sum "$(cfg fresh)")"
prep fresh
if [[ "$(rc fresh)" == 0 ]]; then pass "apply on a fresh Pi 4 exits 0"; else fail "apply exited $(rc fresh): $(tail -5 "${tmp}/fresh/out.log")"; fi
for line in dtparam=i2c_arm=off "${OVERLAY}" dtoverlay=i2c3,pins_4_5 core_freq_min=500; do
  if [[ "$(count "$(cfg fresh)" "${line}")" == 1 ]]; then pass "config.txt has ${line} once"; else fail "config.txt has ${line} $(count "$(cfg fresh)" "${line}") times"; fi
done
if [[ "$(tail -1 "$(cfg fresh)")" == core_freq_min=500 && "$(count "$(cfg fresh)" '[all]')" == 1 ]]; then
  pass "the keys go under the existing [all]"
else
  fail "the keys are not under the one [all]: $(cat "$(cfg fresh)")"
fi
if [[ -f "$(cfg fresh).host-prep.bak" && "$(sum "$(cfg fresh).host-prep.bak")" == "${before}" ]]; then
  pass "the backup is the original config.txt, byte for byte"
else
  fail "no backup, or it differs from the original"
fi
if [[ "$(stat -c %a "$(cfg fresh)")" == 644 ]]; then pass "config.txt keeps mode 644"; else fail "config.txt mode is now $(stat -c %a "$(cfg fresh)")"; fi
if [[ -f "${tmp}/fresh/reboot-required" ]]; then pass "a reboot is flagged"; else fail "no reboot flag"; fi
if [[ "$(cat "${tmp}/fresh/modules-load.d/i2c-dev.conf" 2>/dev/null)" == i2c-dev ]]; then pass "i2c-dev loads at boot"; else fail "no modules-load.d/i2c-dev.conf"; fi
if grep -q '^useradd ' "${tmp}/fresh/state/calls" 2>/dev/null && grep -q '^usermod ' "${tmp}/fresh/state/calls" 2>/dev/null; then
  pass "the anolis user is created and given the bus group"
else
  fail "useradd/usermod not called: $(cat "${tmp}/fresh/state/calls" 2>/dev/null)"
fi
after="$(sum "$(cfg fresh)")"
calls="$(wc -l <"${tmp}/fresh/state/calls")"
rm -f "${tmp}/fresh/reboot-required"
prep fresh
if [[ "$(rc fresh)" == 0 && "$(sum "$(cfg fresh)")" == "${after}" && "$(wc -l <"${tmp}/fresh/state/calls")" == "${calls}" ]] \
  && grep -q 'nothing to do' "${tmp}/fresh/out.log" && [[ ! -e "${tmp}/fresh/reboot-required" ]]; then
  pass "a second run changes nothing"
else
  fail "the second run changed something: $(cat "${tmp}/fresh/out.log")"
fi
prep fresh --check
if [[ "$(rc fresh)" == 0 ]]; then pass "--check exits 0 after apply"; else fail "--check exited $(rc fresh) after apply: $(cat "${tmp}/fresh/out.log")"; fi

# 2. --check on an unprepared host exits 1 and changes nothing.
new_host check "${PI4}"
printf '%s\n' 'dtparam=audio=on' >"$(cfg check)"
before="$(sum "$(cfg check)")"
prep check --check
if [[ "$(rc check)" == 1 && "$(sum "$(cfg check)")" == "${before}" && ! -e "$(cfg check).host-prep.bak" && ! -s "${tmp}/check/state/calls" ]]; then
  pass "--check on an unprepared host exits 1 and changes nothing"
else
  fail "--check exited $(rc check) or changed the host"
fi

# 3. A combined dtparam line keeps its other parameters (#105).
new_host combined "${PI4}"
printf '%s\n' 'dtparam=i2c_arm=on,spi=on' 'dtparam=audio=on' >"$(cfg combined)"
prep combined
if [[ "$(count "$(cfg combined)" 'dtparam=i2c_arm=off,spi=on')" == 1 ]]; then
  pass "dtparam=i2c_arm=on,spi=on becomes dtparam=i2c_arm=off,spi=on"
else
  fail "the combined line lost a parameter: $(cat "$(cfg combined)")"
fi
if grep -qE '^dtparam=i2c_arm=off$' "$(cfg combined)"; then fail "i2c_arm was also added on a line of its own"; else pass "no second i2c_arm line"; fi
new_host combined-ok "${PI4}"
printf '%s\n' 'dtparam=spi=on,i2c_arm=off' >"$(cfg combined-ok)"
prep combined-ok --check
if grep -qE '^ +ok +.*dtparam=i2c_arm=off$' "${tmp}/combined-ok/out.log"; then
  pass "--check reads i2c_arm=off from dtparam=spi=on,i2c_arm=off"
else
  fail "--check did not read i2c_arm from a combined line: $(cat "${tmp}/combined-ok/out.log")"
fi

# 4. An indented key is rewritten in place, not duplicated (#105). Whether the
#    firmware honours an indented line is undocumented, so it never reads as set.
new_host indented "${PI4}"
printf '%s\n' '  core_freq_min=500' 'dtparam=audio=on' >"$(cfg indented)"
prep indented --check
if grep -qE 'core_freq_min=500' "${tmp}/indented/out.log" && ! grep -qE '^ +ok +.*core_freq_min' "${tmp}/indented/out.log"; then
  pass "--check does not count an indented core_freq_min as set"
else
  fail "--check counted an indented key: $(cat "${tmp}/indented/out.log")"
fi
prep indented
if [[ "$(grep -c 'core_freq_min' "$(cfg indented)")" == 1 && "$(head -1 "$(cfg indented)")" == core_freq_min=500 ]]; then
  pass "the indented line is rewritten unindented, in place, once"
else
  fail "core_freq_min after apply: $(grep -n core_freq_min "$(cfg indented)")"
fi

# 5. A key under [pi4] alone does not count; apply adds it under [all] and
#    leaves the [pi4] line alone.
new_host filtered "${PI4}"
printf '%s\n' '[pi4]' 'core_freq_min=500' >"$(cfg filtered)"
prep filtered
if [[ "$(count "$(cfg filtered)" core_freq_min=500)" == 2 && "$(sed -n 2p "$(cfg filtered)")" == core_freq_min=500 ]] \
  && grep -qxF '[all]' "$(cfg filtered)"; then
  pass "a [pi4]-only key is added again under [all]; the [pi4] line stays"
else
  fail "filtered config after apply: $(cat "$(cfg filtered)")"
fi

# 6. An existing backup is never overwritten.
new_host rebackup "${PI4}"
printf '%s\n' 'dtparam=audio=on' >"$(cfg rebackup)"
echo 'older backup' >"$(cfg rebackup).host-prep.bak"
prep rebackup
if [[ "$(cat "$(cfg rebackup).host-prep.bak")" == 'older backup' ]]; then pass "an existing backup is kept"; else fail "the existing backup was overwritten"; fi

# 7. Apply refuses a board other than a Pi 4 before changing anything, unless
#    told --any-board.
new_host pi5 "Raspberry Pi 5 Model B Rev 1.0"
printf '%s\n' 'dtparam=audio=on' >"$(cfg pi5)"
before="$(sum "$(cfg pi5)")"
prep pi5
if [[ "$(rc pi5)" != 0 && "$(sum "$(cfg pi5)")" == "${before}" && ! -e "$(cfg pi5).host-prep.bak" && ! -s "${tmp}/pi5/state/calls" ]] \
  && grep -q 'Raspberry Pi 5' "${tmp}/pi5/out.log"; then
  pass "apply refuses a Pi 5, names it, and changes nothing"
else
  fail "apply on a Pi 5 exited $(rc pi5) or changed the host: $(cat "${tmp}/pi5/out.log")"
fi
prep pi5 --any-board
if [[ "$(rc pi5)" == 0 && "$(count "$(cfg pi5)" core_freq_min=500)" == 1 ]]; then
  pass "--any-board applies on a Pi 5"
else
  fail "--any-board on a Pi 5 exited $(rc pi5): $(cat "${tmp}/pi5/out.log")"
fi

# 8. With no device-tree model the board reads as unknown, without a stray
#    error from the shell.
new_host nomodel "${PI4}"
rm -f "${tmp}/nomodel/model"
prep nomodel --check
if grep -q 'board: unknown' "${tmp}/nomodel/out.log" && ! grep -q 'No such file' "${tmp}/nomodel/out.log"; then
  pass "a missing model file reads as board: unknown, with no shell error"
else
  fail "a missing model file: $(cat "${tmp}/nomodel/out.log")"
fi

# 9. An unknown argument is a usage error.
new_host usage "${PI4}"
prep usage --bogus
if [[ "$(rc usage)" == 64 ]]; then pass "an unknown argument exits 64"; else fail "an unknown argument exited $(rc usage)"; fi

# 10. Another overlay's line is left alone, and an i2c-gpio line with other
#     parameters is rewritten in place, once.
new_host overlays "${PI4}"
printf '%s\n' 'dtoverlay=vc4-kms-v3d' 'dtoverlay=i2c-gpio,bus=1,i2c_gpio_delay_us=5  # old' 'dtoverlay=some-sensor,bus=1' 'dtparam=audio=on' >"$(cfg overlays)"
prep overlays --check
if grep -qE '^ +missing +.*i2c_gpio_delay_us=10 \(was bus=1,i2c_gpio_delay_us=5\)$' "${tmp}/overlays/out.log"; then
  pass "--check reads the i2c-gpio line's parameters and reports what it was"
else
  fail "--check on an i2c-gpio line with other parameters: $(cat "${tmp}/overlays/out.log")"
fi
prep overlays
if [[ "$(sed -n 1p "$(cfg overlays)")" == dtoverlay=vc4-kms-v3d && "$(sed -n 2p "$(cfg overlays)")" == "${OVERLAY}  # old" \
  && "$(sed -n 3p "$(cfg overlays)")" == dtoverlay=some-sensor,bus=1 && "$(grep -c 'i2c-gpio' "$(cfg overlays)")" == 1 ]]; then
  pass "other overlays stay, one on bus 1 too; the i2c-gpio line is rewritten in place, keeping its comment"
else
  fail "overlays after apply: $(cat "$(cfg overlays)")"
fi
prep overlays --check
if [[ "$(rc overlays)" == 0 ]]; then pass "--check exits 0 once the overlay is set"; else fail "--check after apply: $(cat "${tmp}/overlays/out.log")"; fi
if grep -qF "ok      $(cfg overlays): ${OVERLAY}" "${tmp}/overlays/out.log"; then
  pass "the status line prints the overlay as config.txt writes it"
else
  fail "the overlay's status line: $(grep i2c-gpio "${tmp}/overlays/out.log")"
fi

# prepared <name>: a host on which apply has run, so --check passes; a test
# then adds one line to its config.txt, and --check fails only for that line.
prepared() {
  new_host "$1" "${PI4}"
  printf '%s\n' 'dtparam=audio=on' >"$(cfg "$1")"
  prep "$1"
  rm -f "${tmp}/$1/reboot-required"
}

# 11. i2c and i2c1 are aliases of i2c_arm: one set on, or named bare (a dtparam
#     with no value is true), after a line setting it off, fails --check, and
#     apply sets it off.
for line in dtparam=i2c1=on dtparam=i2c 'dtparam=spi=on,i2c1'; do
  prepared alias
  printf '%s\n' 'dtparam=i2c=off' "${line}" >>"$(cfg alias)"
  prep alias --check
  if [[ "$(rc alias)" == 1 ]] && grep -qE 'missing .*an alias of i2c_arm' "${tmp}/alias/out.log"; then
    pass "--check on a prepared host fails on ${line}"
  else
    fail "--check on a prepared host with ${line} exited $(rc alias): $(cat "${tmp}/alias/out.log")"
  fi
  prep alias
  prep alias --check
  if [[ "$(rc alias)" == 0 ]] && ! grep -qE '^dtparam=(i2c1=on|i2c|spi=on,i2c1)$' "$(cfg alias)"; then
    pass "apply sets ${line} off and --check then passes"
  else
    fail "after apply with ${line}, --check exited $(rc alias): $(cat "$(cfg alias)")"
  fi
done

# 12. An i2c-gpio instance on another bus is left alone, before or after
#     bus 1's line, and so is one with no bus= (the kernel numbers it).
for other in 'dtoverlay=i2c-gpio,bus=4,i2c_gpio_sda=23,i2c_gpio_scl=24' 'dtoverlay=i2c-gpio,i2c_gpio_sda=23,i2c_gpio_scl=24'; do
  new_host otherbus "${PI4}"
  printf '%s\n' "${other}" 'dtparam=audio=on' >"$(cfg otherbus)"
  prep otherbus
  if [[ "$(count "$(cfg otherbus)" "${other}")" == 1 && "$(count "$(cfg otherbus)" "${OVERLAY}")" == 1 ]]; then
    pass "${other} stays; the bus 1 instance is added beside it"
  else
    fail "${other} after apply: $(cat "$(cfg otherbus)")"
  fi
  prepared after
  printf '%s\n' "${other}" >>"$(cfg after)"
  before="$(sum "$(cfg after)")"
  prep after --check
  check_rc="$(rc after)"
  prep after
  if [[ "${check_rc}" == 0 && "$(sum "$(cfg after)")" == "${before}" && ! -e "${tmp}/after/reboot-required" ]]; then
    pass "${other} after bus 1's line: --check passes and apply changes nothing"
  else
    fail "${other} after bus 1's line: --check exited ${check_rc}: $(cat "${tmp}/after/out.log")"
  fi
done

# 13. The room sensor's bus: a bare dtoverlay=i2c3 already in config.txt, as its
#     first line, is rewritten there, once, to name its pins, and a second apply then
#     changes nothing; it is not treated as an i2c-gpio instance on another bus.
prepared i2c3
sed -i '/^dtoverlay=i2c3/d' "$(cfg i2c3)"
sed -i '1i dtoverlay=i2c3' "$(cfg i2c3)"
prep i2c3 --check
check_rc="$(rc i2c3)"
prep i2c3
after="$(sum "$(cfg i2c3)")"
prep i2c3
if [[ "${check_rc}" == 1 && "$(sed -n 1p "$(cfg i2c3)")" == dtoverlay=i2c3,pins_4_5 && "$(grep -c '^dtoverlay=i2c3' "$(cfg i2c3)")" == 1 \
  && "$(sum "$(cfg i2c3)")" == "${after}" ]] && grep -q 'nothing to do' "${tmp}/i2c3/out.log"; then
  pass "a bare dtoverlay=i2c3 is rewritten in place once, and a second apply changes nothing"
else
  fail "dtoverlay=i2c3: --check exited ${check_rc} (want 1); i2c lines: $(grep -n 'i2c' "$(cfg i2c3)" | tr '\n' ' ')(want dtoverlay=i2c3,pins_4_5 on line 1, once)"
fi

exit "${FAILED}"
