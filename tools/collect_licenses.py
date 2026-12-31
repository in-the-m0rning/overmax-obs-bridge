"""exe に入れたライブラリのライセンス文書を 1 つのファイルにまとめる（build_exe.bat が build\\venv の Python で実行する）

  python tools/collect_licenses.py 出力先 [site-packages のフォルダ]

exe を配るときは、入っているライブラリの著作権表示とライセンス文書も一緒に渡す必要がある（LGPL の GEOS など）。
パッケージの中にある文書をそのまま集めるので、ライブラリの版が変わっても書き直さなくてよい。
"""

from __future__ import annotations

import re
import sys
from importlib.metadata import Distribution, distributions
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
LINE = "=" * 78
LICENSE_FILE = re.compile(r"licen[cs]e|copying|notice", re.I)
# ビルドに使うだけで、exe には入らないもの（pyinstaller は起動部分が exe に入るので載せる）
BUILD_ONLY = {"pip", "setuptools", "wheel", "altgraph", "pefile", "pywin32-ctypes", "pyinstaller-hooks-contrib"}
# パッケージの文書だけでは分からないこと
NOTES = {
    "rapidocr-onnxruntime": "同梱の OCR モデル（PP-OCR）は PaddleOCR（https://github.com/PaddlePaddle/PaddleOCR、Apache License 2.0）のものです。",
    "shapely": "GEOS（LGPL 2.1）の DLL を含みます。ソースコード: https://libgeos.org",
    "opencv-python": "動画用の FFmpeg の DLL は、OCR に使わないので exe に入れていません（下の文書には FFmpeg の分も載っています）。",
}
HEADER = """\
overmax_obs_bridge.exe のライセンス

ブリッジ本体は MIT License です。exe には、このあとに載せたライブラリも入っています。
ソースコードと、exe を作り直す手順（build_exe.bat）: https://github.com/in-the-m0rning/overmax-obs-bridge
LGPL のライブラリを差し替えるときは、build\\venv の中のファイルを置き換えてから build_exe.bat を実行してください。
"""


def key(dist: Distribution) -> str:
    return re.sub(r"[-_.]+", "-", dist.metadata["Name"]).lower()


def home_page(dist: Distribution) -> str:
    urls = [v.split(",", 1)[1].strip() for v in dist.metadata.get_all("Project-URL") or [] if "," in v]
    return dist.metadata.get("Home-page") or (urls[0] if urls else f"https://pypi.org/project/{dist.metadata['Name']}/")


def license_texts(dist: Distribution) -> List[str]:
    """パッケージに入っているライセンス文書（同じ内容のものは 1 つにする）"""
    texts: List[str] = []
    for f in sorted(dist.files or [], key=str):
        if not LICENSE_FILE.search(f.name) or f.suffix in (".py", ".pyc"):
            continue
        path = Path(str(dist.locate_file(f)))
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace").strip()
            if text and text not in texts:
                texts.append(text)
    return texts


def python_license() -> str:
    for path in (Path(sys.base_prefix) / "LICENSE.txt", Path(sys.base_prefix) / "LICENSE"):
        if path.is_file():
            return path.read_text(encoding="utf-8", errors="replace").strip()
    return "PSF License Agreement: https://docs.python.org/3/license.html"


def main() -> int:
    out = Path(sys.argv[1])
    found: Dict[str, Distribution] = {}
    for dist in distributions(path=sys.argv[2:3] or sys.path):
        if key(dist) not in BUILD_ONLY:
            found.setdefault(key(dist), dist)
    texts = {name: license_texts(dist) for name, dist in found.items()}
    # 文書を入れ忘れているパッケージ（rapidocr-onnxruntime など）のための、Apache License 2.0 の全文
    apache = next((t for ts in texts.values() for t in ts if t.startswith("Apache License") and "Version 2.0" in t[:200]), "")

    parts = [HEADER, f"{LINE}\novermax-obs-bridge\n{LINE}\n\n{(ROOT / 'LICENSE').read_text(encoding='utf-8').strip()}\n",
             f"{LINE}\nPython {sys.version.split()[0]}\nhttps://www.python.org\n{LINE}\n\n{python_license()}\n"]
    missing = []
    for name, dist in sorted(found.items()):
        meta = dist.metadata
        kind = (meta.get("License-Expression") or meta.get("License") or "").strip().split("\n")[0]
        body = texts[name] or ([apache] if apache and "apache" in kind.lower() else [])
        if not body:
            missing.append(name)
            body = [f"（パッケージにライセンス文書が入っていません: {kind or '不明'}）"]
        head = [f"{meta['Name']} {meta['Version']}", home_page(dist)] + ([NOTES[name]] if name in NOTES else [])
        separator = f"\n\n{'-' * 78}\n\n"
        parts.append("\n".join([LINE, *head, LINE, "", separator.join(body), ""]))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(parts), encoding="utf-8-sig")  # メモ帳で開いても文字化けしないよう BOM をつける
    print(f"{out}: {len(found)} packages" + (f", no license text: {', '.join(missing)}" if missing else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
