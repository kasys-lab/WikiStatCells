"""src 配下のコマンド実行エントリーポイント。"""

from __future__ import annotations

from pathlib import Path

import typer

import src.build_stats_jsonl as _bsj

app = typer.Typer(add_completion=False)


@app.command("build-stats-jsonl")
def build_stats_jsonl_cmd(
    lang: str = typer.Option(..., "--lang", help="'ja' or 'en'"),
    dataset_root: Path = typer.Option(Path("WikiStatCells"), "--dataset-root"),
) -> None:
    """WikiStatCells/{lang}/stats/ の統計ファイルを stats.jsonl に変換する。"""
    if lang not in {"ja", "en"}:
        print(f"ERROR: invalid lang {lang!r}, must be 'ja' or 'en'")
        raise typer.Exit(code=1)
    files, cells = _bsj.build_stats_jsonl(lang, dataset_root)
    out = dataset_root / lang / "stats.jsonl"
    print(f"Written: {files} files, {cells} cells → {out}")


if __name__ == "__main__":
    app()
