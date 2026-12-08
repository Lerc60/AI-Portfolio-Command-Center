# Copilot Studio

Documentation for Microsoft Copilot Studio agents that complement the Command Center.

## Suggested structure
- `agents/` - one page per Copilot agent: purpose, topics, knowledge sources, actions
- `topics/` - trigger phrases and conversation flows
- `connectors.md` - how Copilot calls back into local tools (e.g. via Power Automate + on-premises data gateway)

Set `COPILOT_STUDIO_BOT_ENDPOINT` in `.env` when an integration is added.
