import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import * as core from '@actions/core'
import * as github from '@actions/github'
import { buildContext, readEvent } from './context'
import { dispatchWorkflow } from './dispatch'
import { followTranscript } from './followTranscript'
import type { DispatchPlan, Trigger } from './plan'
import { planDispatch } from './plan'
import { runDecide } from './runDecide'
import { runVibeTriage } from './vibeTriage'

// triage-dispatch entry point: the guard admitted a session, and this step decides how it runs and
// starts it as a dispatched workflow. It never fails the job. Whatever goes wrong, the output
// `dispatched` stays false, and the inline agent job of the workflow runs the session on today's
// parameters, so a wrong or failed triage costs no more than the path it replaces.
//
// The one thing that must not happen is two sessions. So `dispatched` is set the moment the
// dispatch call succeeds, before anything that can still fail, such as the summary.

const summarize = async (plan: DispatchPlan, facts: Record<string, string>): Promise<void> => {
  await core.summary
    .addRaw(
      [
        '### AI agent triage',
        '',
        '| Parameter | Value |',
        '| -- | -- |',
        ...Object.entries(facts).map(([key, value]) => `| ${key} | ${value} |`),
        `| prompt length | ${String(plan.prompt.length)} characters |`,
        '',
      ].join('\n'),
    )
    .write()
}

const readTrigger = (): Trigger => {
  const value = core.getInput('trigger') || 'mention'
  if (value !== 'mention' && value !== 'review' && value !== 'summary') {
    throw new Error(`trigger must be mention, review or summary, got ${JSON.stringify(value)}`)
  }
  return value
}

type Complexity = 'simple' | 'medium' | 'complex'

const readComplexity = (): Complexity => {
  const value = core.getInput('model_complexity') || 'complex'
  if (value !== 'simple' && value !== 'medium' && value !== 'complex') {
    throw new Error(
      `model_complexity must be simple, medium or complex, got ${JSON.stringify(value)}`,
    )
  }
  return value
}

