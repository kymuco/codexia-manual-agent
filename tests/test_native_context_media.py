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


def test_mixed_native_turn_uses_existing_durable_transport(tmp_path):
    from codexia_manual_agent.standalone_host import (
        native_context_media as m, chat_provisioning as cp, cwa_transport as u,
        local_storage as rt,
    )
    from test_chat_provisioning import ChatFixture
    chat=ChatFixture()
    items=[(b'{"goal":"read"}',"context.json"),(PNG,"screen.png")]
    prompt="Read these."
    intent=u.seal(dict(schema="test-media",prompt_sha256=j.sha(prompt),media_manifest=m.manifest(items)))
    rt.write_new(tmp_path/"intent.json",intent)
    chat.mode="read-error"
    def run():
        return cp._fresh_turn(tmp_path,intent,{},prompt,lambda text:text==prompt,
                              client_for=lambda *a,**k:chat,canonical=chat.canonical,media=items)
    with pytest.raises(TimeoutError):
        run()
    chat.mode="normal"
    receipt=run()
    ack=u.read_sealed(tmp_path/"media-prepared.json")
    assert receipt["media_prepared_sha256"]==ack["sha256"]
    assert len(chat.sends)==1 and chat.media==[items]
    assert [x["mimeType"] for x in ack["refs"]]==["application/json","image/png"]
    assert run()==receipt and len(chat.sends)==1
    with pytest.raises(j.Blocked,match="MEDIA_INTENT_CHANGED"):
        cp._fresh_turn(tmp_path,intent,{},prompt,lambda _:True,
                       client_for=lambda *a,**k:chat,canonical=chat.canonical,
                       media=[(b'{"goal":"other"}',"context.json"),(PNG,"screen.png")])
    assert len(chat.sends)==1
