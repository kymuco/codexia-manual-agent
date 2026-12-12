"""Native attachment evidence for a trusted, already selected CWA context.

Local hashes bind the bytes given to CWA; provider IDs and canonical metadata
bind the submitted attachment references. The latter are not remote byte hashes.
No path resolution, URL downloads, model-directed upload or authority here.
"""
import hashlib
import re

from codexia_manual_agent.standalone_host import program_authority as j

MIMES={".json":"application/json",".txt":"text/plain",".md":"text/markdown",
       ".png":"image/png",".jpg":"image/jpeg",".jpeg":"image/jpeg"}
MAX_ITEM=1_000_000
MAX_TOTAL=2_000_000


def manifest(items):
    j.require(type(items) in (list,tuple) and 1<=len(items)<=8,"MEDIA_ITEMS")
    result=[];names=set();hashes=set();total=0
    for item in items:
        j.require(type(item) is tuple and len(item)==2,"MEDIA_ITEM")
        data,name=item
        j.require(type(data) is bytes and 0<len(data)<=MAX_ITEM
                  and type(name) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}",name)
                  and ".." not in name and name.casefold() not in names,
                  "MEDIA_ITEM")
        # Defense in depth; caller must choose authorized evidence, not rely on
        # filename filtering to detect secrets in a file's contents.
        tokens=re.split(r"[^a-z0-9]+",name.lower())
        j.require(not set(tokens)&{"auth","credential","credentials","secret","secrets","token",
                                  "tokens","password","passwords","cookie","cookies","key","keys"},
                  "MEDIA_NAME")
        mime=MIMES.get("."+name.rsplit(".",1)[-1].lower())
        j.require(mime is not None,"MEDIA_TYPE")
        if mime=="image/png":
            j.require(data.startswith(b"\x89PNG\r\n\x1a\n"),"MEDIA_IMAGE_SIGNATURE")
        elif mime=="image/jpeg":
            j.require(data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"),"MEDIA_IMAGE_SIGNATURE")
        else:
            try:data.decode("utf-8")
            except UnicodeError:raise j.Blocked("MEDIA_TEXT_ENCODING") from None
            j.require(b"\x00" not in data,"MEDIA_TEXT_ENCODING")
        digest=hashlib.sha256(data).hexdigest()
        # CWA caches uploaded images by bytes; avoid aliased names/IDs.
        j.require(digest not in hashes,"MEDIA_DUPLICATE_BYTES")
        hashes.add(digest);names.add(name.casefold());total+=len(data)
        result.append(dict(name=name,mimeType=mime,size=len(data),sha256=digest))
    j.require(total<=MAX_TOTAL,"MEDIA_TOTAL_SIZE")
    return result


def _identity(value):
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,256}",value) is not None


def _dimension(value):
    return type(value) is int and 0<value<=100000


def validate_refs(refs,expected):
    j.require(type(refs) is list and len(refs)==len(expected),"MEDIA_ATTACHMENT_COUNT")
    ids=set()
    for ref,item in zip(refs,expected):
        image=item["mimeType"].startswith("image/")
        fields={"id","name","mimeType","size"}|({"height","width"} if image else set())
        j.require(type(ref) is dict and set(ref)==fields and _identity(ref["id"])
                  and ref["id"] not in ids and type(ref["size"]) is int
                  and all(ref[k]==item[k] for k in ("name","mimeType","size")),
                  "MEDIA_ATTACHMENT_CHANGED")
        if image:j.require(_dimension(ref["height"]) and _dimension(ref["width"]),"MEDIA_IMAGE_DIMENSIONS")
        ids.add(ref["id"])
    return refs


def project(message,prompt,expected):
    """Normalize CWA prepared or canonical user message attachment evidence."""
    j.require(type(message) is dict and type(message.get("metadata")) is dict
              and type(message.get("content")) is dict,"MEDIA_MESSAGE")
    attachments=message["metadata"].get("attachments")
    j.require(type(attachments) is list and len(attachments)==len(expected),"MEDIA_ATTACHMENT_COUNT")
    refs=[]
    for item in expected:
        matches=[a for a in attachments if type(a) is dict and a.get("name")==item["name"]]
        j.require(len(matches)==1,"MEDIA_ATTACHMENT_CHANGED")
        fields=("id","name","mimeType","size")
        if item["mimeType"].startswith("image/"):fields+=("height","width")
        refs.append({k:matches[0].get(k) for k in fields})
    validate_refs(refs,expected)
    parts=message["content"].get("parts")
    images=[ref for ref in refs if ref["mimeType"].startswith("image/")]
    j.require(type(parts) is list and len(parts)==1+len(images)
              and parts[-1]==prompt
              and message["content"].get("content_type")==("multimodal_text" if images else "text"),
              "MEDIA_PROMPT_CHANGED")
    for part,ref in zip(parts,images):
        j.require(type(part) is dict and part.get("asset_pointer")=="file-service://"+ref["id"]
                  and part.get("size_bytes")==ref["size"] and type(part.get("size_bytes")) is int
                  and part.get("height")==ref["height"] and part.get("width")==ref["width"],
                  "MEDIA_IMAGE_POINTER_CHANGED")
    return refs


def prepared(event,dispatch,prompt,expected):
    payload=event.get("payload")
    j.require(type(payload) is dict and payload.get("conversation_id")==dispatch["conversation_id"]
              and payload.get("parent_message_id")==dispatch["parent_message_id"],"MEDIA_PREPARED_EDGE")
    messages=payload.get("messages")
    j.require(type(messages) is list and len(messages)==1 and type(messages[0]) is dict,
              "MEDIA_PREPARED_MESSAGE")
    msg=messages[0]
    j.require(msg.get("id")==dispatch["user_message_id"] and msg.get("author",{}).get("role")=="user",
              "MEDIA_PREPARED_MESSAGE")
    return project(msg,prompt,expected)
