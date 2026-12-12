"""Bounded model-directed evidence exploration. No effects or Work authority."""
from codexia_manual_agent.standalone_host import git_preparation as p, program_authority as j

SCHEMA="codexia.semantic-discovery.v5"
STAGES=("select","assess","inspect-01","inspect-02","inspect-03")
EXTRA_LIMIT=3
CATALOG_LIMIT=256
STOP_CODES=("SEMANTIC_NO_SUPPORTED_TASK","SEMANTIC_RESEARCH_BUDGET","SEMANTIC_RESEARCH_CONTEXT_LIMIT")
READ_INSTRUCTION=(
    "You may instead request one additional unread file from the attached catalog. "
    "Return exactly {binding,decision:'read',path,reason} with the exact offered path "
    "and a concrete reason. Previously read files are already in the attachment. "
    "Use additional evidence to test or revise your hypothesis; do not read for its own sake. "
    "All additional files will be read-only context for the eventual implementation. "
    "The current exploration budget is in remaining_reads; if it is zero, propose a "
    "grounded improvement or stop with a reason rather than asking for another file. "
    "Catalog scope is limited; do not claim the whole repository was examined."
)


def catalog(rows,excluded):
    result=[]
    for path,row in sorted(rows.items()):
        if path in excluded or row.get("mode")!="100644" or row.get("type")!="blob":continue
        try:p.repo.allowed_path(path)
        except j.Blocked:continue
        size=row.get("size")
        if size is not None and (type(size) is not int or not 0<=size<=p.MAX_FILE):continue
        result.append(dict(path=path,blob=row["sha"],size=size))
    return result[:CATALOG_LIMIT],len(result)>CATALOG_LIMIT


def read_choice(material,response):
    j.require(set(response)=={"binding","decision","path","reason"} and response["decision"]=="read",
              "SEMANTIC_RESPONSE_FIELDS")
    p.text(response["reason"],700)
    j.require(response["reason"]==response["reason"].strip() and len(response["reason"])<=700,
              "SEMANTIC_RESPONSE_FIELDS")
    used={x["path"].casefold() for x in [material["source"],*material["tests"],*material["additional"]]}
    offered=[x for x in material["catalog"] if x["path"]==response["path"]]
    j.require(len(offered)==1 and offered[0]["path"].casefold() not in used,"SEMANTIC_READ_NOT_OFFERED")
    return offered[0]


def next_material(previous,response,record):
    selected=read_choice(previous,response)
    j.require(previous["remaining_reads"]>0,"SEMANTIC_RESEARCH_BUDGET")
    j.require(record==p.file_record(selected["path"],record["text"].encode("utf-8"),selected["blob"]),
              "SEMANTIC_READ_RECORD_CHANGED")
    if selected["size"] is not None:
        j.require(len(record["text"].encode("utf-8"))==selected["size"],"SEMANTIC_READ_RECORD_CHANGED")
    idx=STAGES.index(previous["stage"])+1
    j.require(idx<len(STAGES),"SEMANTIC_RESEARCH_BUDGET")
    return dict(previous,stage=STAGES[idx],additional=[*previous["additional"],record],
                remaining_reads=previous["remaining_reads"]-1,previous_request=response)


def fits_context(material):
    records=[material["source"],*material["tests"],*material["additional"]]
    # Conservative preflight; the authoritative existing Admission independently
    # reconstructs the exact snapshot and enforces its canonical size bound.
    return len(records)<=12 and len(j.canonical(records).encode("utf-8"))<=p.MAX_SNAPSHOT-4000
