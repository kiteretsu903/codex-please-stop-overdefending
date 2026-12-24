# UI principles

Task, repo, and compliance requirements override these defaults. They apply only to UI the task changes and never justify reworking other screens or adding retries.

- **Say only what helps users act.** Omit unrequested disclaimers (AI-accuracy warnings), reassurance, maturity badges, and confirmations on reversible actions. Flag possibly required legal copy instead of inventing it.
- **At most one recovery action.** If a failure needs the user, offer one action. Do not add buttons for steps the app performs itself, like polling or reconnecting. If the outcome of a costly or irreversible action is unknown, say so; do not offer a blind retry.
- **Block only for real prerequisites.** Disable primary actions only for missing required input, unsafe state, or an in-flight submit, never for optional steps, estimates, or background work. Read-only state blocks edits only: viewing, navigation, and existing explanations stay reachable. Keep primary action labels stable across draft states. Keep pointer and keyboard submit equivalent, respecting multiline fields and IME composition.
- **Local edits apply immediately, unless Save is explicit.** If a save fails, keep edits and mark them unsaved; do not lock controls or open conflict dialogs. Only user edits mark state dirty, not initial load or programmatic resets.
- **Show complete, readable information.** Keep stack traces, raw digests, internal IDs, and pipeline enums out of default messages. Read prices and limits from source data; never truncate lists without access to the rest.
