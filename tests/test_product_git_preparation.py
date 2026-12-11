"""Installed repository preparation has no historical pilot dependency."""
import subprocess
import sys

import pytest

from codexia_manual_agent.standalone_host import git_preparation as installed
from codexia_manual_agent.standalone_host import repository_paths as paths
from codexia_manual_agent.standalone_host import program_authority as j
from tools import dw92b_preparation_ports_v1 as legacy
from tools import dw92b_repository_profile_v1 as repo, dw92b_capabilities_v1 as cap
from test_dw92b_preparation import Read, patch


def test_repository_preparation_compatibility_identity():
    assert cap.relative_path is paths.relative_path
    assert repo.allowed_path is paths.allowed_path
    for name in ("GitProfile","GhRead","snapshot","verify_snapshot","compile_patch",
                 "verify_patch","file_record","text","sha","oid","hex40"):
        assert getattr(legacy,name) is getattr(installed,name)


def test_installed_repository_preparation_exact_candidate():
    read=Read()
    basis=installed.snapshot(read.profile,read)
    proposal=patch()
    candidate=installed.compile_patch(read.profile,basis,proposal)
    assert installed.verify_patch(read.profile,basis,proposal,candidate)==candidate
    assert candidate==legacy.compile_patch(read.profile,basis,proposal)
    assert candidate["publication_authorized"] is False
    assert candidate["ci_verified"] is False
    assert candidate["delivered"] is False
    with pytest.raises(j.Blocked,match="PATH_SCOPE"):
        paths.allowed_path("../secret.py")


def test_repository_preparation_import_without_tools():
    code = """
import sys
class NoHistoricalTools:
    def find_spec(self, fullname, *args):
        if fullname == 'tools' or fullname.startswith('tools.'):
            raise ImportError(fullname)
sys.meta_path.insert(0, NoHistoricalTools())
from codexia_manual_agent.standalone_host import git_preparation, repository_paths
assert repository_paths.allowed_path('src/math.py') == 'src/math.py'
assert git_preparation.oid(b'') == 'e69de29bb2d1d6434b8b29ae775ad8c2e48c5391'
assert not any(n == 'tools' or n.startswith('tools.') for n in sys.modules)
"""
    result=subprocess.run([sys.executable,"-B","-c",code],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
