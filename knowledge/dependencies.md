# Declared and installed dependencies

`pip check` checks dependency compatibility among packages installed in the selected environment. It does not install packages and does not prove that the project's declared requirements can be resolved from an index.

`pip inspect` is a machine-readable view of an environment's installed distributions. It is useful evidence, not a lockfile and not a record of the full resolver decision that created the environment. Tracewise collects installed distribution metadata with `importlib.metadata` and filters it to package names relevant to the traceback.

PEP 440 specifiers express allowed versions. PEP 508 requirements add distribution names, extras, direct URLs, and optional environment markers. Evaluate a marker in the target interpreter's environment before treating it as active. Direct and transitive constraints are different: a direct pin can conflict with the range required by another installed distribution.

Do not resolve an incident by automatically upgrading everything. First identify the interpreter, package names, declared ranges, installed versions, and reverse requirements. A candidate-version check against installed metadata is only a compatibility check; it does not download, install, or execute that version.

Sources: [pip check](https://pip.pypa.io/en/stable/cli/pip_check/), [pip inspect](https://pip.pypa.io/en/stable/cli/pip_inspect/), [PEP 440](https://peps.python.org/pep-0440/), [PEP 508](https://peps.python.org/pep-0508/).
