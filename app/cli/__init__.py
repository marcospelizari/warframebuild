"""`wfb` command line: the parser in `args`, one module per group of commands."""

from app.cli import jobs, predict, serve
from app.cli.args import parser
from app.cli.root import ROOT

__all__ = ["ROOT", "main"]


def main(argv: list[str] | None = None) -> int:
    p = parser()
    args = p.parse_args(argv)
    match args.command:
        case "serve":
            serve.serve(args, p)
        case "openapi":
            serve.openapi()
        case "refresh":
            return jobs.run_refresh(args)
        case "check":
            return jobs.run_check(args)
        case "sample":
            return jobs.run_sample(args)
        case "build-all":
            return jobs.run_build_all(args)
        case "update":
            return jobs.run_update(args)
        case "predict":
            if args.share is not None and args.bonus is None:
                p.error("--share needs --bonus")
            return predict.predict(args)
        case "fixtures":
            jobs.write_fixtures()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
