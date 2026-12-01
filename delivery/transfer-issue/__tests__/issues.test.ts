import type { GitHub } from '@actions/github/lib/utils';

import { applyLabel, createStub, transferIssue } from '../src/issues';

type Octokit = InstanceType<typeof GitHub>;

const buildOctokit = () => ({
  graphql: jest.fn(),
  rest: {
    repos: { get: jest.fn() },
    issues: {
      create: jest.fn(),
      createComment: jest.fn(),
      update: jest.fn(),
      lock: jest.fn(),
      listLabelsForRepo: jest.fn(),
      createLabel: jest.fn(),
      addLabels: jest.fn(),
    },
  },
});

describe('transferIssue', () => {
  it('runs the transferIssue mutation with the node ids and returns the new issue number', async () => {
    const octokit = buildOctokit();
    octokit.graphql.mockResolvedValue({ transferIssue: { issue: { number: 42 } } });

    const newIssueNumber = await transferIssue(octokit as unknown as Octokit, {
      issueNodeId: 'I_source',
      targetRepoNodeId: 'R_target',
    });

    expect(newIssueNumber).toBe(42);
    expect(octokit.graphql).toHaveBeenCalledWith(expect.stringContaining('transferIssue'), {
      issueId: 'I_source',
      repositoryId: 'R_target',
    });
  });
});

describe('createStub', () => {
  it('creates, comments, closes and locks the stub issue, then returns its number', async () => {
    const octokit = buildOctokit();
    octokit.rest.issues.create.mockResolvedValue({ data: { number: 7 } });

    const stubIssueNumber = await createStub(octokit as unknown as Octokit, {
      owner: 'Jahia',
      repo: 'jahia',
      title: 'Original title',
      body: 'Original body',
      author: 'octocat',
      newIssueUrl: 'https://github.com/Jahia/jahia-private/issues/42',
    });

    expect(stubIssueNumber).toBe(7);
    expect(octokit.rest.issues.create).toHaveBeenCalledWith({
      owner: 'Jahia',
      repo: 'jahia',
      title: 'Original title',
      body: 'Original body',
    });
    expect(octokit.rest.issues.createComment).toHaveBeenCalledWith(
      expect.objectContaining({
        issue_number: 7,
        body: expect.stringContaining('https://github.com/Jahia/jahia-private/issues/42'),
      }),
    );
    expect(octokit.rest.issues.createComment).toHaveBeenCalledWith(
      expect.objectContaining({ body: expect.stringContaining('@octocat') }),
    );
    expect(octokit.rest.issues.update).toHaveBeenCalledWith(
      expect.objectContaining({ issue_number: 7, state: 'closed' }),
    );
    expect(octokit.rest.issues.lock).toHaveBeenCalledWith(
      expect.objectContaining({ issue_number: 7, lock_reason: 'off-topic' }),
    );
  });
});

describe('applyLabel', () => {
  const request = {
    owner: 'Jahia',
    repo: 'jahia-private',
    issueNumber: 42,
    label: { name: 'moved', color: 'ff0000' },
  };

  it('creates the label when the destination repository does not have it', async () => {
    const octokit = buildOctokit();
    octokit.rest.issues.listLabelsForRepo.mockResolvedValue({ data: [{ name: 'bug' }] });

    await applyLabel(octokit as unknown as Octokit, request);

    expect(octokit.rest.issues.createLabel).toHaveBeenCalledWith({
      owner: 'Jahia',
      repo: 'jahia-private',
      name: 'moved',
      color: 'ff0000',
    });
    expect(octokit.rest.issues.addLabels).toHaveBeenCalledWith({
      owner: 'Jahia',
      repo: 'jahia-private',
      issue_number: 42,
      labels: ['moved'],
    });
  });

  it('does not create the label when the destination repository already has it', async () => {
    const octokit = buildOctokit();
    octokit.rest.issues.listLabelsForRepo.mockResolvedValue({ data: [{ name: 'moved' }] });

    await applyLabel(octokit as unknown as Octokit, request);

    expect(octokit.rest.issues.createLabel).not.toHaveBeenCalled();
    expect(octokit.rest.issues.addLabels).toHaveBeenCalled();
  });
});
