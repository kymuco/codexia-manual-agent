# Native Cognitive Delegation v1

## Evidence and decision

On 2026-12-13 the real one-message HSP trial produced draft PR #23,
head 1a25a9cd2b275233ca79bb7494e50905064cc9ca, from base
b9d9b6120483c2462fadbf008b87de5e34e4b065. The user log records 223.453
seconds and one outer chat request. Native connector activity is not a
count of model internal calls. Independent GitHub inspection confirmed five
changed files, open draft, unchanged main, and 508 tests passing on Python
3.11 and 3.13 in run 49074187740; checked-out merge tree equals head tree.
PR #22 (managed) had 505 tests and two changed files. Native adds targeted
regressions, early stop, API/UI explanation and documentation. This is one
paired warm task, not a general performance or cost benchmark.

## Product entrypoint

```
codexia runtime delegate --registry REG --repository owner/repo --auth-file AUTH --native-chat --github-login LOGIN "Improve the project..."
```

The opt-in sends one natural request using CWA. It does not use the managed
workspace or interpret the report as tool commands. The existing project
cognition claim, local ownership, sealed plan, durable canonical turn and
CI observation adapters are reused. It does not register/complete a Gen2
Work yet. Legacy and managed routes stay available. One new chat per
native activity; no automatic follow-up or fallback. Re-enter the same
command to recover known receipts or observe a pending/unknown effect.
After an ambiguous send, no automatic retry. A missing draft or unresolved
scope retains project ownership and needs reconciliation. A completed
draft/CI receipt settles the project cognition activity, not the goal.
Saved settled results are historical observations.

The local GitHub observer is GET-only. Native connector actual permissions
are independent of local gh identity and of the prompt. The host can
verify the observed branch/tree/PR/CI, not enforce provider-side scope or
prove no other effects took place. Native mode is explicitly opt-in for
a suitably restricted connection; never auto-approve provider actions.
Source/test/documentation categories are broad, not an editable file list.
The observer conservatively flags other paths and nonregular leaf changes;
it only checks the final tree, not every historical intermediate effect.
Existing CI can execute candidate code; owner must authorize that effect.
CI metadata does not prove checked-out bytes or behavior. No automatic
merge or authority widening, Android test, generalized native connector
sandbox, continuous activity, or automatic semantic repair is claimed.

Next: independent behavior witness on all three HSP revisions, feedback
on observed results, and canonical Gen2 Work integration before promotion
to a safe default.
