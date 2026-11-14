"""Server-owned provenance; extracted quotes must occur in the user's feedback."""


def capture(lesson, feedback, conversation_id, message_id):
    quote = lesson.pop("evidenceQuote", "")
    kind = lesson.pop("evidenceKind", "inferred")
    verified = isinstance(quote, str) and bool(quote.strip()) and quote in feedback
    return {"conversationId": conversation_id, "messageId": message_id,
            "source": "user_feedback", "feedback": feedback,
            "quote": quote if verified else feedback,
            "kind": kind if verified and kind in ("explicit", "inferred") else "inferred",
            "quoteVerified": True}
