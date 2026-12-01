import type { GitHub } from '@actions/github/lib/utils';

import type { LabelSpec } from './router';

type Octokit = InstanceType<typeof GitHub>;

export interface TransferRequest {
  readonly issueNodeId: string;
  readonly targetRepoNodeId: string;
}

export const transferIssue = async (
  octokit: Octokit,
  request: TransferRequest,
): Promise<number> => {
  const response = await octokit.graphql<{ transferIssue: { issue: { number: number } } }>(
    `mutation transfer($issueId: ID!, $repositoryId: ID!) {
      transferIssue(input: { issueId: $issueId, repositoryId: $repositoryId }) {
        issue {
          number
        }
      }
    }`,
    {
      issueId: request.issueNodeId,
      repositoryId: request.targetRepoNodeId,
    },
  );
  return response.transferIssue.issue.number;
};

export interface StubRequest {
  readonly owner: string;
  readonly repo: string;
  readonly title: string;
  readonly body: string;
  readonly author: string;
  readonly newIssueUrl: string;
}

export const createStub = async (octokit: Octokit, request: StubRequest): Promise<number> => {
  const { owner, repo } = request;
  const stub = await octokit.rest.issues.create({
    owner,
    repo,
    title: request.title,
    body: request.body,
  });
  const issueNumber = stub.data.number;
  await octokit.rest.issues.createComment({
    owner,
    repo,
    issue_number: issueNumber,
    body:
      `@${request.author} this is a stub issue that has been created as a placeholder in this repo.` +
      `\n\nYour original issue has been moved to ${request.newIssueUrl}`,
  });
  await octokit.rest.issues.update({ owner, repo, issue_number: issueNumber, state: 'closed' });
  await octokit.rest.issues.lock({ owner, repo, issue_number: issueNumber, lock_reason: 'off-topic' });
  return issueNumber;
};

export interface ApplyLabelRequest {
  readonly owner: string;
  readonly repo: string;
  readonly issueNumber: number;
  readonly label: LabelSpec;
}

export const applyLabel = async (octokit: Octokit, request: ApplyLabelRequest): Promise<void> => {
  const { owner, repo, label } = request;
  const labels = await octokit.rest.issues.listLabelsForRepo({ owner, repo });
  if (!labels.data.some((existing) => existing.name === label.name)) {
    await octokit.rest.issues.createLabel({ owner, repo, name: label.name, color: label.color });
  }
  await octokit.rest.issues.addLabels({
    owner,
    repo,
    issue_number: request.issueNumber,
    labels: [label.name],
  });
};
