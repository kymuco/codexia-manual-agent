# Product runtime installation closure

Operator acceptance for the installed Gen2 delegated Work route. Build a wheel
from a pinned Git archive, install it into a new virtual environment, remove
source path overrides, and run the verifier copied outside the checkout.

The verifier is not shipped in the product wheel. Historical fixtures remain
for full regression. The three fixture sessions are intentionally ungranted;
no genuine credentials or external Work effects are required.

Base: install only the wheel and run `python -I -B verify.py --wheel <wheel>
--mode base --evidence <new-base.json>`. The verifier checks distribution and
import origins, exact installed package bytes, prompt assets, all three
session types, registry/CLI, declined START, and the actual installed child
process rejecting an ungranted request.

Web: install the same wheel with its existing pinned web extra and repeat
with `--mode web --evidence <new-web.json>`. CWA distribution version, commit,
origin, and callable contracts must match. Dependency installation may need
network access; the acceptance checks themselves do not require live remote
effects. Parent socket audit hooks are defense in depth, not a sandbox.

Keep the wheel, source commit, SHA-256 and both exclusive reports. Both reports
must say INSTALLATION_CHECK_PASS and have matching wheel hashes. These checks
do not prove real remote completion, live crash recovery, or scientific
validity. Full regression and separately authorized live acceptance follow.
