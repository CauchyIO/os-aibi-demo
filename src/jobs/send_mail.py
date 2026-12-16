"""Task send_mail: one mail from any workflow, as the estate identity, through `bookdesk.adapters.graph_mail`.

Job parameters: `--subject`, `--to` (comma-separated), `--body-path` (a workspace or volume path of
the HTML body) and the optional `--attachment-path` (sent as a file attachment under its own name). In a
job the token comes from the `mailsender` service credential; on a laptop the mail is written
under `data/out/mail/` and nothing is sent, unless `MAIL_TOKEN_SOURCE=azure` after `az login`:

    uv run python src/jobs/send_mail.py --subject "Book Desk: mail smoke" --to victor@cauchy.io \\
        --body-path data/out/reports/digest.html

`src/`, where the `bookdesk` package sits, is found from `sys.argv[0]`, since the serverless runner
defines no `__file__` (as in course-assistant's task files).
"""

import argparse
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(sys.argv[0]).resolve().parents[1]))

from bookdesk.adapters.graph_mail import Attachment, deliver


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Send one mail as the estate identity.")
    parser.add_argument("--subject", required=True)
    parser.add_argument("--to", required=True, help="comma-separated recipients")
    parser.add_argument(
        "--body-path", dest="body_path", required=True, help="the HTML body, a workspace or volume path in a job"
    )
    parser.add_argument("--attachment-path", dest="attachment_path", default="", help="a file to attach, if any")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    to = [address.strip() for address in args.to.split(",") if address.strip()]
    body = Path(args.body_path).read_text(encoding="utf-8")
    attachments: list[Attachment] | None = None
    if args.attachment_path:
        attachment = Path(args.attachment_path)
        attachments = [(attachment.name, attachment.read_bytes())]
    print(f"send_mail: {len(to)} recipient(s): {deliver(args.subject, body, to, attachments).line()}")
    return 0


if __name__ == "__main__":
    # the serverless runner reads any SystemExit, SystemExit(0) included, as a failed task (OA-078)
    code = main()
    if code:
        sys.exit(code)
