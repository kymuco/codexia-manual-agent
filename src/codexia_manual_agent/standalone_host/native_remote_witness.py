"""Portable, owner-transferred native witness requests.

No provider credentials, remote publication or automatic dispatch. The worker
uses the existing container executor. A digest binds bytes, not worker identity;
the client must explicitly trust the transferred receipt's provenance.
"""
import argparse
import base64
from pathlib import Path

from codexia_manual_agent.standalone_host import (
    autonomous_execution as ae, git_preparation as p, program_authority as j,
    product_registry as r, local_storage as rt, chat_provisioning as cp,
    cwa_transport as u,
)

REQUEST="codexia.native-remote-request.v1"
RECEIPT="codexia.native-remote-receipt.v1"
TRANSPORT="portable-remote-v1"
VARIANTS=("baseline","candidate")
MAX_REQUEST=24*1024*1024
MAX_RECEIPT=65536


def _sealed(row,fields,schema,code):
    j.require(type(row) is dict and set(row)==set(fields)|{"schema","sha256"}
              and row["schema"]==schema and row["sha256"]==j.digest(
                  {k:v for k,v in row.items() if k!="sha256"}),code)


def _read(path,limit):
    path=r.safe_path(path)
    j.require(path.is_file(),"REMOTE_WITNESS_FILE")
    with path.open("rb") as f:raw=f.read(limit+1)
    j.require(0<len(raw)<=limit,"REMOTE_WITNESS_SIZE")
    return j.strict(raw.decode("utf-8"),limit=limit)


def read_request(path):
    return validate_request(_read(path,MAX_REQUEST))


def read_receipt(path):
    return _read(path,MAX_RECEIPT)


def _snapshot(snapshot,variant,witness_sha256):
    from codexia_manual_agent.standalone_host import native_verification as nv
    fields={"schema","repository","repository_id","base_commit","variant",
            "files","omitted","git_tree","snapshot_sha256"}
    j.require(type(snapshot) is dict and set(snapshot)==fields
              and snapshot["schema"]=="codexia.test-snapshot.v1"
              and snapshot["variant"]==variant
              and type(snapshot["repository"]) is str
              and type(snapshot["repository_id"]) is int and snapshot["repository_id"]>0
              and p.hex40(snapshot["base_commit"]) and p.hex40(snapshot["git_tree"])
              and snapshot["snapshot_sha256"]==j.digest(
                  {k:v for k,v in snapshot.items() if k!="snapshot_sha256"}),
              "REMOTE_WITNESS_SNAPSHOT")
    rows=snapshot["files"];omitted=snapshot["omitted"]
    j.require(type(rows) is list and 1<len(rows)<=1001 and type(omitted) is list
              and len(omitted)<=1000,"REMOTE_WITNESS_SNAPSHOT")
    names=[];parts={};total=0;witness=None
    for row in rows:
        j.require(type(row) is dict and set(row)=={"path","blob","sha256","content"}
                  and type(row["content"]) is str,"REMOTE_WITNESS_FILE_ROW")
        path=p.repo.allowed_path(row["path"])
        j.require(path==nv.WITNESS_PATH or path.startswith("src/")
                  or ("/" not in path and path.endswith(".py")),"REMOTE_WITNESS_PATH")
        names.append(path)
        segments=path.split("/")
        for i in range(1,len(segments)+1):
            key="/".join(segments[:i]);fold=key.casefold()
            j.require(parts.get(fold,key)==key,"REMOTE_WITNESS_PATH_COLLISION")
            parts[fold]=key
        try:raw=base64.b64decode(row["content"],validate=True)
        except (ValueError,TypeError):raise j.Blocked("REMOTE_WITNESS_BYTES") from None
        total+=len(raw)
        j.require(total<=ae.MAX_SNAPSHOT_BYTES and row["blob"]==p.oid(raw)
                  and row["sha256"]==p.sha(raw),"REMOTE_WITNESS_BYTES")
        if path==nv.WITNESS_PATH:witness=nv.validate_witness(raw)
    j.require(names==sorted(names) and len(set(names))==len(names)
              and not any("/".join(name.split("/")[:i]) in names
                          for name in names for i in range(1,len(name.split("/")))),
              "REMOTE_WITNESS_PATH_COLLISION")
    j.require(witness is not None and p.sha(witness)==witness_sha256,"REMOTE_WITNESS_TEST")
    j.require(all(type(x) is dict and set(x)=={"path","reason"}
                  and type(x["path"]) is str and type(x["reason"]) is str
                  for x in omitted),"REMOTE_WITNESS_OMISSIONS")
    return witness


