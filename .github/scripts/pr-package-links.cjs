const sourcePull = require('./source-pull.cjs');

const marker = '<!-- hdmapping-pr-packages -->';

const packages = [
  { path: '.github/workflows/windows.yml', platform: 'Windows', prefix: 'mandeye-windows-' },
  { path: '.github/workflows/cmake-linux-deb.yml', platform: 'Debian', prefix: 'hd_mapping-deb-' },
  { path: '.github/workflows/macos.yml', platform: 'macOS', prefix: 'hdmapping-macos-dmg-' },
];

function matchesSourceBranch(run, pull) {
  return pull.head.repo && run.head_repository?.id === pull.head.repo.id &&
    run.head_branch === pull.head.ref;
}

async function findPackageBuild(github, repo, run) {
  for (let attempt = run.run_attempt; attempt > 0; --attempt) {
    const jobs = await github.paginate(github.rest.actions.listJobsForWorkflowRunAttempt, {
      ...repo, run_id: run.id, attempt_number: attempt,
    });
    const builds = jobs.filter(job => job.name === 'build' || job.name.startsWith('build ('));
    if (builds.length) return builds.find(job => job.conclusion !== 'success') ?? builds[0];

    // Rerunning only the commenter reuses the build from the previous attempt.
    if (!jobs.some(job => job.name === 'package-links / comment' && job.status !== 'queued')) break;
  }
}

module.exports = async ({ github, context }) => {
  const { actions, issues, pulls } = github.rest;
  const repo = context.repo;
  const sourceRun = context.payload.workflow_run;
  const getPull = async (pull_number) => (await pulls.get({ ...repo, pull_number })).data;

  let pull;
  if (sourceRun) {
    if (sourceRun.event !== 'pull_request' || !sourceRun.head_repository) return;
    const source = sourcePull(sourceRun);
    if (!source) return;
    pull = await getPull(source.number);
    if (!matchesSourceBranch(sourceRun, pull)) return;
  } else {
    pull = await getPull(context.payload.pull_request?.number ?? Number(context.payload.inputs.pr_number));
  }
  if (pull.state !== 'open' || !pull.head.repo) return;

  const runs = await github.paginate(actions.listWorkflowRunsForRepo, {
    ...repo, event: 'pull_request', head_sha: pull.head.sha, branch: pull.head.ref, per_page: 100,
  });
  const latestRuns = new Map();
  for (const run of runs) {
    const path = run.path.split('@')[0];
    if (!packages.some((item) => item.path === path) || !matchesSourceBranch(run, pull) ||
        run.head_sha !== pull.head.sha || run.created_at < pull.created_at) continue;
    const source = sourcePull(run);
    if (source?.number !== pull.number || (source.base && source.base.ref !== pull.base.ref)) continue;

    const previous = latestRuns.get(path);
    if (!previous || run.created_at > previous.created_at ||
        (run.created_at === previous.created_at && run.id > previous.id)) latestRuns.set(path, run);
  }

  const repositoryUrl = `${context.serverUrl}/${repo.owner}/${repo.repo}`;
  const rows = await Promise.all(packages.map(async ({ path, platform, prefix }) => {
    const run = latestRuns.get(path);
    if (!run) return `| ${platform} | No build for this head and base |`;

    const runUrl = `${repositoryUrl}/actions/runs/${run.id}`;
    const platformLink = `[${platform}](${runUrl})`;
    const build = await findPackageBuild(github, repo, run) ?? { status: run.status, conclusion: 'No build job found' };
    if (build.status !== 'completed' || build.conclusion !== 'success') {
      const state = build.status === 'completed' ? build.conclusion : build.status.replaceAll('_', ' ');
      return `| ${platformLink} | ${state} |`;
    }

    const artifacts = await github.paginate(actions.listWorkflowRunArtifacts, { ...repo, run_id: run.id });
    const links = artifacts
      .filter(({ expired, name }) => !expired && name.startsWith(prefix) && /^[a-zA-Z0-9._-]+$/.test(name))
      .sort((a, b) => a.name.localeCompare(b.name))
      .map(({ id, name }) => `[${name}](${runUrl}/artifacts/${id})`);
    return `| ${platformLink} | ${links.join('<br>') || 'No package available'} |`;
  }));

  const sha = pull.head.sha;
  // A branch name may contain backticks. Use a code span that can contain the whole ref.
  const fence = '`' + pull.base.ref.replace(/[^`]/g, '');
  const body = [
    marker,
    `### Build packages for [\`${sha.slice(0, 12)}\`](${repositoryUrl}/commit/${sha})`,
    '',
    `Base branch: ${fence} ${pull.base.ref} ${fence}`,
    '',
    '| Platform | Download |',
    '| --- | --- |',
    ...rows,
    '',
    'Sign in to GitHub to download an artifact.',
  ].join('\n');

  const comments = await github.paginate(issues.listComments, { ...repo, issue_number: pull.number });
  const existing = comments.find(({ user, body }) =>
    user?.login === 'github-actions[bot]' && body?.startsWith(marker));
  if (existing?.body === body) return;

  const current = await getPull(pull.number);
  if (current.state !== 'open' || current.head.sha !== sha || current.base.ref !== pull.base.ref) return;
  if (existing) {
    await issues.updateComment({ ...repo, comment_id: existing.id, body });
  } else {
    await issues.createComment({ ...repo, issue_number: pull.number, body });
  }
};
