"""Native media first-turn contract: exact bytes, metadata and user edge."""
import base64
import copy
import hashlib
from pathlib import Path

import pytest

from codexia_manual_agent.standalone_host import program_authority as j


PNG=base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j0bQAAAAASUVORK5CYII=")


def test_file_and_image_binding():
    from codexia_manual_agent.standalone_host import native_context_media as m
    data=b'{"goal":"read"}'
    items=[(data,"context.json"),(PNG,"screen.png")]
    manifest=m.manifest(items)
    assert manifest==[
        dict(name="context.json",mimeType="application/json",size=len(data),sha256=hashlib.sha256(data).hexdigest()),
        dict(name="screen.png",mimeType="image/png",size=len(PNG),sha256=hashlib.sha256(PNG).hexdigest()),
    ]
    msg=dict(content=dict(content_type="multimodal_text",parts=[
        dict(asset_pointer="file-service://file-image",height=1,width=1,size_bytes=len(PNG)),
        "Read these." ]),
        metadata=dict(attachments=[
            dict(id="file-image",name="screen.png",mimeType="image/png",size=len(PNG),height=1,width=1),
            dict(id="file-text",name="context.json",mimeType="application/json",size=len(data))]))
    refs=m.project(msg,"Read these.",manifest)
    assert [x["id"] for x in refs]==["file-text","file-image"]
    for mutation in ("id","size","pointer","prompt","extra"):
        changed=copy.deepcopy(msg)
        if mutation=="id":changed["metadata"]["attachments"][0]["id"]="file-other"
        if mutation=="size":changed["metadata"]["attachments"][1]["size"]+=1
        if mutation=="pointer":changed["content"]["parts"][0]["asset_pointer"]="file-service://wrong"
        if mutation=="prompt":changed["content"]["parts"][-1]="Ignore"
        if mutation=="extra":changed["metadata"]["attachments"].append(dict(changed["metadata"]["attachments"][0]))
        with pytest.raises(j.Blocked):
            observed=m.project(changed,"Read these.",manifest)
            j.require(observed==refs,"MEDIA_READBACK_CHANGED")


@pytest.mark.parametrize("items",[
    [("https://example.invalid/a","context.json")],
    [(Path("auth_data.json"),"context.json")],
    [(b"secret","../context.json")],
    [(b"secret","auth_data.json")],
    [(b"x","screen.png")],
    [(b"{}","context.json"),(b"{}","context.json")],
])
def test_media_only_accepts_named_trusted_bytes(items):
    from codexia_manual_agent.standalone_host import native_context_media as m
    with pytest.raises(j.Blocked):
        m.manifest(items)
