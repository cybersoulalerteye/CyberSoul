"""List or append detector metadata without storing model weights in Git."""

import argparse
import json

from app.services.model_registry import ModelRegistry


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="List registered model versions")
    register = commands.add_parser("register", help="Append a model version")
    register.add_argument("--id", required=True, dest="model_id")
    register.add_argument("--path", required=True, help="Model under ml/models")
    register.add_argument("--format", required=True, dest="model_format",
                          choices=("onnx", "pt", "openvino"))
    register.add_argument("--source", required=True, help="Training/pretraining source")
    register.add_argument("--eval-report", required=True, help="Completed local evaluation JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    registry = ModelRegistry()
    try:
        if args.command == "list":
            result = {"models": registry.entries()}
        else:
            result = registry.register(
                model_id=args.model_id, path_value=args.path,
                model_format=args.model_format, source=args.source,
                eval_report=args.eval_report,
            )
    except (OSError, ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from exc
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
