import * as core from '@actions/core';
import * as github from '@actions/github';

import { run } from '../src/main';

jest.mock('@actions/core');
jest.mock('@actions/github', () => ({
  context: { payload: {} },
  getOctokit: jest.fn(),
}));

const mockedCore = core as jest.Mocked<typeof core>;
const mockedGetOctokit = github.getOctokit as jest.Mock;

const buildOctokit = () => ({
  graphql: jest.fn().mockResolvedValue({ transferIssue: { issue: { number: 42 } } }),
  rest: {
    repos: { get: jest.fn().mockResolvedValue({ data: { node_id: 'R_target' } }) },
    issues: {
      create: jest.fn().mockResolvedValue({ data: { number: 7 } }),
      createComment: jest.fn(),
      update: jest.fn(),
      lock: jest.fn(),
      listLabelsForRepo: jest.fn().mockResolvedValue({ data: [] }),
      createLabel: jest.fn(),
      addLabels: jest.fn(),
    },
  },
});

const setInputs = (inputs: Record<string, string>): void => {
  mockedCore.getInput.mockImplementation((name: string) => inputs[name] ?? '');
};

const setPayload = (payload: Record<string, unknown>): void => {
  (github.context as { payload: Record<string, unknown> }).payload = payload;
};

const basePayload = () => ({
  issue: {
    node_id: 'I_source',
    number: 12,
    title: 'Original title',
    body: 'Original body',
    user: { login: 'octocat' },
  },
  label: { name: 'jahia-only' },
  repository: { name: 'jahia', owner: { login: 'Jahia' } },
});

describe('run', () => {
  beforeEach(() => {
    setInputs({
      token: 'ghs_test',
      router: 'jahia-only:jahia-private',
      create_stub: 'false',
      apply_label: 'false',
    });
  });

  it('does nothing when the event carries no issue', async () => {
    setPayload({});

    await run();

    expect(mockedCore.notice).toHaveBeenCalled();
    expect(mockedGetOctokit).not.toHaveBeenCalled();
    expect(mockedCore.setFailed).not.toHaveBeenCalled();
  });

  it('does nothing when the label of the event does not match the router', async () => {
    setPayload({ ...basePayload(), label: { name: 'bug' } });

    await run();

    expect(mockedCore.notice).toHaveBeenCalled();
    expect(mockedGetOctokit).not.toHaveBeenCalled();
  });

  it('transfers the issue and sets the outputs when the label matches', async () => {
    const octokit = buildOctokit();
    mockedGetOctokit.mockReturnValue(octokit);
    setPayload(basePayload());

    await run();

    expect(octokit.rest.repos.get).toHaveBeenCalledWith({ owner: 'Jahia', repo: 'jahia-private' });
    expect(octokit.graphql).toHaveBeenCalledWith(expect.stringContaining('transferIssue'), {
      issueId: 'I_source',
      repositoryId: 'R_target',
    });
    expect(mockedCore.setOutput).toHaveBeenCalledWith('destination_repo', 'jahia-private');
    expect(mockedCore.setOutput).toHaveBeenCalledWith('new_issue_number', 42);
    expect(mockedCore.setOutput).toHaveBeenCalledWith(
      'new_issue_url',
      'https://github.com/Jahia/jahia-private/issues/42',
    );
    expect(octokit.rest.issues.create).not.toHaveBeenCalled();
    expect(octokit.rest.issues.addLabels).not.toHaveBeenCalled();
    expect(mockedCore.setFailed).not.toHaveBeenCalled();
  });

  it('creates a stub issue in the source repository when create_stub is true', async () => {
    const octokit = buildOctokit();
    mockedGetOctokit.mockReturnValue(octokit);
    setInputs({
      token: 'ghs_test',
      router: 'jahia-only:jahia-private',
      create_stub: 'true',
      apply_label: 'false',
    });
    setPayload(basePayload());

    await run();

    expect(octokit.rest.issues.create).toHaveBeenCalledWith({
      owner: 'Jahia',
      repo: 'jahia',
      title: 'Original title',
      body: 'Original body',
    });
    expect(mockedCore.setOutput).toHaveBeenCalledWith('stub_issue_number', 7);
  });

  it('applies the label on the transferred issue when apply_label is set', async () => {
    const octokit = buildOctokit();
    mockedGetOctokit.mockReturnValue(octokit);
    setInputs({
      token: 'ghs_test',
      router: 'jahia-only:jahia-private',
      create_stub: 'false',
      apply_label: 'moved:ff0000',
    });
    setPayload(basePayload());

    await run();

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

  it('fails the step when the destination repository is not accessible', async () => {
    const octokit = buildOctokit();
    octokit.rest.repos.get.mockRejectedValue(new Error('Not Found'));
    mockedGetOctokit.mockReturnValue(octokit);
    setPayload(basePayload());

    await run();

    expect(octokit.graphql).not.toHaveBeenCalled();
    expect(mockedCore.setFailed).toHaveBeenCalledWith('Not Found');
  });
});
