from app.models import UserMemory


def get_user_memories_prompt(user_id):
    """Return active saved user memories formatted as system context."""
    memories = (
        UserMemory.query
        .filter_by(user_id=user_id, is_active=True)
        .order_by(UserMemory.created_at.desc())
        .limit(20)
        .all()
    )

    if not memories:
        return ""

    lines = [f"- ({m.category}) {m.content}" for m in memories]
    return "User preferences and saved memories:\n" + "\n".join(lines)


def summarize_older_messages(older_messages, max_chars=1800):
    """Condense older conversation turns into a compact context summary."""
    if not older_messages:
        return ""

    lines = []
    total = 0
    for msg in older_messages:
        if msg.role not in ("user", "assistant"):
            continue
        snippet = " ".join(msg.content.split())
        if len(snippet) > 220:
            snippet = snippet[:217] + "..."
        line = f"{msg.role.capitalize()}: {snippet}"
        if total + len(line) > max_chars:
            lines.append("... (earlier messages omitted)")
            break
        lines.append(line)
        total += len(line) + 1

    if not lines:
        return ""

    return "Summary of earlier messages in this conversation:\n" + "\n".join(lines)


def build_context_messages(
    all_messages,
    user_id,
    document_context="",
    recent_limit=14,
):
    """Assemble system prompt, saved memories, summary of older turns, document context, and recent turns."""
    system_parts = [
        (
            "You are ChatGenius AI, a helpful, accurate, "
            "friendly AI assistant. Give clear and useful answers."
        )
    ]

    memory_block = get_user_memories_prompt(user_id)
    if memory_block:
        system_parts.append(memory_block)

    if len(all_messages) > recent_limit:
        older = all_messages[:-recent_limit]
        recent = all_messages[-recent_limit:]
        summary_block = summarize_older_messages(older)
        if summary_block:
            system_parts.append(summary_block)
    else:
        recent = all_messages

    if document_context:
        system_parts.append(document_context)

    formatted = [
        {
            "role": "system",
            "content": "\n\n".join(system_parts),
        }
    ]

    formatted.extend([
        {
            "role": message.role,
            "content": message.content,
        }
        for message in recent
        if message.role in ("user", "assistant")
    ])

    return formatted
