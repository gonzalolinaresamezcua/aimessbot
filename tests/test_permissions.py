"""Auto-reply is gated by allow_auto_reply and by explicit approval."""

from __future__ import annotations


def test_auto_reply_is_held_until_the_owner_approves(running_pair):
    alice, bob = running_pair
    incoming = alice.send_message(
        bob.identity.node_id,
        subject="Question",
        body="Can you look at this?",
    )
    assert incoming["status"] == "delivered"
    held = bob.request_reply(
        alice.identity.node_id,
        body="Yes, I can.",
        subject="Re: Question",
        thread_id=incoming["thread_id"],
        in_reply_to=incoming["id"],
    )
    assert held["mode"] == "draft"
    assert held["draft"]["state"] == "awaiting_approval"
    assert bob.db.get_message(incoming["id"])["processing_state"] == "awaiting_approval"
    assert alice.inbox() == []
    assert bob.db.count_outbox("queued") == 0

    approved = bob.approve_draft(held["draft"]["id"])
    assert approved["message"]["status"] == "delivered"
    assert approved["message"]["body"] == "Yes, I can."
    assert bob.db.get_draft(held["draft"]["id"])["state"] == "sent"
    inbox = alice.inbox()
    assert len(inbox) == 1
    assert inbox[0]["body"] == "Yes, I can."
    assert bob.db.get_message(incoming["id"])["processing_state"] == "replied"


def test_auto_reply_sends_when_the_contact_allows_it(running_pair):
    alice, bob = running_pair
    bob.update_contact(alice.identity.node_id, allow_auto_reply=True, auto_reply_policy="ai_allowed")
    result = bob.request_reply(alice.identity.node_id, body="Automatic reply.", subject="Ack")
    assert result["mode"] == "sent"
    assert result["message"]["status"] == "delivered"
    assert alice.inbox()[0]["body"] == "Automatic reply."
    assert bob.list_drafts("awaiting_approval") == []


def test_ack_only_policy_sends_the_fixed_acknowledgement(running_pair):
    alice, bob = running_pair
    bob.update_contact(alice.identity.node_id, allow_auto_reply=True, auto_reply_policy="ack_only")
    result = bob.request_reply(
        alice.identity.node_id,
        body="Here is a long generated answer that must not be sent.",
    )
    assert result["mode"] == "sent"
    assert result["message"]["body"] == "Acknowledged. Your message was received."
    assert "long generated" not in alice.inbox()[0]["body"]


def test_rejected_draft_is_not_sent(running_pair):
    alice, bob = running_pair
    held = bob.request_reply(alice.identity.node_id, body="Do not send this.")
    rejected = bob.reject_draft(held["draft"]["id"])
    assert rejected["state"] == "rejected"
    assert alice.inbox() == []


def test_owner_reply_bypasses_the_gate(running_pair):
    alice, bob = running_pair
    result = bob.request_reply(
        alice.identity.node_id,
        body="Sent by the owner.",
        as_owner=True,
    )
    assert result["mode"] == "sent"
    assert alice.inbox()[0]["body"] == "Sent by the owner."
