module.exports = function sourcePull(run) {
  // The run name records the triggering base even if the PR is later retargeted.
  // GitHub can omit pull_requests entirely for runs from external forks.
  if (run.display_title?.startsWith('HDMapping PR metadata #')) return;
  const associations = run.pull_requests ?? [];
  const label = /^HDMapping PR #(\d+) @ ([^:]+):/.exec(run.display_title ?? '');
  if (label) {
    const number = Number(label[1]);
    if (associations.length && !associations.some((pull) => pull.number === number)) return;
    return { number, base: { ref: label[2] } };
  }
  if (associations.length === 1) return associations[0];
};
