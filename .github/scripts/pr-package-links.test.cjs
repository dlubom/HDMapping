const assert = require('node:assert/strict');
const { test } = require('node:test');
const updatePackageLinks = require('./pr-package-links.cjs');

const pull = {
  number: 4, state: 'open', created_at: '2026-01-01',
  head: { sha: 'abc', ref: 'feature', repo: { id: 1 } }, base: { ref: 'main' },
};
const run = {
  id: 20, run_attempt: 1, status: 'completed', conclusion: 'failure',
  head_sha: 'abc', head_branch: 'feature', head_repository: { id: 1 }, created_at: '2026-01-02',
  path: '.github/workflows/windows.yml', display_title: 'HDMapping PR #4 @ main: Build packages',
};
const build = { name: 'build', status: 'completed', conclusion: 'success' };
const comment = { name: 'package-links / comment', status: 'completed', conclusion: 'failure' };

async function windowsRow(runs, attempts) {
  let body;
  const github = {
    paginate: (method, params) => method(params),
    rest: {
      pulls: { get: () => ({ data: pull }) },
      actions: {
        listWorkflowRunsForRepo: () => runs,
        listJobsForWorkflowRunAttempt: ({ attempt_number }) => attempts[attempt_number],
        listWorkflowRunArtifacts: () => [{ id: 99, name: 'mandeye-windows-abc', expired: false }],
      },
      issues: {
        listComments: () => [],
        createComment: (params) => { body = params.body; },
      },
    },
  };
  await updatePackageLinks({ github, context: {
    repo: { owner: 'owner', repo: 'repo' }, serverUrl: 'https://github.com', payload: { pull_request: pull },
  } });
  return body.split('\n').find(row => row.startsWith('| [Windows]'));
}

test('a failed or cancelled commenter leaves the built package available', async () => {
  for (const conclusion of ['failure', 'cancelled']) {
    const row = await windowsRow([{ ...run, conclusion }], { 1: [build, { ...comment, conclusion }] });
    assert.match(row, /runs\/20\/artifacts\/99/);
  }
});

test('rerunning only the commenter still uses the successful build', async () => {
  const row = await windowsRow([{ ...run, run_attempt: 2 }], { 1: [build, comment], 2: [comment] });
  assert.match(row, /runs\/20\/artifacts\/99/);
});

test('a failed rebuild takes precedence over an artifact from the previous attempt', async () => {
  const failed = { ...build, conclusion: 'failure' };
  const row = await windowsRow([{ ...run, run_attempt: 2 }], { 1: [build], 2: [failed, comment] });
  assert.match(row, /\| failure \|$/);
});

test('a queued metadata edit preserves the previous package link', async () => {
  const edit = { ...run, id: 21, created_at: '2026-01-03', status: 'queued', conclusion: null,
    display_title: 'HDMapping PR metadata #4 @ main: Edited title' };
  const row = await windowsRow([edit, { ...run, conclusion: 'success' }], { 1: [build] });
  assert.match(row, /runs\/20\/artifacts\/99/);
});