def validate_request(row):
    _sealed(row,{"intent_sha256","image","witness_sha256","snapshots"},REQUEST,"REMOTE_WITNESS_REQUEST")
    j.require(j.hex64(row["intent_sha256"]) and j.hex64(row["witness_sha256"])
              and type(row["snapshots"]) is dict and set(row["snapshots"])==set(VARIANTS)
              and len(j.canonical(row).encode())<=MAX_REQUEST,"REMOTE_WITNESS_REQUEST")
    ae.image_id(row["image"])
    a,b=(row["snapshots"][k] for k in VARIANTS)
    witnesses=[_snapshot(row["snapshots"][k],k,row["witness_sha256"]) for k in VARIANTS]
    j.require(witnesses[0]==witnesses[1] and a["repository"]==b["repository"]
              and a["repository_id"]==b["repository_id"],"REMOTE_WITNESS_PAIR")
    return row


def build_request(intent,snapshots):
    return validate_request(u.seal(dict(schema=REQUEST,intent_sha256=intent["sha256"],
                image=intent["image"],witness_sha256=intent["witness_sha256"],snapshots=snapshots)))


def bind_request(request,intent):
    from codexia_manual_agent.standalone_host import native_verification as nv
    validate_request(request)
    j.require(request["intent_sha256"]==intent["sha256"] and request["image"]==intent["image"]
              and request["witness_sha256"]==intent["witness_sha256"]
              and {k:nv._pin(v) for k,v in request["snapshots"].items()}==intent["snapshots"]
              and request["snapshots"]["baseline"]["base_commit"]==intent["publication"]["base"]
              and request["snapshots"]["candidate"]["base_commit"]==intent["publication"]["head"]
              and request["snapshots"]["candidate"]["git_tree"]==intent["publication"]["tree"],
              "REMOTE_WITNESS_BINDING")
    return request


def validate_receipt(row,request):
    _sealed(row,{"request_sha256","image","outcomes"},RECEIPT,"REMOTE_WITNESS_RECEIPT")
    j.require(row["request_sha256"]==request["sha256"] and row["image"]==request["image"]
              and type(row["outcomes"]) is dict and set(row["outcomes"])==set(VARIANTS),
              "REMOTE_WITNESS_RECEIPT")
    for k in VARIANTS:
        outcome=ae._validate_outcome(row["outcomes"][k])
        j.require(outcome["status"]=="completed","REMOTE_WITNESS_INCONCLUSIVE")
    return row


def execute(request,state,*,run=None):
    """The configured trusted worker executes a request with no GitHub access.

    Retain the same state directory on retry; a different worker/state root
    is a different execution domain and cannot guarantee global at-most-once.
    """
    from codexia_manual_agent.standalone_host import native_verification as nv
    request=validate_request(request)
    root=cp._folder(r.safe_path(state)/request["sha256"])
    with rt.owner(root):
        result_path=root/"receipt.json"
        if cp._exists(result_path):
            return validate_receipt(read_receipt(result_path),request)
        outcomes={}
        for k in VARIANTS:
            path=cp._folder(root/k)
            result=ae.perform_snapshot(path,request["image"],nv._action(k),
                dict(candidate_sha256=request["sha256"]),request["snapshots"][k],run=run)
            outcomes[k]={name:result[name] for name in ("status","returncode","output","truncated")}
            j.require(outcomes[k]["status"]=="completed","REMOTE_WITNESS_INCONCLUSIVE")
        receipt=validate_receipt(u.seal(dict(schema=RECEIPT,request_sha256=request["sha256"],
                    image=request["image"],outcomes=outcomes)),request)
        rt.write_new(result_path,receipt)
        return receipt


def main(argv=None):
    parser=argparse.ArgumentParser(description="Execute one owner-approved portable witness on a trusted Docker host.")
    parser.add_argument("--request",type=Path,required=True)
    parser.add_argument("--state",type=Path,required=True)
    parser.add_argument("--result",type=Path,required=True)
    args=parser.parse_args(argv)
    request=read_request(args.request)
    result=args.result.absolute()
    j.require(r.safe_path(result.parent)==result.parent and not cp._exists(result),
              "REMOTE_WITNESS_OUTPUT_EXISTS")
    print("Request:",request["sha256"],"Image:",request["image"])
    print("Only run a request you reviewed and are authorized to execute. Type RUN WITNESS:")
    j.require(input().strip()=="RUN WITNESS","REMOTE_WITNESS_DECLINED")
    receipt=execute(request,args.state)
    rt.write_new(result,receipt)
    print("Portable receipt:",receipt["sha256"])


if __name__=="__main__":
    main()
