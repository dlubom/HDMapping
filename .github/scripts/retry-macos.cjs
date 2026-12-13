const { setTimeout: delay } = require('node:timers/promises');
const sourcePull = require('./source-pull.cjs');

const workflow = '.github/workflows/macos.yml';
const noRunnerMessage = 'The job was not acquired by Runner of type hosted even after multiple attempts';

module.exports = async ({ github, context, core }) => {
  const { actions, checks } = github.rest;
  const repo = context.repo;
  const event = context.payload.workflow_run;
  const pull = context.payload.pull_request;
  let runId = event?.id;

  // On a PR introducing this policy, workflow_run cannot trigger yet.
  if (!runId) {
    const title = `HDMapping PR #${pull.number} @ ${pull.base.ref}:`;
    for (let poll = 0; poll < 12 && !runId; ++poll) {
      const { data } = await actions.listWorkflowRuns({
        ...repo, workflow_id: 'macos.yml', event: 'pull_request', head_sha: pull.head.sha, branch: pull.head.ref,
      });
      runId = data.workflow_runs.find(run => run.head_repository?.id === pull.head.repo.id &&
        run.display_title.startsWith(title) && run.created_at >= pull.updated_at)?.id;
      if (!runId) await delay(5000);
    }
    if (!runId) throw new Error('Could not find the macOS run for this PR revision');
  }

  let lastRequestedAttempt = 0;
  for (;;) {
    const { data: run } = await actions.getWorkflowRun({ ...repo, run_id: runId });
    const attempt = run.run_attempt;
    if (run.path !== workflow || run.event !== 'pull_request' || attempt >= 3 ||
        (event && !lastRequestedAttempt && (attempt !== event.run_attempt || run.status !== 'completed'))) return;

    // The rerun request can be accepted before the new attempt appears in the API.
    if (attempt > lastRequestedAttempt) {
      const jobs = await github.paginate(actions.listJobsForWorkflowRunAttempt, {
        ...repo, run_id: runId, attempt_number: attempt,
      });
      const build = jobs.find(job => job.name === 'build' && job.labels.includes('macos-latest'));
      if (build?.runner_id || build?.steps?.length) return;

      if (run.status === 'completed') {
        if (run.conclusion !== 'failure' || !build || build.runner_id !== 0 || build.steps?.length !== 0 ||
            !['cancelled', 'failure'].includes(build.conclusion)) return;
        const annotations = await github.paginate(checks.listAnnotations, { ...repo, check_run_id: build.id });
        if (!annotations.some(note => note.annotation_level === 'failure' && note.message === noRunnerMessage)) return;

        const source = sourcePull(run);
        if (!source?.base) return;
        const { data: current } = await github.rest.pulls.get({ ...repo, pull_number: source.number });
        if (current.state !== 'open' || current.head.sha !== run.head_sha ||
            current.head.repo?.id !== run.head_repository?.id || current.base.ref !== source.base.ref) return;
        const { data: latest } = await actions.getWorkflowRun({ ...repo, run_id: runId });
        if (latest.run_attempt !== attempt || latest.status !== 'completed') return;
        await actions.reRunJobForWorkflowRun({ ...repo, job_id: build.id });
        core.info(`Requested macOS attempt ${attempt + 1}/3 for run ${runId}: GitHub could not allocate a host.`);
        if (attempt === 2) return;
        lastRequestedAttempt = attempt;
      }
    }
    await delay(30000);
  }
};
