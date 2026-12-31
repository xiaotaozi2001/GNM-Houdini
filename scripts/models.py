import hashlib
from pathlib import Path
import sys

import requests


SHAPES = {
    "gnm_head": "89bfb586614cf9baf7afbbe552877d6e96ea9d1877117fb8d01ebca0b0a2fc44",
    "gnm_openxr_head": "92b12b276fa9612c529ff58ff68847691ba31ec3551f498f8f7e32a5dc544229",
    "gnm_body": "262c7a3ff1a3b28926b3b251324a58c465eace7a8d1950c9da28f41db3556353",
}
PREDICTORS = (
    (
        "glr-v4", "glr_head_small", "prediction/v4_0/landmarks/head/edge_xxs",
        "6e3426d4e9d84eeef0fc6fd29b00ed01ce7ea57d7da85e729a00c16bf41102b2",
        "3bc19356b095dd4973e9781c771eb0838787f7dc5c3e1544b56c7670d01cb174",
    ),
    (
        "gmr-v4", "gmr_head", "prediction/v4_0/gmr/head/vit_large",
        "2f5a27643cbf29a6d534668f2228aa8b86e2d701e61c9c78d19225025dad15e8",
        "6ad55f8ce0404940b7ac1da758ec7a663f7b433de20f6d3146c41506ddf7e877",
    ),
    (
        "gnm-expression-mapper-v4", "gnm_head_pca_to_openxr",
        "mappers/openxr/http/v4_0/tflite/gnm_head_pca_to_openxr",
        "d331bceff88edda9d328d1fc5cb475f98cbacd958048ee989dd0df0cfb95f367",
        "3ad858ea7c74dc6f01af3a76f442717d99de555d19616254a2271d0b5df97ea1",
    ),
)


def verify(path, digest):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"GNM 文件校验失败，请检查版本和文件完整性 {path}")


def download(remote, path, digest):
    if path.exists():
        verify(path, digest)
        print(f"校验通过 {path}")
        return
    print(f"下载 {remote}", flush=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(path.suffix + ".partial")
    # 大模型以 32 MiB 分段下载，网络中断后从已写入的字节继续。
    start = partial.stat().st_size if partial.exists() else 0
    url = f"https://huggingface.co/google/{remote}"
    with requests.Session() as session:
        while True:
            end = start + 32 * 1024**2 - 1
            headers = {"Range": f"bytes={start}-{end}"} if path.suffix != ".json" else {}
            with session.get(url, headers=headers, stream=True, timeout=120) as res:
                res.raise_for_status()
                if res.status_code == 200 and (not start or path.suffix == ".json"):
                    with partial.open("wb") as stream:
                        for chunk in res.iter_content(1024**2):
                            stream.write(chunk)
                    break
                if res.status_code != 206:
                    raise ValueError(f"服务器未返回分段文件 {remote}")
                block, length = res.headers["Content-Range"].split("/")
                total = int(length)
                end = min(end, total - 1)
                if block != f"bytes {start}-{end}":
                    raise ValueError(f"下载区间不匹配 {block}")
                with partial.open("ab") as stream:
                    for chunk in res.iter_content(1024**2):
                        stream.write(chunk)
            start = partial.stat().st_size
            if start != end + 1:
                raise ValueError(f"分段长度不匹配 {partial}")
            print(f"{start / total:.0%}", flush=True)
            if start == total:
                break
    verify(partial, digest)
    partial.rename(path)


def prepare_models(root):
    for model, digest in SHAPES.items():
        name = f"v4_0/{model}.npz"
        download(f"gnm-v4/resolve/main/{name}", root / name, digest)
    for repo, variant, dest, metadata_hash, weight_hash in PREDICTORS:
        for name, digest in (("metadata.json", metadata_hash), ("model.tflite", weight_hash)):
            download(f"{repo}/resolve/main/v4_0/tflite/{variant}/{name}", root / dest / name, digest)


if __name__ == "__main__":
    prepare_models(Path(sys.argv[1]))
