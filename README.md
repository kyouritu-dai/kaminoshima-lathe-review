# Kaminoshima Lathe Review

[日本語](README.ja.md)

Kaminoshima Lathe Review runs locally on Windows and compares a limited subset of two-axis turning NC with a DXF section. Findings retain the NC source block and can be reviewed alongside the trajectory. 有限会社協立鉄工所 developed the tool in Kaminoshima, Nagasaki, Japan. The desktop interface is currently in Japanese.

## Run from source

Use Windows with Python 3.14 and Tk. From PowerShell in this directory, run:

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py --sample
```

Use `app.py` without `--sample` to start with no files selected. The package installer downloads dependencies. NC and DXF inspection runs locally. Configuration on Windows is stored under `%LOCALAPPDATA%/LatheInspectorCandidate/`. The initial angle exclusion is disabled. The initial height exclusion and permitted intrusion are both 0 mm.

If Tk fails to initialize, try `python -m tkinter` with the same interpreter. When using a compatible external Tcl/Tk runtime, set `TCL_LIBRARY` and `TK_LIBRARY` to its `tcl8.6` and `tk8.6` directories.

The synthetic example uses Z horizontally and physical X radius vertically in the DXF. Select the checkbox for the origin, units, retained material and insert model, then run inspection again to review the findings at NC line 8. Exports include original source text. Use synthetic data when sharing an example.

For insert-envelope checks, supply `INSERT_R`, `INSERT_Z`, `INSERT_RADIAL` and `INSERT_WIDTH_AXIS` in a tool-call comment. The Z and radial extents are signed physical millimetres from the programmed tip reference. The width axis (`X` or `Z`) determines which two front corners are rounded. Missing or invalid insert declarations leave the tool envelope unresolved.

## Scope

The tool supports a subset of FANUC-style millimetre commands, including G00/G01/G02/G03, G18, G21, G40, X/Z/U/W, I/K or R arcs, and constant M98 P/L and M99 calls. M00/01/03/04/05/08/09 are treated as non-motion commands. M02 and M30 end execution. Exact integer-valued words such as `M3.0` are accepted. Fractional values such as `M3.9` stop interpretation with the originating source line, including any caller when the word occurs in a subprogram.

G20, turning canned cycles, variable macros, tool compensation, and machine-specific auxiliary functions are outside the supported subset. An open DXF can report possible contact. Only a confirmed closed retained region is used for overcut findings. The modeled insert does not include the holder, chuck, machine offsets, or stock-removal history.

**Inspection results do not certify machine safety or authorize machining. Keep the synthetic examples off machines.**

## License

The project's source code is licensed under the [MIT License](LICENSE). Third-party libraries retain their own license terms. [Third-party dependency notices](THIRD_PARTY_NOTICES.md)

## Regression tests

For regression tests, install `requirements-dev.txt` and run `python -m pytest -q` in the environment above. Set `LATHE_CANDIDATE_TEST_GUI=1` on a Tk display to include the GUI check.
