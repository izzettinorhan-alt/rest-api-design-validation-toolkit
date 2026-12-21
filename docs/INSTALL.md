# Installation and reproducibility

Use Linux with Python 3.12 and an available OpenSSL command. Install Python's
venv package through your distribution if needed. The optional diagnostic
probes require curl with the applicable protocol support; they are not a
replacement for the full unittest suite.

1. Extract the release ZIP and enter its project directory.
2. Create an isolated virtual environment: `python3 -m venv .venv`.
3. Activate it: `source .venv/bin/activate`.
4. Install dependencies: `python -m pip install -r requirements-contract.txt`.
5. Verify: `python -m unittest discover -s tests -v`.

Run tests from the root. On Windows PowerShell, the activation script is
`.venv\Scripts\Activate.ps1`; Linux is the validated local platform. Windows
and macOS full-suite compatibility have not been demonstrated. If activation
is restricted, invoke the virtual environment's Python executable directly.
Tests use local sockets, temporary files, subprocesses and generated
certificates. Keep the project away from real credentials and live services.
