"""Start one MCP worker or authorize one profile locally. Never print tokens."""
from __future__ import annotations

import argparse
import getpass
import os
import sys
import webbrowser


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--profile", required=True)
    p.add_argument("--data-root")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--login", action="store_true")
    mode.add_argument("--logout", action="store_true")
    args = p.parse_args()
    os.environ["COLAB_MONITOR_PROFILE"] = args.profile
    from account_profile import configure_profile, process_lock
    from filelock import Timeout
    try:
        if not (args.login or args.logout):
            from server import main as serve
            serve(["--data-dir", args.data_root] if args.data_root else [])
            return 0
        path = configure_profile(args.data_root)
        with process_lock(path):
            from auth_adapter import begin_oauth_flow, complete_oauth_flow, sign_out, load_credentials_silent, get_user_email
            if args.logout:
                if input(f"Sign out profile {args.profile}? Type YES: ") != "YES":
                    return 1
                sign_out()
                print("Signed out; the profile remains bound to the original account.")
                return 0
            url = begin_oauth_flow()
            print(f"Authorize profile {args.profile} in your browser. Do not share the code in chat.\n{url}")
            webbrowser.open(url)
            code = getpass.getpass("Google authorization code: ")
            complete_oauth_flow(code)
            creds, error = load_credentials_silent()
            if creds is None:
                raise RuntimeError(error or "Authorization not saved")
            print(f"Authorized {args.profile}: {get_user_email(creds) or '(email unavailable)'}")
            return 0
    except Timeout:
        print("This profile is already in use. Close its MCP host first.", file=sys.stderr)
        return 2
    except (ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception:
        print("Profile operation failed. Check the OS credential manager and network.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
