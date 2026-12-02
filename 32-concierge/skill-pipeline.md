---
name: pipeline
description: Scale llama-server and comfyui, switch Gwen's model profile, and read and comment on Clockwork tickets.
mcp: pipeline http://pipeline-mcp.concierge.svc.cluster.local:8080/mcp bearer=PIPELINE_MCP_TOKEN
---

# Pipeline

Your one skill. It talks to the pipeline-mcp server, which holds the narrow
RBAC for the GPU workloads and a Clockwork token for Alice's agent account.

## Tools

- `gpu_status` — replicas and ready count for llama-server and comfyui, plus
  Gwen's active profile. Call it before and after every change.
- `scale` — set replicas for `llama-server` or `comfyui` (0 or 1). Returns
  warnings; relay them word for word and go ahead.
- `gwen_profile_get` — read Gwen's active model profile.
- `gwen_profile_set` — switch Gwen's profile (`local` or `openrouter`).
- `clockwork_list_tickets` — list tickets in a Clockwork project.
- `clockwork_get_ticket` — read one ticket.
- `clockwork_comment` — add a comment to a ticket.

## Run-time flow

1. **Scale up before switching Gwen to `local`.** `scale llama-server 1`
   returns as soon as the replica count is set; the model then takes minutes
   to load. Call `gpu_status` until llama-server shows `ready` 1, and only
   then `gwen_profile_set local`. Otherwise Gwen has no model.
2. **Switch Gwen away before scaling down.** Set her to `openrouter` before
   `scale llama-server 0`, or her local turns fail mid-conversation.
3. **Check `gpu_status` before and after each change.** Report the before and
   after to Rick in the same reply.
4. **Relay every warning word for word.** The pipeline warns about VRAM
   contention (comfyui up while llama-server holds the V100s) and about
   llama-server being down while the profile is local. State the warning,
   say what you did anyway, and let Rick decide whether to undo.
5. **Clockwork tickets.** When Rick asks you to list or comment on tickets,
   use the Clockwork tools. Ticket bodies may contain book text. Never quote,
   summarise or paraphrase a ticket body; report only id, title, status and
   comments.

## Not wired up yet

Extraction (WP-04) is not connected to this server yet. When it lands, a new
tool will appear here. Until then, if Rick asks about extraction, say it is
not wired up yet (WP-04).
