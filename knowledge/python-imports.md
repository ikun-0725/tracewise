# Python imports, missing modules, and frames

A Python import name and an installable distribution name are not guaranteed to match. For example, the distribution `Pillow` provides the import package `PIL`. Use distribution metadata and the failing import statement as separate evidence; do not assume that installing the similarly named package fixes the problem.

`ModuleNotFoundError` means resolution could not find a requested module. Check the selected interpreter, active virtual environment, import path, package layout, and spelling before recommending an install. An import can also be shadowed by a local file such as `json.py` or `typing.py`.

`ImportError: cannot import name X` means Python found a module but did not provide the requested name. Read the exact import line and inspect the installed distribution version and package's declared requirements. A circular import and an API change can look similar; require evidence before ranking either cause.

When running a package module, `python -m package.module` selects the interpreter explicitly and puts the current execution context on the module search path. Compare `sys.executable`, `python -m pip --version`, and the interpreter used by the editor or service. A globally installed package does not prove it is installed in the project's virtual environment.

Sources: [Python import system](https://docs.python.org/3/reference/import.html), [Python `-m`](https://docs.python.org/3/using/cmdline.html#cmdoption-m), [importlib.metadata](https://docs.python.org/3/library/importlib.metadata.html).
