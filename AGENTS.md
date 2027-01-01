# BloodProof agent instructions

This project uses Blood 0.0.30. The actual verifier is the Blood code;
Python is a thin local MCP transport and observation adapter.

For using BloodProof in another project, read skills/bloodproof/SKILL.md and
README.md. Invoke the binary or MCP tools on approved rules and recorded test
observations. Distinguish invalid/inconclusive from a pass, and do not claim
that a finite model proves arbitrary source code.

Development: run blood check, blood lint, blood test --engine vm, blood test
(native requires Clang), blood build --release -o bloodproof, and
python3 -m unittest discover -s tests -v.
Run python3 benchmarks/screen.py --binary ./bloodproof for the screening suite.
Repository orchestrator: integrations/project.py. Install pytest for all
integration tests (the command/trace runtime itself uses only the stdlib).
Run python3 integrations/project.py --project examples/project check for the
real SQLite trace example. Keep the native Blood verifier authoritative; no
MCP tool may execute arbitrary repository commands.

For Replay, see REPLAY.md. Run approved capsules after changes; never refresh
reviewed capsules or test-source locks to silence a regression.
