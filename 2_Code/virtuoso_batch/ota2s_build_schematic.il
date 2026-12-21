;; ============================================================================
;; Batch schematic builder (Virtuoso SKILL) for the two-stage Miller OTA (OTA2S).
;; It draws two testbench cells with the same amplifier core (procedure buildCore):
;;   OTA2S_TB     DC operating point, AC open-loop gain, noise (DC-only feedback)
;;   OTA2S_SR_TB  slew rate: unity-gain buffer (M1 gate on vout), pulse on vinp
;; Topology follows the 2-stage OTA schematic in the GitHub repo
;; 91varunsharma/2-Stage-OTA-Design (Schematics/2-stage OTA circuit.png):
;;   M1/M2   NMOS input pair (VCM on M1, IN on M2; IN drives the non-inverting
;;           side, so vout/vinp has 0 deg phase at DC, as in the course sample)
;;   M3/M4   PMOS load mirror (M3 diode-connected, node n1)
;;   M5      NMOS tail, mirrored from M6 (M6 is diode-connected at nbias)
;;   M7      NMOS second-stage current source, gate on nbias
;;   M8      PMOS second-stage common-source amplifier, gate on vo1
;;   CC      Miller compensation from vo1 to vout
;;   CL      load capacitor
;;   IB      bias current from vdd into nbias
;;   LDC     1 GH inductor vout -> vinn: DC unity feedback, so the DC point is the
;;           follower point (Vout ~ VCM) and systematic offset cannot rail the output
;;   CDC     1 F capacitor vinn -> vcmref: AC ground on vinn, so AC vout/vinp is the
;;           open-loop gain
;;   (SR_TB) VINP is a pulse VSLO_1 -> VSHI_1 -> VSLO_1 and vout drives M1 directly
;; Devices are nch_lvt / pch_lvt from tsmcN65 (the reference used VTL devices).
;; Run with: run_batch.sh virtuoso ota2s_build_schematic.il
;; Pins are found by terminal name, and pin positions are read from each
;; master symbol when the script runs, so no symbol geometry is stored here.
;; Parameters are set through the CDF, with each parameter's callback run as
;; the form would run it.
;; ============================================================================
libName = "HK261_04"

;; centre of a terminal's pin figure, relative to the master origin
procedure(pinCentre(master termName)
  let((tm fig bb)
    tm = car(setof(x master~>terminals x~>name == termName))
    fig = car(car(tm~>pins)~>figs)
    bb = fig~>bBox
    list((car(car(bb)) + car(cadr(bb)))/2.0 (cadr(car(bb)) + cadr(cadr(bb)))/2.0)
  ))

;; +1.0 or -1.0
procedure(signOf(x)
  if(x < 0 then -1.0 else 1.0))

;; a stub leaves the pin along the axis on which the pin is farther from the device centre
procedure(stubVector(dx dy)
  if(abs(dx) > abs(dy)
    then list(signOf(dx)*0.25 0.0)
    else list(0.0 signOf(dy)*0.25)))

;; stub wire from pin p to p+(dx,dy), with a net label named netName at its end
procedure(addStub(cv p dx dy netName)
  let((p2 wires)
    p2 = list(car(p)+dx cadr(p)+dy)
    wires = schCreateWire(cv "draw" "full" list(p p2) 0.0625 0.0625 0.0)
    schCreateWireLabel(cv car(wires) p2 netName "lowerLeft" "R0" "fixed" 0.1 nil)
  ))

;; set each CDF parameter, then run that parameter's callback (if it has one),
;; so values derived from it follow the new setting, as they do in the form.
;; A plain dbCreateProp skips the callback.
procedure(setDeviceParams(inst params)
  let((cbText)
    cdfgData = cdfGetInstCDF(inst)
    foreach(pv params
      evalstring(strcat("cdfgData->" car(pv) "->value = \"" cadr(pv) "\""))
      cbText = evalstring(strcat("cdfgData->" car(pv) "->callback"))
      when(stringp(cbText) && cbText != ""
        evalstring(cbText)))
    cdfSaveCDF(cdfgData)
  ))

;; place a device, set its parameters, and tie each named terminal to a net
;; params: list of (parameterName value); pinNets: list of (terminalName netName)
procedure(addDevice(cv master name ox oy params pinNets)
  let((inst centres sx sy ax ay n pc dx dy d)
    inst = schCreateInst(cv master name list(ox oy) "R0")
    setDeviceParams(inst params)
    centres = nil
    foreach(pn pinNets
      centres = cons(list(cadr(pn) pinCentre(master car(pn))) centres))
    ax = 0.0
    ay = 0.0
    n = length(centres)
    foreach(pc centres
      ax = ax + car(cadr(pc))
      ay = ay + cadr(cadr(pc)))
    ax = ax / n
    ay = ay / n
    foreach(pc centres
      dx = car(cadr(pc)) - ax
      dy = cadr(cadr(pc)) - ay
      d = stubVector(dx dy)
      addStub(cv list(ox+car(cadr(pc)) oy+cadr(cadr(pc))) car(d) cadr(d) car(pc)))
    inst
  ))

;; ---- library and masters ----
lib = ddCreateLib(libName)
printf("TECH_BIND %L\n" techBindTechFile(lib "tsmcN65"))
mNch = dbOpenCellViewByType("tsmcN65" "nch_lvt" "symbol")
mPch = dbOpenCellViewByType("tsmcN65" "pch_lvt" "symbol")
mVdc = dbOpenCellViewByType("analogLib" "vdc" "symbol")
mIdc = dbOpenCellViewByType("analogLib" "idc" "symbol")
mCap = dbOpenCellViewByType("analogLib" "cap" "symbol")
mInd = dbOpenCellViewByType("analogLib" "ind" "symbol")
mPulse = dbOpenCellViewByType("analogLib" "vpulse" "symbol")

