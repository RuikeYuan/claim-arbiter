"""
加密同步：把不进 Git 的数据（../data 下的样例集/测试集、.env.local 里的 API Key）打成 AES-256 加密的 zip，
放在 secrets/vault.zip 随仓库同步；另一台电脑拉取后输入同一密码解开。密码不保存在任何地方。

用法：
  python tools/vault.py pack     打包（覆盖 secrets/vault.zip）
  python tools/vault.py unpack   解包到 ../data 和 .env.local（同名文件会被覆盖）
  python tools/vault.py list     只列出包内文件（需要密码）
加密包可用 7-Zip 打开（AES-256），里面是内层 payload.zip。依赖：pip install pyzipper
"""
from __future__ import annotations

import getpass
import io
import sys
import zipfile
from pathlib import Path

import pyzipper

CODE = Path(__file__).resolve().parent.parent
DATA = CODE.parent / "data"
ENV = CODE / ".env.local"
VAULT = CODE / "secrets" / "vault.zip"
SKIP_DIRS = {"manual_html", "__pycache__"}


def _password(confirm: bool) -> bytes:
    pw = getpass.getpass("密码（输入时不显示）：")
    if confirm:
        if len(pw) < 10:
            sys.exit("密码至少 10 位。")
        if getpass.getpass("再输一次：") != pw:
            sys.exit("两次输入不一致。")
    return pw.encode("utf-8")


def pack():
    files = []
    if DATA.exists():
        files += [p for p in DATA.rglob("*") if p.is_file() and not SKIP_DIRS & set(p.relative_to(DATA).parts)]
    if ENV.exists():
        files.append(ENV)
    if not files:
        sys.exit(f"没有可打包的文件（找不到 {DATA} 和 {ENV}）。")
    pw = _password(confirm=True)
    VAULT.parent.mkdir(exist_ok=True)
    tmp = VAULT.with_suffix(".tmp")
    # 先打成内层包再整体加密：zip 加密不隐藏文件名，内层包能把专题名等也藏起来
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as zi:
        for p in files:
            zi.write(p, ".env.local" if p == ENV else "data/" + p.relative_to(DATA).as_posix())
    with pyzipper.AESZipFile(tmp, "w", compression=pyzipper.ZIP_STORED, encryption=pyzipper.WZ_AES) as z:
        z.setpassword(pw)
        z.writestr("payload.zip", inner.getvalue())
    tmp.replace(VAULT)
    print(f"已打包 {len(files)} 个文件 → {VAULT}（{VAULT.stat().st_size / 1e6:.1f} MB）")


def _open(pw: bytes) -> zipfile.ZipFile:
    if not VAULT.exists():
        sys.exit(f"找不到 {VAULT}，先在另一台电脑运行打包并同步。")
    z = pyzipper.AESZipFile(VAULT)
    z.setpassword(pw)
    try:
        data = z.read("payload.zip")
    except RuntimeError:
        sys.exit("密码不对。")
    return zipfile.ZipFile(io.BytesIO(data))


def unpack():
    z = _open(_password(confirm=False))
    n = 0
    for info in z.infolist():
        name = info.filename
        if name.startswith("/") or ".." in Path(name).parts:
            continue  # 不解出包外路径
        dest = ENV if name == ".env.local" else DATA / name[len("data/"):] if name.startswith("data/") else None
        if dest is None:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(z.read(info))
        n += 1
    print(f"已解出 {n} 个文件：数据 → {DATA}，Key → {ENV}")


def list_():
    z = _open(_password(confirm=False))
    for info in z.infolist():
        print(f"{info.file_size:>10}  {info.filename}")


if __name__ == "__main__":
    {"pack": pack, "unpack": unpack, "list": list_}.get((sys.argv[1:] or [""])[0], lambda: sys.exit(__doc__))()
