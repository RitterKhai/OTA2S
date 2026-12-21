# OTA2S

A two-stage Miller-compensated operational transconductance amplifier designed in TSMC CRN65LP 65 nm. The repository contains two testbenches, scripts to build the schematics and generate netlists, and Python code for manual, API-assisted, and random-search sizing.

| Testbench | Measurements |
| --- | --- |
| [OTA2S_TB](OTA2S_TB.png) | DC operating point, gain, bandwidth, phase margin, and input-referred noise |
| [OTA2S_SR_TB](OTA2S_SR_TB.png) | Slew rate with the amplifier connected in unity-gain feedback |

## Python checks

Run the unit tests and preview a random-search candidate list without starting Cadence.

```bash
cd 2_Code
python -m unittest discover -s tests
python HK261_04_De2_RS_main.py --plan --seed 11 --n-new 10
```

## Cadence simulation

The flow requires Virtuoso, OCEAN, Spectre, Python 3, and access to the TSMC process design kit (PDK). Install pandas, matplotlib, and openpyxl for the sizing workflow and spreadsheet and plot exports. Configure `cds.lib` so Virtuoso can find `tsmcN65`, and set `OTA2S_MODEL_PATH` to the PDK's Spectre model file, `toplevel.scs`.

```bash
export OTA2S_CODE="/path/to/OTA2S/2_Code"
export OTA2S_MODEL_PATH="/path/to/PDK/models/spectre/toplevel.scs"
mkdir -p "$HOME/batch_build"

# Run from the Virtuoso working directory containing cds.lib.
virtuoso -nograph -replay "$OTA2S_CODE/virtuoso_batch/ota2s_build_schematic.il" \
  -log "$HOME/batch_build/build.log" < /dev/null
ocean -nograph -restore "$OTA2S_CODE/virtuoso_batch/ota2s_netlist.ocn" \
  -log "$HOME/batch_build/netlist.log" < /dev/null

cd "$OTA2S_CODE"
python HK261_04_De2_RS_main.py --run --seed 11 --n-new 10 --corner tt
```

For interactive sizing, run `python HK261_04_De2_Claude_Sizing_main.py`. API mode takes its endpoint from `OTA2S_API_URL` and reads `LLM_API_KEY` from the environment when authentication is required.

The circuit topology follows [2-Stage OTA Design](https://github.com/91varunsharma/2-Stage-OTA-Design) and the designs described by Rashid and Nambath (*IEEE TCAS-II*, 2022, pp. 199–203) and Yang et al. (*IEEE TCAS-II*, 2024, pp. 2029–2033).