const run = async (): Promise<void> => {
  core.setOutput('dispatched', 'false')
  core.setOutput('run_id', '')
  core.setOutput('run_url', '')
  core.setOutput('refused', 'false')
  core.setOutput('refusal_reason', '')
  try {
    const cortexPath = core.getInput('cortex_path', { required: true })
    const token = core.getInput('github_token', { required: true })
    const trigger = readTrigger()
    const kind = core.getInput('target') === 'pull_request' ? 'pull_request' : 'issue'
    const budgetSeconds = Number(core.getInput('budget_seconds') || '60')
    const timeoutJobMinutes = Number(core.getInput('timeout_job') || '65')
    const workflow = core.getInput('dispatch_workflow') || 'delivery-ai-agent.yml'
    const repository = process.env.GITHUB_REPOSITORY ?? ''

    // event_path lets a test feed a synthetic event. A real run reads the event of the workflow.
    const eventPath = core.getInput('event_path') || (process.env.GITHUB_EVENT_PATH ?? '')
    const parsed = readEvent(JSON.parse(readFileSync(eventPath, 'utf8')) as unknown, kind, trigger)
    // The proof of concept runs where the request was made. A decision may name another
    // repository, and it is logged, but nothing runs there until the check of write access exists.
    if (parsed.origin.repo.toLowerCase() !== repository.toLowerCase()) {
      throw new Error(`the thread is in ${parsed.origin.repo}, not in ${repository}`)
    }

    const directory = join(cortexPath, 'scratchpad', 'jahia-ai-triage')
    mkdirSync(directory, { recursive: true })
    const contextPath = join(directory, 'context.json')
    const context = buildContext(parsed, trigger)
    writeFileSync(contextPath, JSON.stringify(context))

    // The harness that ai-agent-setup installed for this job, from AI_AGENT_HARNESS.
    const named = process.env.AGENT_HARNESS ?? ''
    const harness = named === '' ? 'claude-code' : named
    core.info(`Triage harness: ${harness}`)
    const started = Date.now()
    const follower = followTranscript(directory, started, (line) => {
      core.info(line)
    })
    const result =
      harness === 'vibe'
        ? await runVibeTriage({
            // The bundle runs from ai-issue-agent/triage-dispatch/dist.
            harnessDir: join(__dirname, '..', '..', '..', 'ai-harnesses', 'vibe'),
            cortexPath,
            directory,
            context: context as unknown as Record<string, unknown>,
            budgetSeconds,
          })
        : await runDecide({
            command: 'jahia-ai-triage',
            args: [
              'decide',
              '--refusals',
              '--context',
              contextPath,
              '--budget-seconds',
              String(budgetSeconds),
              '--log',
              join(directory, 'decisions.ndjson'),
            ],
            cwd: cortexPath,
            // The tool holds the budget. This is the second line, a little above it.
            timeoutMs: (budgetSeconds + 30) * 1000,
          })
    follower.stop()
    const triageSeconds = Math.round((Date.now() - started) / 1000)
    if (!result.ok) core.warning(`The triage gave no decision: ${result.reason}`)

    const decision = result.ok ? result.decision : null
    // A refusal runs nowhere: nothing dispatches, and the caller's jobs read `refused` and run no
    // inline session either. The aftermath, a comment and the release of a lock, is the caller's.
    if (decision !== null && decision.outcome === 'refused') {
      const reason = decision.refusal_reason ?? decision.reason
      core.setOutput('refused', 'true')
      core.setOutput('refusal_reason', reason)
      core.setOutput('source', 'refused')
      core.setOutput('triage_seconds', String(triageSeconds))
      core.notice(`Refused, so no session runs: ${reason}`)
      try {
        await core.summary
          .addRaw(['### AI agent triage', '', `Refused: ${reason}`, ''].join('\n'))
          .write()
      } catch (error) {
        core.warning(`The triage summary was not written: ${String(error)}`)
      }
      return
    }

    const plan = planDispatch({
      decision,
      trigger,
      origin: parsed.origin,
      request: { author: parsed.author, body: parsed.request },
      guardRunId: Number(process.env.GITHUB_RUN_ID ?? '0'),
      sessionIndex: Number(core.getInput('session_index') || '1'),
      timeoutJobMinutes,
      defaultComplexity: readComplexity(),
      cortexRef: core.getInput('cortex_ref') || 'main',
      owner: process.env.GITHUB_REPOSITORY_OWNER ?? '',
      serverUrl: process.env.GITHUB_SERVER_URL ?? 'https://github.com',
    })

    core.startGroup('Dispatch payload')
    core.info(JSON.stringify(plan.payload, null, 2))
    core.endGroup()
    core.startGroup('Prompt sent to the agent')
    core.info(plan.prompt)
    core.endGroup()

    const dispatched = await dispatchWorkflow({
      octokit: github.getOctokit(token),
      repository,
      workflow,
      ref: parsed.defaultBranch,
      payload: plan.payload,
      prompt: plan.prompt,
    })
    core.setOutput('dispatched', 'true')
    core.setOutput('run_id', dispatched.id)
    core.setOutput('run_url', dispatched.url)

    const runner = String(plan.payload.runner)
    core.setOutput('source', plan.source)
    core.setOutput('runner', runner)
    core.setOutput('timeout_minutes', String(plan.payload.timeout_minutes))
    core.setOutput('model_complexity', String(plan.payload.model_complexity))
    core.setOutput('triage_seconds', String(triageSeconds))
    const where = dispatched.url === '' ? '' : `: run ${dispatched.id}, ${dispatched.url}`
    core.notice(
      `Dispatched ${workflow} on ${runner}, ${String(plan.payload.timeout_minutes)} min, ${String(plan.payload.model_complexity)} complexity (${plan.source})${where}`,
    )

    try {
      await summarize(plan, {
        source: plan.source,
        run: dispatched.url === '' ? '(unknown)' : `[${dispatched.id}](${dispatched.url})`,
        note: plan.note === '' ? '(none)' : plan.note,
        runner: `\`${runner}\``,
        timeout_minutes: `\`${String(plan.payload.timeout_minutes)}\``,
        model_complexity: `\`${String(plan.payload.model_complexity)}\``,
        persona: `\`${decision?.persona ?? 'none'}\``,
        decided_execution_repo: `\`${decision?.execution_repo ?? 'none'}\``,
        reason: decision?.reason ?? 'none',
        triage_seconds: String(triageSeconds),
        session_index: String(plan.payload.session_index),
      })
    } catch (error) {
      core.warning(`The triage summary was not written: ${String(error)}`)
    }
  } catch (error) {
    core.warning(
      `Not dispatched, so the session runs inline on today's parameters: ${error instanceof Error ? error.message : String(error)}`,
    )
  }
}

void run()
