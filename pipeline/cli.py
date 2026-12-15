"""Command line: `python -m pipeline run <article or URL> [--review] [--from <stage>]` and `doctor`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pipeline import exitcodes, stages
from pipeline.paths import FORMATS, PROJECT_ROOT, ArticlePaths


def _stage_table() -> str:
    lines = [
        "input: a Markdown article with front matter (source/article-XX.md), or a web",
        "address, a saved .html page or a .docx file. Those are first turned into",
        "source/article-NN.md (publisher and promotional suggested from the page).",
        "",
        "stages, in run order:",
    ]
    for i, name in enumerate(stages.STAGE_NAMES, start=1):
        lines.append(f"  {i}. {name:<10} {stages.DESCRIPTIONS[name]}")
    lines += [
        "",
        "With --review the run stops after the first 'docs' (exit 0); read the",
        "fact sheet, then run again with --from tts.",
        "",
        "exit codes: 0 success or review stop, 1 checker or length failure,",
        "2 missing setup or input, 3 provider unavailable after retries",
    ]
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pipeline",
        description="Turn one article into a 1920x1080 explainer MP4 with an AI voiceover.",
        epilog=_stage_table(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", metavar="{run,batch,doctor}")
    sub.required = True

    run = sub.add_parser(
        "run",
        help="run the pipeline on one article",
        description="Run every stage on one article, or start at --from <stage>.",
        epilog=_stage_table(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    run.add_argument(
        "article",
        help="source/article-XX.md, a web address (https://...), a saved .html page or a .docx file",
    )
    run.add_argument(
        "--review",
        action="store_true",
        help="stop after the fact sheet is written so a person can review it",
    )
    run.add_argument(
        "--from",
        dest="from_stage",
        metavar="STAGE",
        choices=stages.STAGE_NAMES,
        help="start at this stage: " + ", ".join(stages.STAGE_NAMES),
    )

    run.add_argument(
        "--format",
        choices=FORMATS,
        default="landscape",
        help="landscape 1920x1080 (default) or vertical 1080x1920 for Shorts, Reels and TikTok; "
             "a vertical video is saved as <id>-vertical.mp4 next to the landscape one",
    )
    run.add_argument(
        "--publisher",
        metavar="NAME",
        help="publisher name for a new article from a web address, .html or .docx (else suggested)",
    )
    run.add_argument(
        "--promotional",
        choices=["true", "false"],
        help="does the article rank or promote its own publisher (else suggested)",
    )

    batch = sub.add_parser(
        "batch",
        help="run the pipeline on every article listed in a text file",
        description="Run every article in a list, one after the other. A failed article does not "
                    "stop the others; a summary is printed at the end and saved in output/.",
    )
    batch.add_argument(
        "list",
        type=Path,
        help="text file with one article per line: a web address or a file path (# starts a comment)",
    )
    batch.add_argument("--review", action="store_true", help="stop each article at the review point")
    batch.add_argument(
        "--from", dest="from_stage", metavar="STAGE", choices=stages.STAGE_NAMES,
        help="start every article at this stage",
    )
    batch.add_argument("--format", choices=FORMATS, default="landscape", help="landscape (default) or vertical")

    sub.add_parser(
        "doctor",
        help="check Python, Node, FFmpeg, folders, config and the LLM key",
        description="Check that this machine is set up to run the pipeline.",
    )
    return parser


def _err(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)


def _rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path)


def cmd_run(args: argparse.Namespace, root: Path) -> int:
    from pipeline import config as config_mod
    from pipeline import envfile
    from pipeline.frontmatter import FrontMatterError, read_article

    from pipeline import ingest

    ingested = ingest.is_ingest_input(args.article)
    if not ingested and (args.publisher or args.promotional):
        _err("--publisher and --promotional are only for a web address, .html or .docx input; "
             "for a .md file set them in its front matter")
        return exitcodes.SETUP
    if ingested:
        print("== ingest")
        try:
            article = ingest.run(
                args.article,
                root,
                publisher=args.publisher,
                promotional=None if args.promotional is None else args.promotional == "true",
            )
        except ingest.IngestError as exc:
            _err(str(exc))
            return exitcodes.SETUP
    else:
        article = Path(args.article)
        if not article.is_absolute():
            article = Path.cwd() / article
        if not article.is_file():
            _err(f"article file not found: {args.article}")
            return exitcodes.SETUP
        if article.suffix.lower() != ".md":
            _err(f"article must be a Markdown file (.md), a web address, .html or .docx: {args.article}")
            return exitcodes.SETUP

    try:
        envfile.load_env(root / ".env")
    except envfile.EnvFileError as exc:
        _err(str(exc))
        return exitcodes.SETUP
    try:
        cfg = config_mod.load(root / "pipeline" / "config.yaml")
    except config_mod.ConfigError as exc:
        _err(str(exc))
        return exitcodes.SETUP
    try:
        meta, body = read_article(article)
    except FrontMatterError as exc:
        _err(f"{args.article}: {exc}")
        return exitcodes.SETUP

    fmt = getattr(args, "format", "landscape")
    if fmt == "vertical":
        cfg["video"]["width"], cfg["video"]["height"] = (
            min(int(cfg["video"]["width"]), int(cfg["video"]["height"])),
            max(int(cfg["video"]["width"]), int(cfg["video"]["height"])),
        )
    paths = ArticlePaths.for_article(article, root=root, format=fmt)

    if args.from_stage:
        missing = [p for p in stages.required_inputs(args.from_stage, paths) if not p.exists()]
        if missing:
            _err(
                f"--from {args.from_stage} needs files that do not exist yet:\n"
                + "\n".join(f"  {_rel(p, root)}" for p in missing)
                + "\nRun the earlier stages first (or run without --from)."
            )
            return exitcodes.SETUP

    ctx = stages.RunContext(paths=paths, config=cfg, meta=meta, body=body, review=args.review)
    print(f"Article {paths.id} (publisher: {meta['publisher']}, promotional: {meta['promotional']}"
          + (f", format: {fmt}" if fmt != "landscape" else "") + ")")
    plan = stages.plan_from(args.from_stage)
    # New scenes after a length miss only when this run wrote the scenes itself: scenes a
    # person reviewed (`--from tts`) are never replaced without asking.
    length_retries = int(cfg["speech"].get("length_retries", 0)) if "scenes" in plan else 0
    i = 0
    while i < len(plan):
        step = plan[i]
        i += 1
        if step == stages.REVIEW:
            if args.review:
                if ingested:
                    print(
                        f"Check {_rel(article, root)} first: the publisher and promotional "
                        "lines are suggestions, and the text should be the whole article and "
                        "nothing else. After a change there, run it again with --from sentences --review."
                    )
                print(
                    f"Stopped for review. Read {_rel(paths.factsheet_md, root)}, then run:\n"
                    f"  python -m pipeline run {_rel(article, root)} --from tts"
                    + (f" --format {fmt}" if fmt != "landscape" else "")
                )
                return exitcodes.OK
            continue
        print(f"== {step}")
        code = stages.STAGES[step](ctx)
        if code == exitcodes.CHECK_FAILED and step == "tts" and ctx.measured_wpm and length_retries > 0:
            length_retries -= 1
            wpm = max(60, round(ctx.measured_wpm))
            ctx.measured_wpm = None
            cfg["speech"]["words_per_minute"] = wpm
            print(f"The voice spoke at {wpm} words per minute for this article; asking for new "
                  "scenes at that rate.")
            plan[i:i] = ["scenes", "verify", "docs", "tts"]
            continue
        if code != exitcodes.OK:
            return code
    if paths.final_mp4.exists() and "check" in plan:
        print(f"Done: {_rel(paths.final_mp4, root)}")
    else:
        print("Done.")
    return exitcodes.OK


def _safe_console() -> None:
    """Article text can hold characters a Windows console code page cannot print
    (for example curly quotes or currency signs); print a '?' instead of crashing."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


