"""Multi-file development scope, shared by admission, session and discovery.

The model may propose a wider set of observed sources before START, never
enlarge an admitted Work. This module does not publish or execute anything.
"""
from pathlib import PurePosixPath
from codexia_manual_agent.standalone_host import git_preparation as p, program_authority as j

SCHEMA="codexia.semantic-discovery.v6"
MAX_EDIT_FILES=4
PROMOTION_INSTRUCTION=(
    "If a coherent improvement genuinely requires editing another already-read Python "
    "source file, the propose response may additionally contain additional_edits: "
    "a list of up to three objects with exactly path, excerpt, reason. "
    "Use a distinct path from additional evidence, a verbatim nonempty excerpt, "
    "and a concrete reason for editing it toward the same goal. "
    "Do not promote tests, documentation, configuration, unobserved files, "
    "or unrelated improvements. Prefer the simplest complete change. "
    "If a single file suffices omit additional_edits."
)


def source_path(path):
    try:p.repo.allowed_path(path)
    except j.Blocked:return False
    f=PurePosixPath(path)
    parts=[x.casefold() for x in f.parts]
    name=parts[-1]
    return (f.suffix==".py" and not any(x in ("test","tests") for x in parts[:-1])
            and not name.startswith("test_") and not name.endswith("_test.py")
            and name not in ("test.py","tests.py","conftest.py","setup.py","__init__.py","__main__.py"))


def validate_scope(paths,edits,*,quality_revision):
    # Preserve all old admitted single-file contracts. A widened scope is
    # available only through the existing independently reviewed adaptive route.
    j.require(type(edits) in (list,tuple) and 1<=len(edits)<=
              (MAX_EDIT_FILES if quality_revision is True else 1),
              "ADMISSION_ONE_EDIT_PATH")
    j.require(all(type(x) is str and x in paths for x in edits)
              and len({x.casefold() for x in edits})==len(edits),"ADMISSION_EDIT_SCOPE")
    j.require(all(x.endswith(".py") and not any(y.startswith(".") for y in x.split("/"))
                  for x in edits),"ADMISSION_EDIT_PYTHON_ONLY")
    if len(edits)>1:
        j.require(all(source_path(x) for x in edits),"ADMISSION_EDIT_SOURCE_ONLY")


def promoted(material,proposal):
    rows=proposal.get("additional_edits",[])
    j.require(type(rows) is list and len(rows)<MAX_EDIT_FILES,"SEMANTIC_EDIT_SCOPE")
    observed={x["path"]:x for x in material["additional"]}
    seen={material["source"]["path"].casefold()}
    paths=[]
    for row in rows:
        j.require(type(row) is dict and set(row)=={"path","excerpt","reason"}
                  and type(row["path"]) is str and row["path"] in observed
                  and row["path"].casefold() not in seen and source_path(row["path"]),
                  "SEMANTIC_EDIT_SCOPE")
        p.text(row["reason"],700);p.text(row["excerpt"],2000)
        j.require(row["reason"]==row["reason"].strip() and len(row["reason"])<=700,
                  "SEMANTIC_EDIT_SCOPE")
        j.require(row["excerpt"] in observed[row["path"]]["text"],"SEMANTIC_EDIT_EXCERPT")
        paths.append(row["path"]);seen.add(row["path"].casefold())
    validate_scope([material["source"]["path"],*observed],
                   [material["source"]["path"],*paths],quality_revision=True)
    return paths
