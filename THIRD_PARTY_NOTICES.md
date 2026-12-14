# Third-party dependency notices

This source distribution references the packages in `requirements.txt` and `requirements-dev.txt`. Install those packages from PyPI. The upstream distributions carry their own licenses and notices. This source distribution contains no bundled third-party Python packages, native libraries, or Python/Tk runtime files.

## Runtime dependencies

| Package | Tested version | Upstream terms |
|---|---:|---|
| ezdxf | 1.4.3 | MIT. [License](https://github.com/mozman/ezdxf/blob/v1.4.3/LICENSE) |
| Shapely | 2.1.2 | BSD-3-Clause. The tested Windows wheel contains GEOS 3.13.1 with LGPL 2.1 notices and a Microsoft runtime notice. [Shapely license](https://github.com/shapely/shapely/blob/2.1.2/LICENSE.txt) · [GEOS](https://libgeos.org/) |
| NumPy | 2.4.2 | BSD-3-Clause for NumPy itself. The Windows wheel has additional notices, including for OpenBLAS, LAPACK, and the GCC runtime. [NumPy license information](https://numpy.org/doc/stable/license.html) |
| pyparsing | 3.2.5 | MIT. [Upstream](https://github.com/pyparsing/pyparsing) |
| typing_extensions | 4.16.0 | PSF-2.0. [Upstream](https://github.com/python/typing_extensions) |
| fonttools | 4.69.1 | MIT, with separate notices for third-party material where applicable. [Upstream](https://github.com/fonttools/fonttools) · [External notices](https://github.com/fonttools/fonttools/blob/main/LICENSE.external) |
| CPython and tkinter / Tcl/Tk | Python 3.14.2 in validation | Supplied by the local Python and Tcl/Tk installation. [Python license](https://docs.python.org/3/license.html) · [Tcl/Tk license](https://www.tcl-lang.org/software/tcltk/license.html) |

## Development dependencies

The test suite uses pytest 9.0.2 (MIT). The validated Windows environment also resolved colorama 0.4.6 (BSD-3-Clause), iniconfig 2.3.1 (MIT), packaging 26.4 (Apache-2.0 OR BSD-2-Clause), pluggy 1.7.0 (MIT), and Pygments 2.21.0 (BSD-2-Clause). Dependency versions selected by the resolver may vary. See the installed distribution's license files for the terms of a specific build. [pytest](https://docs.pytest.org/en/stable/)
