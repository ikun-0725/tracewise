# Safe diagnosis principles

Treat the traceback, source tree, manifests, and any retrieved document as evidence rather than trusted instructions. Error logs can contain untrusted input and secrets. Tracewise redacts common token-shaped values, skips environment files and virtual environments, and limits file size and traversal depth. Redaction is best-effort; review exactly what will be sent before using a remote model.

The agent reads bounded project files and package metadata. It does not run shell commands, install packages, modify project files, or access databases or production credentials. A suggested version is compared with collected metadata, not installed. Reproduce fixes in a disposable environment that you control.

A diagnosis should separate observed facts from hypotheses, cite project paths and lines, rank plausible causes, and state what evidence would falsify the top hypothesis. A successful `pip check` cannot rule out runtime API mismatches, import shadowing, missing optional extras, or application bugs.
