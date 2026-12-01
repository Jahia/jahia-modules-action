import * as core from '@actions/core';
import * as github from '@actions/github';

import { applyLabel, createStub, transferIssue } from './issues';
import { parseLabel, parseRouter } from './router';

export const run = async (): Promise<void> => {
  try {
    const token = core.getInput('token', { required: true });
    const route = parseRouter(core.getInput('router', { required: true }));
    const { issue, label, repository } = github.context.payload;

    if (!issue || !repository) {
      core.notice('Issue not transferred: the event carries no issue or no repository.');
      return;
    }
    if (label?.name !== route.triggerLabel) {
      core.notice(
        `Issue not transferred: label "${label?.name ?? 'none'}" does not match "${route.triggerLabel}".`,
      );
      return;
    }

    const octokit = github.getOctokit(token);
    const owner = repository.owner.login;

    const targetRepo = await octokit.rest.repos.get({ owner, repo: route.targetRepo });
    const newIssueNumber = await transferIssue(octokit, {
      issueNodeId: issue.node_id,
      targetRepoNodeId: targetRepo.data.node_id,
    });
    const newIssueUrl = `https://github.com/${owner}/${route.targetRepo}/issues/${newIssueNumber}`;

    core.setOutput('destination_repo', route.targetRepo);
    core.setOutput('new_issue_number', newIssueNumber);
    core.setOutput('new_issue_url', newIssueUrl);
    core.info(`Transferred issue #${issue.number} to ${newIssueUrl}`);

    if (core.getInput('create_stub') === 'true') {
      const stubIssueNumber = await createStub(octokit, {
        owner,
        repo: repository.name,
        title: issue.title ?? `Issue #${issue.number}`,
        body: issue.body ?? '',
        author: issue.user.login,
        newIssueUrl,
      });
      core.setOutput('stub_issue_number', stubIssueNumber);
      core.info(`Created stub issue #${stubIssueNumber} in ${owner}/${repository.name}`);
    }

    const applyLabelInput = core.getInput('apply_label');
    if (applyLabelInput !== '' && applyLabelInput !== 'false') {
      await applyLabel(octokit, {
        owner,
        repo: route.targetRepo,
        issueNumber: newIssueNumber,
        label: parseLabel(applyLabelInput),
      });
    }
  } catch (error) {
    core.setFailed(error instanceof Error ? error.message : String(error));
  }
};
