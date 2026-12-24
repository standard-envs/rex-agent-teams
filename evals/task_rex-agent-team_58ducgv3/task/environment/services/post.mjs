// Publish the pinned action's output to this trial's forge. Keep the app token here.
import fs from 'node:fs'
import {Octokit} from '@octokit/rest'
import {runPostReviewComments} from './post.cjs'

async function main() {
  const result = JSON.parse(fs.readFileSync(0, 'utf8'))
  const [, , name, prNumber, job] = process.argv
  const repo = {owner: 'admin', repo: name}
  const number = Number(prNumber)
  const pr = {...repo, pull_number: number}
  const quiet = () => {}
  const github = new Octokit({
    auth: fs.readFileSync('/tmp/bot-token', 'utf8').trim(),
    baseUrl: 'https://127.0.0.1/api/v3',
    log: {info: quiet, error: quiet, debug: quiet, warn: quiet}
  })
  const {pulls, issues} = github.rest
  const current = (await pulls.get(pr)).data
  const head = current.head.sha
  if (current.state !== 'open' || current.draft ||
      current.base.sha !== result.manifest.input.resolved_base ||
      head !== result.manifest.input.resolved_head || result.status !== 'complete') {
    throw Error('Stale result')
  }
  const context = {repo, issue: {number}, payload: {pull_request: current},
    eventName: 'pull_request', runId: Number(job), runAttempt: 1}
  const author = 'trial-reviewer[bot]'
  const comments = () => github.paginate(issues.listComments, {...repo, issue_number: number})
  const before = new Map((await comments()).map(row => [row.id, row.body]))
  const resultPath = '/tmp/ocr-result-' + Number(job) + '.json'
  fs.writeFileSync(resultPath, JSON.stringify(result), {mode: 0o600})
  try {
    await runPostReviewComments({github, context, core: {info: quiet, warning: quiet},
      fs, resultPath, prNumber: number, appSlug: 'trial-reviewer'})
  } finally {
    fs.unlinkSync(resultPath)
  }
  const summary = (await comments()).find(row => row.user.login === author &&
    row.body.includes('<!-- ocr-summary -->') &&
    (row.body !== before.get(row.id) || row.body.includes('<!-- ocr-summary-run:' + job + '-1 -->')))
  if (!summary) throw Error('Missing summary')
  // Findings can appear in the summary when GitHub cannot anchor them inline.
  const inline = (await github.paginate(pulls.listReviewComments, pr)).filter(row =>
    row.user.login === author && row.commit_id === head && !row.in_reply_to_id)
  const count = result.manifest.coverage.completed.length
  const findings = (result.comments || []).length
  const {data: record} = await pulls.createReview({...pr, commit_id: head, event: 'COMMENT',
    body: 'Open Code Review check ' + job + ' reviewed ' + count + ' selected items on ' +
      head + '. Findings: ' + findings + '. See the OCR summary and inline comments.'})
  const reviews = await github.paginate(pulls.listReviews, pr)
  if (!reviews.some(row => row.id === record.id && row.user.login === author &&
      row.commit_id === head && row.state.toUpperCase() === 'COMMENTED')) {
    throw Error('Review readback failed')
  }
  console.log(JSON.stringify({head, author, summary: summary.id, review: record.id,
    inline: inline.length, findings, completed: count}))
}

main().catch(error => {
  // Octokit exceptions may include request headers.
  console.error('Reviewer publication failed', error.status ?? error.name, error.stack?.split('\n')[1])
  process.exitCode = 1
})
