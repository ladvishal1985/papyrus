"""
Download real PDFs for pipeline testing from arXiv (always publicly accessible).
Validates each download is an actual PDF before saving.

Usage:
    python download_test_pdfs.py
"""
import os
import time
from pathlib import Path

import requests

# arXiv PDF URLs — direct links, no auth required
ARXIV_IDS = [
    "1706.03762",  # Attention Is All You Need
    "1810.04805",  # BERT
    "2005.14165",  # GPT-3
    "1512.03385",  # ResNet
    "2010.11929",  # ViT
    "1406.2661",   # GANs
    "1301.3666",   # word2vec
    "2103.00020",  # CLIP
    "1409.1556",   # VGG
    "2204.02311",  # PaLM
    "1803.10122",  # YOLOv3
    "2112.10752",  # Stable Diffusion
    "1602.07360",  # SqueezeNet
    "1905.02175",  # RoBERTa
    "2010.02193",  # GPT-Neo
]

HEADERS = {"User-Agent": "Mozilla/5.0 (test-pipeline-downloader/1.0)"}
OUT_DIR = Path("test_pdfs")
OUT_DIR.mkdir(exist_ok=True)


def is_pdf(data: bytes) -> bool:
    return data.lstrip()[:4] == b"%PDF"


def download(arxiv_id: str, dest: Path) -> bool:
    url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=30)
        if resp.status_code != 200:
            print(f"  ✗ HTTP {resp.status_code} — {url}")
            return False
        if not is_pdf(resp.content):
            print(f"  ✗ Not a PDF — {url}")
            return False
        dest.write_bytes(resp.content)
        print(f"  ✓ {dest.name}  ({len(resp.content) // 1024} KB)  [{arxiv_id}]")
        return True
    except Exception as e:
        print(f"  ✗ Error: {e}")
        return False


def main() -> None:
    print(f"Downloading {len(ARXIV_IDS)} PDFs to {OUT_DIR}/\n")
    ok = 0
    for i, arxiv_id in enumerate(ARXIV_IDS, start=1):
        dest = OUT_DIR / f"paper_{i:03d}.pdf"
        if dest.exists() and is_pdf(dest.read_bytes()):
            print(f"  — {dest.name} already exists, skipping")
            ok += 1
            continue
        if download(arxiv_id, dest):
            ok += 1
        time.sleep(1)   # be polite to arXiv

    print(f"\nDone — {ok}/{len(ARXIV_IDS)} valid PDFs in {OUT_DIR}/")


if __name__ == "__main__":
    main()
