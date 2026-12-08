# Power Platform / Power Automate

Document each flow with:

| Field | Description |
|---|---|
| Name | Flow display name |
| Trigger | e.g. scheduled, HTTP request, SharePoint item created |
| Actions | Ordered list of steps |
| Connectors | Standard/premium connectors used |
| Command Center hook | Endpoint, webhook or file drop it interacts with |

Set `POWER_AUTOMATE_WEBHOOK_URL` in `.env` to let the app trigger a flow.
`modules/workflow_engine` can mirror flow logic locally for testing.
