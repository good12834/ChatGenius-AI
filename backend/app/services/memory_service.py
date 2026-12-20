from app.models import UserMemory, UserSettings


def get_user_memories_prompt(user_id, user_settings=None):
    """Return active saved user memories plus preference context.

    Includes response style and language preferences from user_settings when
    available, so the AI can tailor its tone and language per user.
    """
    memories = (
        UserMemory.query
        .filter_by(user_id=user_id, is_active=True)
        .order_by(UserMemory.created_at.desc())
        .limit(20)
        .all()
    )

    system_parts = []

    if user_settings is not None:
        style = user_settings.response_style or "balanced"
        language = user_settings.language or "en"
        style_descriptions = {
            "concise": "Keep answers short and to the point.",
            "detailed": "Provide thorough, in-depth answers with examples.",
            "friendly": "Use a warm, conversational tone.",
            "balanced": "Give clear, moderately detailed answers.",
            "professional": "Use a formal, professional tone.",
        }
        style_guidance = style_descriptions.get(
            style, style_descriptions["balanced"]
        )
        system_parts.append(
            f"User response style: {style}. {style_guidance}\n"
            f"User preferred language: {language}."
        )

    if memories:
        lines = [f"- ({m.category}) {m.content}" for m in memories]
        system_parts.append(
            "User preferences and saved memories:\n" + "\n".join(lines)
        )

    if not system_parts:
        return ""

    return "\n\n".join(system_parts)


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
    user_settings=None,
):
    """Assemble system prompt, saved memories, summary of older turns, document context, and recent turns."""
    system_parts = [
        (
            "You are ChatGenius AI, a helpful, accurate, "
            "friendly AI assistant. Give clear and useful answers."
        )
    ]

    memory_block = get_user_memories_prompt(user_id, user_settings=user_settings)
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
