
def get_conversation_context(messages, max_messages=10):
    """
    Return recent conversation messages as formatted text.
    """
    recent_messages = messages[-max_messages:]

    context = []

    for message in recent_messages:
        role = message["role"].capitalize()
        content = message["content"]

        context.append(f"{role}: {content}")

    return "\n".join(context)
