# Remote Verification: first empirical witness

The live remote HSP run on Codexia 7165bb3 produced draft PR #22 at
a5f33ecc0a81908040f0b50e49968d083e833729, from base
b9d9b6120483c2462fadbf008b87de5e34e4b065. Its ordinary CI passed
(run 49009522676). The candidate changes preselection to six items then
slices ranked output, but only changes the existing quote-count test.
That is not sufficient proof of the intended behavior.

This experiment uses a separately authored witness, identical on the two
immutable HSP source trees, with real recipe assessment, inventory and
ranking, and deterministic offline market outcomes. A later feasible
recipe must outrank an earlier unavailable/infeasible recipe at limit 1.
The baseline must exhibit the precise old behavior, not merely crash;
candidate must return the known affordable recipe and at most six quotes.
Also check repeatability under reversed input and unchanged household
history. The workflow executes remotely in a network-disabled container
with read-only source and witness mounts, no project checkout credentials
or live market access. The user device does not run target code.

This is a controlled experiment, not a product execution backend.
No HSP writes, merges, workflow changes or automatic remote authority.
It does not establish comprehensive correctness, real market cost,
performance, or independent security review. A later reusable capability
must admit a pinned execution policy and exact snapshots, preserve
observation provenance and recovery, and return evidence to the
existing project cognition/Gen2 lifecycle. No new agent runtime.