;; open a schematic cell for writing and clear it, so a rebuild starts clean
procedure(openClean(cellName)
  let((cv)
    cv = dbOpenCellViewByType(libName cellName "schematic" "schematic" "w")
    foreach(o cv~>instances dbDeleteObject(o))
    foreach(o cv~>shapes dbDeleteObject(o))
    cv
  ))

;; check, save and close a cell (the same as Check and Save in the GUI)
procedure(finishCell(cv cellName)
  printf("CHECK %s %L\n" cellName schCheck(cv))
  printf("SAVE %s %L\n" cellName dbSave(cv))
  dbClose(cv))

;; amplifier core, supply and bias, shared by both testbenches.
;; m1Gate: net on the M1 gate ("vinn" for OTA2S_TB, "vout" for the buffer)
procedure(buildCore(cv m1Gate)
addDevice(cv mNch "M1" 0 0
  list(list("l" "L12_1") list("w" "W12_1"))
  list(list("D" "n1") list("G" m1Gate) list("S" "ntail") list("B" "gnd!")))
addDevice(cv mNch "M2" 8 0
  list(list("l" "L12_1") list("w" "W12_1"))
  list(list("D" "vo1") list("G" "vinp") list("S" "ntail") list("B" "gnd!")))
addDevice(cv mPch "M3" 0 8
  list(list("l" "L34_1") list("w" "W34_1"))
  list(list("D" "n1") list("G" "n1") list("S" "vdd") list("B" "vdd")))
addDevice(cv mPch "M4" 8 8
  list(list("l" "L34_1") list("w" "W34_1"))
  list(list("D" "vo1") list("G" "n1") list("S" "vdd") list("B" "vdd")))
addDevice(cv mNch "M5" 4 (-8)
  list(list("l" "L56_1") list("w" "W56_1"))
  list(list("D" "ntail") list("G" "nbias") list("S" "gnd!") list("B" "gnd!")))
addDevice(cv mNch "M6" (-4) (-8)
  list(list("l" "L56_1") list("w" "W56_1"))
  list(list("D" "nbias") list("G" "nbias") list("S" "gnd!") list("B" "gnd!")))

;; ---- devices: second stage ----
addDevice(cv mNch "M7" 16 (-8)
  list(list("l" "L7_1") list("w" "W7_1"))
  list(list("D" "vout") list("G" "nbias") list("S" "gnd!") list("B" "gnd!")))
addDevice(cv mPch "M8" 16 8
  list(list("l" "L8_1") list("w" "W8_1"))
  list(list("D" "vout") list("G" "vo1") list("S" "vdd") list("B" "vdd")))
addDevice(cv mCap "CC" 12 0
  list(list("c" "CC_1"))
  list(list("PLUS" "vo1") list("MINUS" "vout")))
addDevice(cv mCap "CL" 20 0
  list(list("c" "CL_1"))
  list(list("PLUS" "vout") list("MINUS" "gnd!")))

;; supply and bias (ground pins use the global gnd! net);
;; acm "" on every source without an AC input, so no value carries over from the previous source
addDevice(cv mVdc "VDD" (-12) 12
  list(list("vdc" "VDD_1") list("acm" ""))
  list(list("PLUS" "vdd") list("MINUS" "gnd!")))
addDevice(cv mIdc "IB" (-12) 4
  list(list("idc" "IB_1"))
  list(list("PLUS" "vdd") list("MINUS" "nbias")))
t)

;; ---- cell 1: OTA2S_TB (DC operating point, AC open-loop gain, noise) ----
cv = openClean("OTA2S_TB")
buildCore(cv "vinn")
addDevice(cv mVdc "VINP" (-12) 0
  list(list("vdc" "VCM_1") list("acm" "1"))
  list(list("PLUS" "vinp") list("MINUS" "gnd!")))
addDevice(cv mVdc "VINN" (-12) (-8)
  list(list("vdc" "VCM_1") list("acm" ""))
  list(list("PLUS" "vcmref") list("MINUS" "gnd!")))
;; DC feedback: inductor vout -> vinn (DC short), capacitor vinn -> vcmref (AC short)
addDevice(cv mInd "LDC" 24 (-4)
  list(list("l" "1G"))
  list(list("PLUS" "vout") list("MINUS" "vinn")))
addDevice(cv mCap "CDC" 24 (-10)
  list(list("c" "1"))
  list(list("PLUS" "vinn") list("MINUS" "vcmref")))
finishCell(cv "OTA2S_TB")

;; ---- cell 2: OTA2S_SR_TB (slew rate, unity-gain buffer) ----
;; pulse: VSLO_1 -> VSHI_1 at 10 ns, back at 60.1 ns, edges 100 ps, period 100 ns
cv = openClean("OTA2S_SR_TB")
buildCore(cv "vout")
addDevice(cv mPulse "VINP" (-12) 0
  list(list("v1" "VSLO_1") list("v2" "VSHI_1") list("td" "10n") list("tr" "100p")
       list("tf" "100p") list("pw" "50n") list("per" "100n"))
  list(list("PLUS" "vinp") list("MINUS" "gnd!")))
finishCell(cv "OTA2S_SR_TB")

printf("BUILD_DONE\n")
exit()
