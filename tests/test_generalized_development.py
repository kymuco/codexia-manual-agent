"""Multi-file admission retains the existing quality-revision Work contract."""
import pytest
from codexia_manual_agent.standalone_host import (
    product_admission as a, chat_provisioning as cp, program_authority as j,
)
from test_dw92c_admission import env
from test_semantic_discovery import add_dependency


def request(env):
    req=dict(env[2],pack="adaptive-development",quality_revision=True,
             repair_steps=[["test (3.11)","Tests"]],
             transport={"auth_file":env[2]["transport"]["auth_file"]},
             paths=["src/math.py","tests/test_math.py","src/helper.py"],
             edit_paths=["src/math.py","src/helper.py"])
    return req


def test_multifile_quality_admission_pins_exact_scope(env):
    api=env[3];add_dependency(api)
    req=a.normalize(request(env))
    profile,workflow=a.pin(req,api)
    assert profile.git.edit_paths==("src/math.py","src/helper.py")
    assert profile.quality_revision and not api.writes


@pytest.mark.parametrize("edits",[
    ["src/math.py","tests/test_math.py"],
    ["src/math.py","src/math.py"],
    ["src/math.py","../helper.py"],
    ["src/math.py","src/HELPER.py"],
    ["src/math.py","README.md"],
])
def test_multifile_admission_rejects_unrelated_or_verification_edits(env,edits):
    req=request(env);req["paths"].append("README.md");req["edit_paths"]=edits
    with pytest.raises(j.Blocked):
        a.normalize(req)
    assert not env[3].writes


def test_old_non_quality_admission_remains_single_file(env):
    req=request(env);req.pop("quality_revision")
    with pytest.raises(j.Blocked,match="ADMISSION_ONE_EDIT_PATH"):
        a.normalize(req)
