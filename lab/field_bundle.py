"""Create a portable report with a fixed, reviewed list of aggregate files."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile


def bundle(target):
    shared = Path("evidence/factorial")
    items = ["factorial.html","summary.csv","effects.csv","paired.csv","trials.csv",
             "observer-hours.csv","recorder-cost.csv","recount.py"]
    readme = Path("docs/physical-factorial.md").read_text(encoding="utf-8-sig")
    readme = readme.split("## Recount")[0].replace("../evidence/factorial/","")
    readme = readme.replace("[separate simulations and Linux controls](controlled-followup.md)",
                            "separate simulations and Linux controls")
    readme = readme.replace("[three-rule study](ablation-results.md)","three-rule study")
    readme += """## Reading this archive

Extract all files together and open factorial.html in a browser. Use the deadline menu to explore the timing sensitivity. Run `python recount.py` with Python 3.11 or newer to cross-check the tables without extra packages. The included checksums detect accidental changes. Original databases remain separate.
"""
    content = {name:(shared/name).read_bytes() for name in items}
    content["README.md"] = readme.encode()
    content["SHA256SUMS"] = "".join(hashlib.sha256(data).hexdigest()+"  "+name+"\n"
                                    for name,data in content.items()).encode()
    with zipfile.ZipFile(target,"x") as archive:
        for name,data in content.items():
            entry = zipfile.ZipInfo(name)
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry,data)
    with zipfile.ZipFile(target) as archive, tempfile.TemporaryDirectory() as folder:
        if archive.testzip() or any(archive.read(k)!=v for k,v in content.items()):
            raise ValueError("Bundle mismatch")
        archive.extractall(folder)
        subprocess.run([sys.executable,"recount.py"],cwd=folder,check=True)
    print(hashlib.sha256(target.read_bytes()).hexdigest())


if __name__=="__main__":
    bundle(Path(sys.argv[1]))
