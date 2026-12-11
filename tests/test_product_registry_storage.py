"""Installed local registry primitives retain their historical identities."""
import pytest

from codexia_manual_agent.standalone_host import local_storage as local, registry_storage as storage
from codexia_manual_agent.standalone_host import program_authority as j
from tools import dw85_standalone_driver_v1 as driver, dw92c_registry_v1 as registry


def test_installed_storage_compatibility_exports():
    for name in ("DriverStop", "require", "read_json", "write_new", "owner", "RuntimeStore"):
        assert getattr(driver,name) is getattr(local,name)
    for name in ("safe_path", "ReadStore", "ReadJournal", "identity", "init", "base", "ids"):
        assert getattr(registry,name) is getattr(storage,name)


def test_local_storage_exact_bytes_and_exclusive_write(tmp_path):
    path=tmp_path/"record.json"
    value={"unicode":"Привет","a":[True,1,1.0]}
    expected=(driver.canonical(value)+"\n").encode("utf-8")
    local.write_new(path,value)
    assert path.read_bytes()==expected
    assert local.read_json(path)==value
    with pytest.raises(FileExistsError):
        local.write_new(path,{"replacement":True})
    assert path.read_bytes()==expected
    path.write_text('{"a":1,"a":2}',encoding="utf-8")
    with pytest.raises(driver.DriverStop,match="DUPLICATE_JSON_KEY"):
        local.read_json(path)


def test_registry_storage_requires_exact_session_and_preserves_entry(tmp_path):
    from uuid import uuid4
    pilots=tmp_path/"pilots";pilots.mkdir()
    root=pilots/"session";root.mkdir()
    reg=storage.init(tmp_path/"registry",pilots)
    wid=str(uuid4())
    session=dict(work_id=wid,session_sha256="a"*64,scope={"anchors":{"worker":{"conversation_id":"w"},"controller":{"conversation_id":"c"}}})
    def load(path):
        assert path==root
        return session,None,None,"reviewed-draft",None
    with pytest.raises(j.Blocked,match="REGISTRY_EXACT_SESSION_REQUIRED"):
        storage.register(reg,root,"b"*64,load_session=load)
    assert storage.ids(reg)==[]
    entry=storage.register(reg,root,session["session_sha256"],load_session=load)
    before=(reg/(wid+".json")).read_bytes()
    assert storage.entry(reg,wid,load_session=load)==entry
    assert storage.register(reg,root,session["session_sha256"],load_session=load)==entry
    assert (reg/(wid+".json")).read_bytes()==before
    session["session_sha256"]="b"*64
    with pytest.raises(j.Blocked,match="REGISTRY_BINDING_CHANGED"):
        storage.entry(reg,wid,load_session=load)