BATCH_RESULT = {
    exitcodes.OK: "ok",
    exitcodes.CHECK_FAILED: "check or length failed",
    exitcodes.SETUP: "missing setup or input",
    exitcodes.PROVIDER: "LLM unavailable",
}


def read_batch_list(path: Path) -> list[str]:
    entries = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.split(" #", 1)[0].strip() if not line.lstrip().startswith("#") else ""
        if line:
            entries.append(line)
    return entries


def cmd_batch(args: argparse.Namespace, root: Path) -> int:
    from datetime import datetime

    lst = args.list if args.list.is_absolute() else Path.cwd() / args.list
    if not lst.is_file():
        _err(f"list file not found: {args.list}")
        return exitcodes.SETUP
    entries = read_batch_list(lst)
    if not entries:
        _err(f"{args.list} lists no articles")
        return exitcodes.SETUP
    results: list[tuple[str, int, str]] = []
    for n, entry in enumerate(entries, 1):
        print(f"\n######## {n}/{len(entries)}: {entry}", flush=True)
        one = argparse.Namespace(article=entry, review=args.review, from_stage=args.from_stage,
                                 format=args.format, publisher=None, promotional=None)
        try:
            code = cmd_run(one, root)
        except Exception as exc:  # one broken article must not stop the rest
            print(f"error: {type(exc).__name__}: {exc}")
            code = exitcodes.SETUP
        results.append((entry, code, BATCH_RESULT.get(code, f"exit {code}")))

    width = max(len(e) for e, _, _ in results)
    lines = [f"Batch of {len(results)} article(s), {datetime.now().isoformat(timespec='seconds')}"
             + (" (stopped at review)" if args.review else ""), ""]
    lines += [f"  {e:<{width}}  {msg}" for e, _, msg in results]
    ok = sum(1 for _, c, _ in results if c == exitcodes.OK)
    lines += ["", f"{ok} of {len(results)} ok"]
    summary = "\n".join(lines) + "\n"
    out = root / "output" / f"batch-{datetime.now().strftime('%Y%m%d-%H%M%S')}.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(summary, encoding="utf-8")
    print("\n" + summary + f"Summary saved to {_rel(out, root)}")
    return exitcodes.OK if ok == len(results) else exitcodes.CHECK_FAILED


def main(argv: list[str] | None = None, root: Path = PROJECT_ROOT) -> int:
    _safe_console()
    args = build_parser().parse_args(argv)
    if args.command == "run":
        return cmd_run(args, root)
    if args.command == "batch":
        return cmd_batch(args, root)
    if args.command == "doctor":
        from pipeline import doctor

        return doctor.run(root)
    return exitcodes.SETUP  # unreachable: argparse requires a command
