"""Build offline lab kits from the repository root and locally verified ARM64 images."""
from hashlib import file_digest
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def checksum(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def copy_text(root, names):
    for name in names:
        dest = root/name
        dest.parent.mkdir(exist_ok=True, parents=True)
        dest.write_bytes(Path(name).read_bytes().replace(b"\r\n", b"\n"))


def pack(root, dest):
    files = sorted(p for p in root.rglob("*") if p.is_file())
    sums = "".join(f"{checksum(p)}  {p.relative_to(root).as_posix()}\n" for p in files)
    manifest = root/"SHA256SUMS"
    manifest.write_bytes(sums.encode())
    with tarfile.open(dest, "w:gz", compresslevel=3) as archive:
        for path in files+[manifest]:
            info = tarfile.TarInfo(path.relative_to(root.parent).as_posix())
            info.size = path.stat().st_size
            with path.open("rb") as file:
                archive.addfile(info, file)
    print(checksum(dest), dest.name)


def build(stage):
    dest = Path("run-data/kits")
    dest.mkdir(parents=True, exist_ok=True)
    a, b = stage/"pi-a", stage/"pi-b"
    copy_text(a, ["lab/"+name for name in ("run.py","analyze.py","__init__.py","requirements.txt")])
    copy_text(b, ["docker-compose.yml","compose.lab.yml","lab/compose.arm64.yml",
                  "lab/receiver.sh","mqtt_server/config/mosquitto.conf"])
    for root in (a,b):
        copy_text(root, ["docs/two-pi.md"])
        (root/"VERSION").write_bytes((output("git","rev-parse","HEAD")+"\n").encode())
    (a/"wheels").mkdir()
    for line in (a/"lab/requirements.txt").read_text().splitlines():
        if line.startswith("#") or not line:
            continue
        name, version = line.split("==")
        wheel = Path("run-data/wheels")/(name.replace("-","_")+"-"+version+"-py3-none-any.whl")
        (a/"wheels"/wheel.name).write_bytes(wheel.read_bytes())
    tags = ["phoqpi-demo:latest", "phoqpi-broker:2.1.4"]
    ids = ""
    for tag in tags:
        ident = output("docker","image","inspect","--platform","linux/arm64","--format","{{.Id}}",tag)
        ids += tag+" "+ident+"\n"
    (b/"images.txt").write_bytes(ids.encode())
    subprocess.run(["docker","image","save","--platform","linux/arm64","-o",b/"images.tar",*tags], check=True)
    for root in (a,b):
        pack(root, dest/(root.name+".tar.gz"))


if __name__ == "__main__":
    subprocess.run(["git","diff","--quiet","HEAD","--","dashboard","python_app","lab","docs/two-pi.md",
                    "docker-compose.yml","compose.lab.yml","mqtt_server/config"], check=True)
    with TemporaryDirectory() as temp:
        build(Path(temp))
