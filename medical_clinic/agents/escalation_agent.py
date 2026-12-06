
def escalation_agent(text, conversation_context=""):

    answer = f"""
EMERGENCY ALERT

PREVIOUS CONVERSATION:
{conversation_context}

Your message may indicate a medical emergency.

Please contact your local emergency services immediately
if you may be in immediate danger.

In Romania and across the EU, call 112 for emergencies.

Do not wait for an online assistant response.

Your message:
{text}

A clinic staff member should be notified as soon as possible.
"""
    return {
        "status": "answered",
        "answer": answer,
        "sources": ["emergency_protocol"],
    }
