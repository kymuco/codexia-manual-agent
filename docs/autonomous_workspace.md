# Autonomous Development Workspace

The first workspace increment uses the same durable project conversation,
CWA native attachments and open action loop as autonomous research. It
adds a reversible virtual overlay, not another agent engine or a checkout
of the owner's files. A model can discover, read, edit, create a test,
inspect changes, restore, check Python syntax and finish in any order.
No preselected editable list; mutations are exact digest-bound operations
on candidate text. All base bytes are verified against Git blob IDs.

Experimental usage (same installed registry and authorized CWA file):

    codexia runtime workspace --registry REG --repository owner/repo --auth-file AUTH "goal"

It produces a sealed local candidate result.json; stdout contains the path,
candidate SHA-256, changed paths and explicit remaining verification. No
START is required because no GitHub write or local execution is authorized.
The original delegate command retains the existing verified publication path.
Repeat the exact workspace invocation to continue after a resource slice;
no new conversation or repeated model sends on saved receipts. An unresolved
send stays pending. Current main drift during a replay remains fenced.

Workspace paths are logical, not host filesystem paths. Candidate changes
are isolated in the overlay, with a 160KB serialized resource envelope.
Source, test and documentation paths are supported; hidden/config/credential
paths and casefold/file-directory collisions are rejected. This is not DLP.
Existing test sources can be edited in the candidate; future verification must
retain independent baseline tests. The syntax check parses changed Python
only, does not import or execute it. Other languages are not syntax-verified.

No tests run, no sandbox, no merge, no Work completion, no candidate publication.
Next deliver an isolated executable runner and independent verification of
the exact candidate, then integrate publication and replace the restricted
development route. Do not execute model-generated code on the user's host
merely because the checkout is in a separate directory.
