import { validatePayload } from '../dispatch/validatePayload'
import { DEFAULT_RUNNER, findRunner } from '../runners'

// The plan of a dispatch: what the triage decided, turned into the payload and the prompt that the
// execution workflow reads. The plan is pure: it reads nothing and sends nothing, so each rule of
// the hand-off has a test. A decision that the payload validation of the execution would refuse
// never leaves this module, because the plan falls back to the default parameters first.

export type Persona =
  | 'product_manager'
  | 'engineering_manager'
  | 'software_developer'
  | 'devops'
  | 'qa'
  | 'security_engineer'

export interface Origin {
  repo: string
  number: number
  kind: 'issue' | 'pull_request'
  // Absent for a request that a label or a review request raises, which has no comment.
  comment_id?: number
}

// The path that raised the request, never the kind of work asked. A mention is the default.
export type Trigger = 'mention' | 'review' | 'summary'

// The fields of a decision of jahia-ai-triage that the dispatch reads.
export interface Decision {
  outcome: 'decision' | 'fallback' | 'refused'
  origin: Origin
  persona: Persona | null
  // A flavour name of the runner list: the plan refuses one the triage may not pick.
  runner: string
  timeout_minutes: number
  execution_repo: string
  // How demanding the task is. The payload carries it alone: the execution workflow resolves
  // the model from it, per harness, where the model names mean something.
  model_complexity: 'simple' | 'standard' | 'complex'
  prompt_brief: string
  reason: string
  fallback_reason: string | null
  refusal_reason?: string | null
}

export interface PlanInput {
  // Null when the triage could not run at all: the plan then holds the default parameters.
  decision: Decision | null
  trigger: Trigger
  origin: Origin
  request: { author: string; body: string }
  guardRunId: number
  sessionIndex: number
  // The timeout of the guard: the stale-lock rule reclaims a lock older than it plus a margin, so a
  // dispatched session may not run longer than this.
  timeoutJobMinutes: number
  // The complexity of the fallback path today, which a fallback keeps.
  defaultComplexity: 'simple' | 'standard' | 'complex'
  cortexRef: string
  owner: string
  serverUrl: string
}

export interface DispatchPlan {
  payload: Record<string, unknown>
  prompt: string
  // decision: the triage chose. fallback: the triage declined or failed. default: no usable
  // decision reached the plan.
  source: 'decision' | 'fallback' | 'default'
  // Why the plan is not the decision, when it is not.
  note: string
}

const PERSONA_LABEL: Record<Persona, string> = {
  product_manager: 'Product Manager',
  engineering_manager: 'Engineering Manager',
  software_developer: 'Software Developer',
  devops: 'DevOps',
  qa: 'QA',
  security_engineer: 'Security Engineer',
}

// The dispatch ceiling of GitHub is 65 KB for all the inputs, so the request is cut well below it.
const MAX_REQUEST_CHARACTERS = 30000

const MIN_TIMEOUT_MINUTES = 6
const MAX_TIMEOUT_MINUTES = 360

const clamp = (value: number, low: number, high: number): number =>
  Math.min(Math.max(value, low), high)

const requestBlock = (input: PlanInput): string => {
  const { author, body } = input.request
  const cut =
    body.length > MAX_REQUEST_CHARACTERS
      ? `${body.slice(0, MAX_REQUEST_CHARACTERS)}\n\n[the request was cut here]`
      : body
  const comment =
    input.origin.comment_id === undefined ? '' : `, comment ${String(input.origin.comment_id)}`
  return `The request, verbatim (${author}${comment}):\n\n${cut}`
}

const buildPayload = (
  input: PlanInput,
  parameters: { runner: string; timeoutMinutes: number; modelComplexity: string },
): Record<string, unknown> => ({
  version: 2,
  trigger: input.trigger,
  runner: parameters.runner,
  timeout_minutes: clamp(
    Math.min(parameters.timeoutMinutes, input.timeoutJobMinutes),
    MIN_TIMEOUT_MINUTES,
    MAX_TIMEOUT_MINUTES,
  ),
  model_complexity: parameters.modelComplexity,
  origin: {
    repository: input.origin.repo,
    number: input.origin.number,
    target: input.origin.kind,
  },
  session_index: input.sessionIndex,
  guard_run_id: input.guardRunId,
  cortex_ref: input.cortexRef,
})

const refusal = (
  input: PlanInput,
  payload: Record<string, unknown>,
  prompt: string,
): string | null => {
  try {
    validatePayload({
      payload: JSON.stringify(payload),
      prompt,
      owner: input.owner,
      serverUrl: input.serverUrl,
    })
    return null
  } catch (error) {
    return error instanceof Error ? error.message : String(error)
  }
}

// Today's parameters and the request, verbatim: what the inline agent would have run.
const defaultPlan = (
  input: PlanInput,
  source: 'fallback' | 'default',
  note: string,
): DispatchPlan => {
  const payload = buildPayload(input, {
    runner: DEFAULT_RUNNER,
    timeoutMinutes: input.timeoutJobMinutes,
    modelComplexity: input.defaultComplexity,
  })
  const prompt = requestBlock(input)
  const refused = refusal(input, payload, prompt)
  if (refused !== null)
    throw new Error(`the default parameters fail the payload validation: ${refused}`)
  return { payload, prompt, source, note }
}

export const planDispatch = (input: PlanInput): DispatchPlan => {
  const { decision } = input
  if (decision === null) return defaultPlan(input, 'default', 'the triage returned nothing usable')
  // The caller answers a refusal before it plans, so one that reaches the plan is a defect: the
  // throw lands in the caller's catch, nothing dispatches, and the inline path stays gated.
  if (decision.outcome === 'refused') throw new Error('a refusal must not reach the plan')
  if (decision.outcome === 'fallback') {
    return defaultPlan(
      input,
      'fallback',
      `the triage fell back: ${decision.fallback_reason ?? 'no reason'}`,
    )
  }

  if (findRunner(decision.runner)?.agentSelectable !== true) {
    return defaultPlan(
      input,
      'fallback',
      `the decision names the runner ${JSON.stringify(decision.runner)}, which the triage may not pick`,
    )
  }
  const payload = buildPayload(input, {
    runner: decision.runner,
    timeoutMinutes: decision.timeout_minutes,
    modelComplexity: decision.model_complexity,
  })
  const persona =
    decision.persona === null
      ? ''
      : `Persona hint: ${PERSONA_LABEL[decision.persona]}. It is a hint: read the whole thread, and take another profile if the request needs it.\n\n`
  const prompt = `${persona}Brief: ${decision.prompt_brief}\n\n${requestBlock(input)}`

  const refused = refusal(input, payload, prompt)
  if (refused !== null) {
    return defaultPlan(input, 'fallback', `the decision fails the payload validation: ${refused}`)
  }
  return { payload, prompt, source: 'decision', note: '' }
}
