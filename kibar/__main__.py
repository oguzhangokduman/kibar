"""Read-only check of the default input probe; no driver or configuration needed."""
import argparse
import json

from .input_arbiter import wait_for_user_gap


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m kibar")
    parser.add_argument("--check", required=True, action="store_true",
                        help="Look for a 120 ms input gap for up to one second without clicking.")
    parser.add_argument("--ignore-media-keys", action="store_true",
                        help="Exclude volume and playback keys for this check only.")
    args = parser.parse_args()
    result = wait_for_user_gap(max_wait_s=1.0, ignore_media_keys=args.ignore_media_keys)
    code = 2 if result.get("probe_error") else int(result["timed_out"])
    print(json.dumps({"status": ("gap", "busy", "unavailable")[code], "waited_ms": result["waited_ms"]}))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
