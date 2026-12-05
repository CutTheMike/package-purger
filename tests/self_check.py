import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from package_purger import candidates, paths

# norm
assert candidates.norm("qBittorrent") == "qbittorrent"
assert candidates.norm("foo.bar.desktop") == "foobardesktop"

# dangerous filter
assert candidates.simple_candidates("etc") == set()

# safety: root itself never allowed
roots = paths.all_roots(False)
for r in roots:
    assert not paths.is_direct_child(r, roots)

# candidate expansion basic
c = candidates.candidates_for_package if False else candidates.simple_candidates("python-requests")
assert "requests" in c or "python-requests" in c

print("self-check ok")

# os detection
from package_purger import os_detect

info = os_detect.detect_os()
assert os_detect.is_linux() is True
assert os_detect.is_pacman_based() is True
assert os_detect.detect_package_manager() == "pacman"
assert info["supported"] is True
assert info["pacman_based"] is True
print("os-detection ok")
