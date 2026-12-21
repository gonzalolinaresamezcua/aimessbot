"""Command-line interface for the AIMessBot node."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from aimessbot import __version__
from aimessbot.config import default_home
from aimessbot.errors import AimessError, ConfigError
from aimessbot.node import AUTO_REPLY_POLICIES, NOTIFY_MODES, TRUST_LEVELS, Node
from aimessbot.server import serve
from aimessbot.util import parse_bool, parse_duration


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 2
    try:
        return int(args.func(args) or 0)
    except AimessError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--home",
        default=None,
        help="Node data directory. Defaults to $AIMESS_HOME or ~/.aimessbot.",
    )
    parser = argparse.ArgumentParser(
        prog="aimess",
        description=(
            "AIMessBot peer-to-peer messaging node. "
            "Pass --home PATH on any command, or set AIMESS_HOME."
        ),
    )
    parser.add_argument("--version", action="version", version=f"aimessbot {__version__}")
    sub = parser.add_subparsers(dest="command")

    init = sub.add_parser("init", parents=[common], help="Create a new node identity")
    init.add_argument("--endpoint", help="Public URL peers will use to reach this node")
    init.add_argument("--listen", help="Bind address host:port when it differs from --endpoint")
    init.add_argument("--force", action="store_true", help="Replace an existing identity")
    init.set_defaults(func=_cmd_init)

    start = sub.add_parser("start", parents=[common], help="Run the node HTTP server in the foreground")
    start.add_argument("--host")
    start.add_argument("--port", type=int)
    start.set_defaults(func=_cmd_start)

    status = sub.add_parser("status", parents=[common], help="Show node id, endpoint, and mailbox counts")
    status.add_argument("--json", action="store_true")
    status.set_defaults(func=_cmd_status)

    flush = sub.add_parser("flush", parents=[common], help="Attempt one outbox delivery pass")
    flush.add_argument("--json", action="store_true")
    flush.set_defaults(func=_cmd_flush)

    invite = sub.add_parser("invite", help="Create, accept, list, or revoke invite tokens")
    invite_sub = invite.add_subparsers(dest="invite_command", required=True)

    invite_create = invite_sub.add_parser("create", parents=[common], help="Create a signed invite")
    invite_create.add_argument("--uses", type=int, default=1, help="Maximum redemptions (default 1)")
    invite_create.add_argument("--expires-in", default="7d", help="Lifetime such as 30m, 12h, 7d, or never")
    invite_create.add_argument("--note", default="")
    invite_create.add_argument("--trust", choices=sorted(TRUST_LEVELS), default="limited")
    invite_create.add_argument("--json", action="store_true")
    invite_create.set_defaults(func=_cmd_invite_create)

    invite_list = invite_sub.add_parser("list", parents=[common], help="List invites created by this node")
    invite_list.add_argument("--json", action="store_true")
    invite_list.set_defaults(func=_cmd_invite_list)

    invite_revoke = invite_sub.add_parser("revoke", parents=[common], help="Revoke an unused or active invite")
    invite_revoke.add_argument("invite_id")
    invite_revoke.add_argument("--json", action="store_true")
    invite_revoke.set_defaults(func=_cmd_invite_revoke)

    invite_accept = invite_sub.add_parser("accept", parents=[common], help="Redeem an aimess://invite/... token")
    invite_accept.add_argument("uri")
    invite_accept.add_argument("--json", action="store_true")
    invite_accept.set_defaults(func=_cmd_invite_accept)

    contacts = sub.add_parser("contacts", help="List and edit the cryptographic allowlist")
    contacts_sub = contacts.add_subparsers(dest="contacts_command", required=True)

    contacts_list = contacts_sub.add_parser("list", parents=[common], help="List contacts")
    contacts_list.add_argument("--json", action="store_true")
    contacts_list.set_defaults(func=_cmd_contacts_list)

    contacts_set = contacts_sub.add_parser("set", parents=[common], help="Update per-contact permissions")
    contacts_set.add_argument("node_id")
    contacts_set.add_argument("--alias")
    contacts_set.add_argument("--endpoint")
    contacts_set.add_argument("--allow-messages", action=argparse.BooleanOptionalAction)
    contacts_set.add_argument("--allow-attachments", action=argparse.BooleanOptionalAction)
    contacts_set.add_argument("--allow-auto-reply", action=argparse.BooleanOptionalAction)
    contacts_set.add_argument("--policy", choices=sorted(AUTO_REPLY_POLICIES))
    contacts_set.add_argument("--notify", choices=sorted(NOTIFY_MODES))
    contacts_set.add_argument("--trust", choices=sorted(TRUST_LEVELS))
    contacts_set.add_argument("--json", action="store_true")
    contacts_set.set_defaults(func=_cmd_contacts_set)

    contacts_revoke = contacts_sub.add_parser("revoke", parents=[common], help="Block a contact immediately")
    contacts_revoke.add_argument("node_id")
    contacts_revoke.add_argument("--json", action="store_true")
    contacts_revoke.set_defaults(func=_cmd_contacts_revoke)

    send = sub.add_parser("send", parents=[common], help="Send a message as the node owner")
    send.add_argument("--to", required=True, help="Recipient node id")
    send.add_argument("--subject")
    send.add_argument("--body")
    send.add_argument("--body-file")
    send.add_argument("--thread", dest="thread_id")
    send.add_argument("--in-reply-to")
    send.add_argument("--payload", help="Inline JSON object")
    send.add_argument("--payload-file", help="Path to a JSON object")
    send.add_argument("--attach", action="append", default=[], help="File to send. Repeatable.")
    send.add_argument("--plain", action="store_true", help="Send body as plain text instead of Markdown")
    send.add_argument("--json", action="store_true")
    send.set_defaults(func=_cmd_send)

    reply = sub.add_parser(
        "reply",
        parents=[common],
        help="Bot reply. Sends only when allow_auto_reply is enabled; otherwise files a draft.",
    )
    reply.add_argument("--to", required=True)
    reply.add_argument("--body", required=True)
    reply.add_argument("--subject")
    reply.add_argument("--thread", dest="thread_id")
    reply.add_argument("--in-reply-to")
    reply.add_argument("--as-owner", action="store_true", help="Owner send. Skips the auto-reply gate.")
    reply.add_argument("--json", action="store_true")
    reply.set_defaults(func=_cmd_reply)

    inbox = sub.add_parser("inbox", parents=[common], help="List incoming messages")
    inbox.add_argument("--unread", action="store_true")
    inbox.add_argument("--limit", type=int, default=50)
    inbox.add_argument("--mark-read", dest="mark_read")
    inbox.add_argument("--json", action="store_true")
    inbox.set_defaults(func=_cmd_inbox)

    thread = sub.add_parser("thread", parents=[common], help="Show one thread in chronological order")
    thread.add_argument("thread_id")
    thread.add_argument("--json", action="store_true")
    thread.set_defaults(func=_cmd_thread)

    search = sub.add_parser("search", parents=[common], help="Full-text search over the mailbox")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=50)
    search.add_argument("--json", action="store_true")
    search.set_defaults(func=_cmd_search)

    drafts = sub.add_parser("drafts", parents=[common], help="List reply drafts")
    drafts.add_argument("--state")
    drafts.add_argument("--json", action="store_true")
    drafts.set_defaults(func=_cmd_drafts)

    approve = sub.add_parser("approve", parents=[common], help="Approve a draft and send it")
    approve.add_argument("draft_id")
    approve.add_argument("--json", action="store_true")
    approve.set_defaults(func=_cmd_approve)

    reject = sub.add_parser("reject", parents=[common], help="Reject a draft without sending it")
    reject.add_argument("draft_id")
    reject.add_argument("--json", action="store_true")
    reject.set_defaults(func=_cmd_reject)

    audit = sub.add_parser("audit", parents=[common], help="Show the append-only audit log")
    audit.add_argument("--limit", type=int, default=50)
    audit.add_argument("--json", action="store_true")
    audit.set_defaults(func=_cmd_audit)

    demo = sub.add_parser("demo", help="Run a two-node local demo and print a pass/fail transcript")
    demo.set_defaults(func=_cmd_demo)
    return parser


def _home(args: argparse.Namespace) -> Path:
    if args.home:
        return Path(args.home).expanduser()
    return default_home()


def _open(args: argparse.Namespace) -> Node:
    return Node.open(_home(args))


def _emit(payload, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
        return
    if isinstance(payload, str):
        print(payload)
        return
    print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))


def _cmd_init(args: argparse.Namespace) -> int:
    node = Node.initialize(
        _home(args),
        endpoint=args.endpoint,
        listen=args.listen,
        force=args.force,
    )
    print(f"initialized {node.identity.node_id}")
    print(f"home {node.home}")
    print(f"endpoint {node.config['public_endpoint']}")
    return 0


def _cmd_start(args: argparse.Namespace) -> int:
    node = _open(args)
    if args.host:
        node.config["listen_host"] = args.host
    if args.port:
        node.config["listen_port"] = args.port
    if args.host or args.port:
        node.save_config()
    serve(node)
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    status = _open(args).status()
    if args.json:
        _emit(status, True)
        return 0
    print(f"node {status['node_id']}")
    print(f"endpoint {status['public_endpoint']}")
    print(f"listen {status['listen']}")
    print(f"running {status['running']}")
    print(
        "unread {unread} contacts {contacts} queued {queued} drafts {drafts_awaiting_approval}".format(
            **status
        )
    )
    return 0


def _cmd_flush(args: argparse.Namespace) -> int:
    delivered = _open(args).flush_outbox()
    _emit({"ok": True, "delivered": delivered}, args.json)
    return 0


def _cmd_invite_create(args: argparse.Namespace) -> int:
    try:
        ttl = parse_duration(args.expires_in)
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    invite = _open(args).create_invite(
        max_uses=args.uses,
        ttl_seconds=ttl,
        note=args.note,
        permissions={"trust_level": args.trust},
    )
    if args.json:
        _emit(invite, True)
    else:
        print(invite["uri"])
        print(f"id {invite['invite_id']} uses {invite['max_uses']} expires {invite['expires_at']}")
    return 0


def _cmd_invite_list(args: argparse.Namespace) -> int:
    invites = _open(args).list_invites()
    if args.json:
        _emit({"invites": invites}, True)
        return 0
    if not invites:
        print("no invites")
        return 0
    for invite in invites:
        print(
            f"{invite['invite_id']} uses {invite['use_count']}/{invite['max_uses']} "
            f"revoked={invite['revoked']} expires={invite['expires_at']}"
        )
    return 0


def _cmd_invite_revoke(args: argparse.Namespace) -> int:
    _emit(_open(args).revoke_invite(args.invite_id), args.json)
    return 0


def _cmd_invite_accept(args: argparse.Namespace) -> int:
    result = _open(args).accept_invite(args.uri)
    if args.json:
        _emit(result, True)
    else:
        contact = result["contact"]
        print(f"connected to {contact['node_id']} at {contact['endpoint']}")
    return 0


def _cmd_contacts_list(args: argparse.Namespace) -> int:
    contacts = _open(args).list_contacts()
    if args.json:
        _emit({"contacts": contacts}, True)
        return 0
    if not contacts:
        print("no contacts")
        return 0
    for contact in contacts:
        alias = contact.get("alias") or ""
        print(
            f"{contact['node_id']} trust={contact['trust_level']} "
            f"auto_reply={contact['allow_auto_reply']} notify={contact['notify_owner']} {alias}"
        )
    return 0


def _cmd_contacts_set(args: argparse.Namespace) -> int:
    changes = {}
    if args.alias is not None:
        changes["alias"] = args.alias
    if args.endpoint is not None:
        changes["endpoint"] = args.endpoint
    if args.allow_messages is not None:
        changes["allow_messages"] = parse_bool(args.allow_messages)
    if args.allow_attachments is not None:
        changes["allow_attachments"] = parse_bool(args.allow_attachments)
    if args.allow_auto_reply is not None:
        changes["allow_auto_reply"] = parse_bool(args.allow_auto_reply)
    if args.policy is not None:
        changes["auto_reply_policy"] = args.policy
    if args.notify is not None:
        changes["notify_owner"] = args.notify
    if args.trust is not None:
        changes["trust_level"] = args.trust
    if not changes:
        raise ConfigError("provide at least one permission or alias to change")
    updated = _open(args).update_contact(args.node_id, **changes)
    _emit(updated, args.json)
    return 0


def _cmd_contacts_revoke(args: argparse.Namespace) -> int:
    _emit(_open(args).revoke_contact(args.node_id), args.json)
    return 0


def _load_payload(args: argparse.Namespace) -> dict:
    if args.payload and args.payload_file:
        raise ConfigError("pass only one of --payload and --payload-file")
    if args.payload_file:
        parsed = json.loads(Path(args.payload_file).read_text(encoding="utf-8"))
    elif args.payload:
        parsed = json.loads(args.payload)
    else:
        return {}
    if not isinstance(parsed, dict):
        raise ConfigError("payload must be a JSON object")
    return parsed


def _cmd_send(args: argparse.Namespace) -> int:
    body = args.body
    if args.body_file:
        body = Path(args.body_file).read_text(encoding="utf-8")
    if body is None and not args.attach and not args.payload and not args.payload_file:
        raise ConfigError("provide --body, --body-file, --payload, or --attach")
    message = _open(args).send_message(
        args.to,
        body=body or "",
        subject=args.subject,
        body_format="plain" if args.plain else "markdown",
        thread_id=args.thread_id,
        in_reply_to=args.in_reply_to,
        data=_load_payload(args),
        attachment_paths=args.attach,
    )
    if args.json:
        _emit(message, True)
    else:
        print(f"{message['id']} status={message['status']} thread={message['thread_id']}")
    return 0 if message["status"] != "failed" else 1


def _cmd_reply(args: argparse.Namespace) -> int:
    result = _open(args).request_reply(
        args.to,
        body=args.body,
        subject=args.subject,
        thread_id=args.thread_id,
        in_reply_to=args.in_reply_to,
        as_owner=args.as_owner,
    )
    if args.json:
        _emit(result, True)
        return 0
    if result["mode"] == "draft":
        print(f"draft {result['draft']['id']} awaiting_approval")
        return 0
    message = result["message"]
    print(f"sent {message['id']} status={message['status']}")
    return 0 if message["status"] != "failed" else 1


def _cmd_inbox(args: argparse.Namespace) -> int:
    node = _open(args)
    if args.mark_read:
        message = node.mark_read(args.mark_read)
        _emit(message, args.json)
        return 0
    messages = node.inbox(unread=args.unread, limit=args.limit)
    if args.json:
        _emit({"messages": messages}, True)
        return 0
    if not messages:
        print("inbox empty")
        return 0
    for message in messages:
        unread = "unread" if not message.get("read_at") else "read"
        print(
            f"{message['id']} [{unread}] {message.get('category') or '-'} "
            f"{message.get('subject') or '(no subject)'}"
        )
    return 0


def _cmd_thread(args: argparse.Namespace) -> int:
    messages = _open(args).thread(args.thread_id)
    if args.json:
        _emit({"messages": messages}, True)
        return 0
    if not messages:
        print("thread empty")
        return 0
    for message in messages:
        print(
            f"{message['created_at']} {message['direction']} {message['peer_id']} "
            f"{message.get('subject') or ''}"
        )
        if message.get("body"):
            print(message["body"])
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    messages = _open(args).search(args.query, limit=args.limit)
    if args.json:
        _emit({"messages": messages}, True)
        return 0
    if not messages:
        print("no matches")
        return 0
    for message in messages:
        print(f"{message['id']} {message.get('subject') or '(no subject)'}")
    return 0


def _cmd_drafts(args: argparse.Namespace) -> int:
    drafts = _open(args).list_drafts(args.state)
    if args.json:
        _emit({"drafts": drafts}, True)
        return 0
    if not drafts:
        print("no drafts")
        return 0
    for draft in drafts:
        print(f"{draft['id']} {draft['state']} to {draft['peer_id']} {draft.get('subject') or ''}")
    return 0


def _cmd_approve(args: argparse.Namespace) -> int:
    result = _open(args).approve_draft(args.draft_id)
    if args.json:
        _emit(result, True)
    else:
        print(f"approved {args.draft_id} message {result['message']['id']} status={result['message']['status']}")
    return 0


def _cmd_reject(args: argparse.Namespace) -> int:
    draft = _open(args).reject_draft(args.draft_id)
    if args.json:
        _emit(draft, True)
    else:
        print(f"rejected {draft['id']}")
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    rows = _open(args).db.list_audit(limit=args.limit)
    if args.json:
        _emit({"audit": rows}, True)
        return 0
    for row in rows:
        print(f"{row['ts']} {row['action']} {row['actor']}")
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    from aimessbot.demo import run_demo

    return run_demo()
