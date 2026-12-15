import asyncio
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from hub.core import agent
from hub.core.hub import Hub
from hub.core.store import Job
from hub.plugins.pr_review import domain
from hub.plugins.pr_review import plugin as pr_plugin

USER = 'U0B11TF094H'
CHANNEL = 'C0B2JHDCQ6M'
A = 'https://github.com/envoy-ai/envoyai-backend/pull/2909'
B = 'https://github.com/envoy-ai/envoyai-web/pull/853'
CFG = {'channel_id': CHANNEL, 'user_id': USER, 'owner': 'envoy-ai', 'github_login': 'spaaacy', 'gh': 'gh',
       'poll_seconds': 60, 'review_timeout_seconds': 60, 'claude_allowed_tools': ['Read']}
HUB_CFG = {'owner': {'slack_user_id': USER, 'github_login': 'spaaacy'},
           'plugins': {'pr_review': {'class': 'hub.plugins.pr_review.plugin:PrReview'}}}


def result(messages, pagination='End of results - No more pages available.'):
    text = '# Search Results\n\n## Messages\n'
    if not messages:
        text += 'No results found.'
    for i, (ts, body, author) in enumerate(messages, 1):
        text += (f'### Result {i} of {len(messages)}\nChannel: #devs (ID: {CHANNEL})\n'
                 f'From: Person (ID: {author}) \nMessage_ts: {ts}\nText: \n{body}\n\n---\n\n')
    return {'content': [{'type': 'text', 'text': json.dumps({'results': text, 'pagination_info': pagination})}]}


class Matching(unittest.TestCase):
    def match(self, text):
        return domain.assigned_prs(text, USER, 'envoy-ai')

    def test_real_multi_reviewer_message(self):
        self.assertEqual(self.match(f'<@UOTHER|Kaushik> <{A}|backend>\n\n<@{USER}|Aakif> <{B}|web>'),
                         [('envoy-ai/envoyai-web', 853)])

    def test_same_paragraph_separate_reviewers(self):
        self.assertEqual(self.match(f'<@UOTHER> {A}\n<@{USER}> {B}'), [('envoy-ai/envoyai-web', 853)])

    def test_group_and_multiple_links(self):
        self.assertEqual(self.match(f'<@UOTHER> <@{USER}> {A}\n{B}'),
                         [('envoy-ai/envoyai-backend', 2909), ('envoy-ai/envoyai-web', 853)])

    def test_link_before_mention(self):
        self.assertEqual(self.match(f'{A} <@{USER}>'), [('envoy-ai/envoyai-backend', 2909)])

    def test_one_link_and_its_reviewer_per_line(self):
        # Myles in #devs, 2026-11-18: each line is "<link> @reviewer". Dot used to hand every link to the
        # reviewer tagged on the line above, reviewing Stephen's web#987 and skipping both of Aakif's.
        body = (':large_blue_circle: DAT posting\n'
                '<https://github.com/envoy-ai/envoyai-backend/pull/3107|github.com/envoy-ai/envoyai-backend/pull/3107>'
                ' <@U08DGLX8Q1W|Saumil>\n'
                '<https://github.com/envoy-ai/envoyai-chat-ui/pull/104|github.com/envoy-ai/envoyai-chat-ui/pull/104>'
                f' <@{USER}|Aakif>\n'
                '<https://github.com/envoy-ai/envoyai-web/pull/987|github.com/envoy-ai/envoyai-web/pull/987>'
                ' <@U0BKZETE0QM|Stephen Chan>\n'
                '<https://github.com/envoy-ai/envoyai-chrome-plugin/pull/330|github.com/envoy-ai/envoyai-chrome-plugin/pull/330>'
                f' <@{USER}|Aakif>')
        self.assertEqual(self.match(body), [('envoy-ai/envoyai-chat-ui', 104), ('envoy-ai/envoyai-chrome-plugin', 330)])

    def test_bare_links_under_a_tagged_line_go_to_that_line(self):
        self.assertEqual(self.match(f'<@{USER}> can you take these\n{A}\n{B}\n<@UOTHER> https://github.com/envoy-ai/x/pull/7'),
                         [('envoy-ai/envoyai-backend', 2909), ('envoy-ai/envoyai-web', 853)])
        self.assertEqual(self.match(f'<@UOTHER> {A}\n{B}\n<@{USER}> https://github.com/envoy-ai/x/pull/7'),
                         [('envoy-ai/x', 7)])

    def test_sole_addressee_in_separate_paragraph(self):
        self.assertEqual(self.match(f'hey <@{USER}>\n\nreview please: {A}'), [('envoy-ai/envoyai-backend', 2909)])

    def test_no_mention_other_org_and_forged_host(self):
        for body in [A, f'<@UOTHER> {A}', f'<@{USER}> https://github.com/evil/repo/pull/1',
                     f'<@{USER}> https://github.com.evil/envoy-ai/repo/pull/1',
                     f'<@{USER}> https://github.com/envoy-ai/repo/pull/123abc']:
            self.assertEqual(self.match(body), [])

    def test_urls_are_data_and_display_copy_deduplicates(self):
        self.assertEqual(self.match(f'<@{USER}> <{A}|{A}> $(touch /tmp/nope)'),
                         [('envoy-ai/envoyai-backend', 2909)])


class PrReference(unittest.TestCase):
    REPOS = {'envoy-ai/envoyai-backend': '/x', 'envoy-ai/envoyai-web': '/y', 'envoy-ai/envoyai-chat-ui': '/z'}

    def ref(self, word):
        return domain.pr_reference(word, 'envoy-ai', self.REPOS)

    def test_links_bare_and_slack_wrapped(self):
        self.assertEqual(self.ref(A), ('envoy-ai/envoyai-backend', 2909))
        self.assertEqual(self.ref(f'<{B}>'), ('envoy-ai/envoyai-web', 853))
        self.assertEqual(self.ref(f'<{A}/files|backend 2909>'), ('envoy-ai/envoyai-backend', 2909))

    def test_short_names_with_or_without_the_prefix(self):
        self.assertEqual(self.ref('backend#3134'), ('envoy-ai/envoyai-backend', 3134))
        self.assertEqual(self.ref('Chat-UI#98'), ('envoy-ai/envoyai-chat-ui', 98))
        self.assertEqual(self.ref('envoy-ai/envoyai-web#12'), ('envoy-ai/envoyai-web', 12))
        self.assertEqual(self.ref('docs#4'), ('envoy-ai/docs', 4), 'an org repo with no checkout is cloned')

    def test_not_a_pr_of_the_org(self):
        for word in ('3134', '#3134', 'other/envoyai-backend#1', 'https://github.com/other/x/pull/1',
                     'https://github.com.evil/envoy-ai/envoyai-backend/pull/1', 'backend', 'please'):
            with self.subTest(word=word):
                self.assertIsNone(self.ref(word))


class Collector(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = domain.database(Path(self.temp.name) / 'state.sqlite3')
        with self.db:
            domain.put_setting(self.db, 'enabled_at', '100')
            domain.put_setting(self.db, 'checkpoint', '100')
        self.slack = AsyncMock()

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    async def test_retries_and_overlapping_scans_do_not_duplicate(self):
        self.slack.search.return_value = result([('101.000001', f'<@{USER}> {A}', 'UOTHER')])
        await domain.scan(CFG, self.db, self.slack)
        await domain.scan(CFG, self.db, self.slack)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM requests').fetchone()[0], 1)

    async def test_overlap_reaches_a_day_back_but_never_before_enabled(self):
        with self.db:
            domain.put_setting(self.db, 'enabled_at', '50')
            domain.put_setting(self.db, 'checkpoint', '200000')
        self.slack.search.return_value = result([])
        await domain.scan(CFG, self.db, self.slack)
        self.assertEqual(self.slack.search.await_args.args[0], str(200000.0 - 86400))
        with self.db:
            domain.put_setting(self.db, 'checkpoint', '1000')
        await domain.scan(CFG, self.db, self.slack)
        self.assertEqual(self.slack.search.await_args.args[0], '50.0')

    async def test_no_old_requests_or_own_messages(self):
        self.slack.search.return_value = result([
            ('99.000001', f'<@{USER}> {A}', 'UOTHER'), ('101.000001', f'<@{USER}> {B}', USER)])
        await domain.scan(CFG, self.db, self.slack)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM requests').fetchone()[0], 0)

    async def test_pagination_failure_keeps_checkpoint_and_queue(self):
        self.slack.search.side_effect = [result([('101.1', f'<@{USER}> {A}', 'UOTHER')],
            'For the next page of results use cursor `page2`'), RuntimeError('offline')]
        with self.assertRaises(RuntimeError):
            await domain.scan(CFG, self.db, self.slack)
        self.assertEqual(domain.setting(self.db, 'checkpoint'), '100')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM requests').fetchone()[0], 0)

    async def test_thread_replies_same_shape_and_multiple_pages(self):
        first = result([('101.1', f'<@{USER}> {A}', 'UOTHER')], 'For the next page use cursor `page2`')
        second = result([('102.1', f'<@{USER}> {B}', 'UOTHER')])
        self.slack.search.side_effect = [first, second]
        self.assertEqual(len(await domain.scan(CFG, self.db, self.slack)), 2)

    async def test_disabled_scans_nothing(self):
        with self.db:
            self.db.execute("DELETE FROM settings WHERE key='enabled_at'")
        self.assertEqual(await domain.scan(CFG, self.db, self.slack), [])
        self.slack.search.assert_not_called()

    async def test_preview_has_no_queue_or_checkpoint_side_effects(self):
        self.slack.search.return_value = result([('101.1', f'<@{USER}> {A}', 'UOTHER')])
        self.assertEqual(len(await domain.scan(CFG, self.db, self.slack, preview=True)), 1)
        self.assertEqual(domain.setting(self.db, 'checkpoint'), '100')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM requests').fetchone()[0], 0)

    def test_format_changes_and_wrong_channel_fail_closed(self):
        for value in [{'content': []}, {'isError': True},
                      {'content': [{'type': 'text', 'text': json.dumps({'results': 'surprise'})}]},
                      json.loads(json.dumps(result([('101.1', A, USER)])).replace(CHANNEL, 'CWRONG'))]:
            with self.assertRaises(RuntimeError):
                domain.search_page(value, CHANNEL)


class Publishing(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = domain.database(self.root / 'state.sqlite3')
        with self.db:
            domain.put_setting(self.db, 'mode', 'post')
            domain.put_setting(self.db, 'posting_authorized_at', '1')
            domain.put_setting(self.db, 'enabled_at', '1')
            self.db.execute("INSERT INTO jobs(key,repo,number,head,base,status,directory,updated) "
                            "VALUES('key','envoy-ai/repo',1,'head','base','drafted',?,1)", (str(self.root),))
        (self.root / 'payload.json').write_text(json.dumps({'event': 'COMMENT', 'commit_id': 'head', 'body': 'Review', 'comments': []}))

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def job(self):
        return self.db.execute('SELECT * FROM jobs').fetchone()

    async def test_disabled_publishing_never_calls_github(self):
        for removed in ('posting_authorized_at', 'enabled_at'):
            with self.db:
                self.db.execute("DELETE FROM settings WHERE key=?", (removed,))
            with patch.object(domain, 'github', new_callable=AsyncMock) as gh:
                await domain.publish(CFG, self.db, self.job())
                gh.assert_not_called()

    async def test_draft_mode_never_posts(self):
        with self.db:
            domain.put_setting(self.db, 'mode', 'draft')
        with patch.object(domain, 'github', new_callable=AsyncMock) as gh:
            await domain.publish(CFG, self.db, self.job())
            gh.assert_not_called()

    async def test_changed_head_or_base_never_posts(self):
        for head, base in [('changed', 'base'), ('head', 'changed')]:
            with patch.object(domain, 'existing_review', new_callable=AsyncMock, return_value=None), \
                 patch.object(domain, 'github', new_callable=AsyncMock, return_value={
                     'state': 'open', 'head': {'sha': head}, 'base': {'sha': base}}) as gh:
                await domain.publish(CFG, self.db, self.job())
                self.assertEqual(gh.await_count, 1)
                self.assertEqual(self.job()['status'], 'superseded')

    async def test_closed_pr_is_superseded(self):
        with patch.object(domain, 'existing_review', new_callable=AsyncMock, return_value=None), \
             patch.object(domain, 'github', new_callable=AsyncMock, return_value={
                 'state': 'closed', 'head': {'sha': 'head'}, 'base': {'sha': 'base'}}):
            await domain.publish(CFG, self.db, self.job())
        self.assertEqual(self.job()['status'], 'superseded')

    async def test_server_completed_previous_post_is_not_reposted(self):
        with patch.object(domain, 'existing_review', new_callable=AsyncMock, return_value='https://github.com/review/1'), \
             patch.object(domain, 'github', new_callable=AsyncMock) as gh:
            await domain.publish(CFG, self.db, self.job())
            gh.assert_not_called()
            self.assertEqual(self.job()['status'], 'posted')

    async def test_disable_during_github_reads_prevents_post(self):
        async def get(endpoint_cfg, endpoint, *args):
            if endpoint == 'user':
                with self.db:
                    self.db.execute("DELETE FROM settings WHERE key='posting_authorized_at'")
                return {'login': 'spaaacy'}
            return {'state': 'open', 'head': {'sha': 'head'}, 'base': {'sha': 'base'}}
        with patch.object(domain, 'existing_review', new_callable=AsyncMock, return_value=None), \
             patch.object(domain, 'github', new_callable=AsyncMock, side_effect=get) as gh:
            await domain.publish(CFG, self.db, self.job())
            self.assertEqual(gh.await_count, 2)
            self.assertEqual(self.job()['status'], 'drafted')

    async def test_other_github_account_refuses_to_post(self):
        with patch.object(domain, 'existing_review', new_callable=AsyncMock, return_value=None), \
             patch.object(domain, 'github', new_callable=AsyncMock, side_effect=[
                 {'state': 'open', 'head': {'sha': 'head'}, 'base': {'sha': 'base'}}, {'login': 'someone'}]):
            with self.assertRaises(RuntimeError):
                await domain.publish(CFG, self.db, self.job())
        self.assertEqual(self.job()['status'], 'drafted')

    async def test_timeout_after_post_stays_uncertain_and_is_not_retried(self):
        with patch.object(domain, 'existing_review', new_callable=AsyncMock, return_value=None), \
             patch.object(domain, 'github', new_callable=AsyncMock, side_effect=[
                 {'state': 'open', 'head': {'sha': 'head'}, 'base': {'sha': 'base'}},
                 {'login': 'spaaacy'}, TimeoutError('lost response')]) as gh:
            with self.assertRaises(TimeoutError):
                await domain.publish(CFG, self.db, self.job())
            self.assertEqual(self.job()['status'], 'uncertain')
            await domain.publish(CFG, self.db, self.job())
            self.assertEqual(gh.await_count, 3)

    def test_diff_anchors_and_comment_only_exact_commit(self):
        diff = 'diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1,2 +1,3 @@\n same\n-old\n+new\n+extra\n'
        draft = {'status': 'ready', 'reason': '', 'body': 'Fix the issue.', 'comments': [
            {'path': 'a.py', 'line': 2, 'body': 'Blocking: new issue'},
            {'path': 'a.py', 'line': 1, 'body': 'Should fix: context'},
            {'path': 'a.py', 'line': 2, 'body': 'Related detail'}]}
        payload = domain.review_payload(draft, diff, 'abc', 'key')
        self.assertEqual(payload['event'], 'COMMENT')
        self.assertEqual(payload['commit_id'], 'abc')
        self.assertEqual(len(payload['comments']), 1)
        self.assertIn('Related detail', payload['comments'][0]['body'])
        self.assertIn('a.py:1', payload['body'])
        self.assertIn('<!-- slack-pr-review:key -->', payload['body'])

    def test_blocked_draft_is_never_a_payload(self):
        with self.assertRaises(RuntimeError):
            domain.review_payload({'status': 'blocked', 'reason': 'no tests', 'body': 'x', 'comments': []}, '', 'h', 'k')


class FakeContext:
    def __init__(self, run_dir, results):
        self.run_dir = run_dir
        self.cancel = __import__('threading').Event()
        self.results = list(results)
        self.tasks = []
        self.notes = []

    def run_agent(self, task):
        self.tasks.append(task)
        return self.results.pop(0)

    def note(self, text):
        self.notes.append(text)


PR_JSON = {'state': 'open', 'html_url': A, 'number': 2909, 'head': {'sha': 'h' * 40}, 'base': {'sha': 'b' * 40, 'ref': 'development',
           'repo': {'full_name': 'envoy-ai/envoyai-backend', 'ssh_url': 'git@x'}}}
DRAFT = {'status': 'ready', 'reason': '', 'body': 'Looks good, two nits.\nMore.', 'comments': []}


class Handle(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        old = patch.object(pr_plugin, 'OLD_DB', self.root / 'no-old.sqlite3')
        old.start()
        self.addCleanup(old.stop)
        reviews = patch.object(pr_plugin.engine, 'REVIEW_CHOICE_FILE', self.root / 'engine-reviews.json')
        reviews.start()
        self.addCleanup(reviews.stop)
        self.hub = Hub(HUB_CFG, state_dir=self.root / 'hub', with_slack=False)
        self.plugin = self.hub.plugins['pr_review']
        self.plugin.config['reviews_dir'] = str(self.root / 'reviews')  # never the real cache
        db = self.plugin.db()
        with db:
            domain.put_setting(db, 'enabled_at', '1')
            domain.put_setting(db, 'mode', 'draft')
            db.execute("INSERT INTO requests(message_ts,repo,number) VALUES ('101.1','envoy-ai/envoyai-backend',2909)")
        db.close()

    def tearDown(self):
        self.temp.cleanup()

    def job(self, attempt=1):
        db = self.plugin.db()
        try:
            queued = self.plugin.enqueue_queued(db)
        finally:
            db.close()
        job = queued[0] if queued else self.hub.store.jobs(plugin='pr_review')[0]
        job.attempt = attempt
        return job

    def run_handle(self, job, results, publish=None, pr=None):
        pr = pr or PR_JSON
        ctx = FakeContext(self.root / 'run', results)

        async def fake_prepare(cfg, pr, directory):
            (directory / 'checkout').mkdir(parents=True, exist_ok=True)
            return directory / 'checkout'

        async def fake_finish(pr, checkout, directory, key):
            payload = domain.review_payload(json.loads((directory / 'draft.json').read_text()), '', pr['head']['sha'], key)
            (directory / 'payload.json').write_text(json.dumps(payload))
            (directory / 'draft.md').write_text('Summary\n' + payload['body'] + '\n')  # as the real one writes
            return payload

        with patch.object(domain, 'github', new_callable=AsyncMock, return_value=pr), \
             patch.object(domain, 'prepare', side_effect=fake_prepare), \
             patch.object(domain, 'finish_review', side_effect=fake_finish), \
             patch.object(domain, 'publish', new_callable=AsyncMock, side_effect=publish) as pub, \
             patch.object(pr_plugin.engine, 'engine', return_value='codex'):
            outcome = asyncio.run(self.plugin._handle(job, ctx))
        return outcome, ctx, pub

    def domain_rows(self):
        db = self.plugin.db()
        try:
            return ([dict(r) for r in db.execute('SELECT * FROM jobs')], [dict(r) for r in db.execute('SELECT * FROM requests')])
        finally:
            db.close()

    def test_queued_requests_become_one_hub_job_each(self):
        db = self.plugin.db()
        try:
            self.assertEqual(len(self.plugin.enqueue_queued(db)), 1)
            self.assertEqual(self.plugin.enqueue_queued(db), [])
        finally:
            db.close()
        job = self.hub.store.jobs(plugin='pr_review')[0]
        self.assertEqual((job.title, job.priority), ('envoy-ai/envoyai-backend#2909', 30))

    def test_two_turns_resume_the_first_session_with_the_schema_on_one_engine(self):
        first = agent.AgentResult('codex', text='the review', session='codex:s1', tokens=10)
        second = agent.AgentResult('codex', text=json.dumps(DRAFT), session='codex:s1', structured=DRAFT, tokens=5)
        outcome, ctx, pub = self.run_handle(self.job(), [first, second])
        self.assertEqual(outcome.status, 'done', outcome.error)
        self.assertEqual(outcome.summary, 'drafted: Looks good, two nits.')
        self.assertEqual((outcome.link, outcome.tokens, outcome.engine), (A, 15, 'codex'))
        review, draft = ctx.tasks
        self.assertEqual((review.mode, review.engine, review.session, review.schema), ('review', 'codex', None, None))
        self.assertEqual((draft.engine, draft.session, draft.schema), ('codex', 'codex:s1', domain.SCHEMA))
        self.assertIn('Run $review', review.prompt)
        pub.assert_awaited_once()
        self.assertTrue(outcome.extra['resume_command'].endswith('/checkout && codex resume s1'))
        self.assertEqual(outcome.session, 'codex:s1')
        jobs, requests = self.domain_rows()
        self.assertEqual((jobs[0]['status'], jobs[0]['reviewer'], requests[0]['status']), ('drafted', 'codex', 'done'))

    def test_claude_gets_the_skills_inline_and_its_allow_list(self):
        first = agent.AgentResult('claude', text='the review', session='claude:s1')
        second = agent.AgentResult('claude', session='claude:s1', structured=DRAFT)
        claude = {"engine": "claude", "codex": {"model": "gpt-6-astra", "effort": "xhigh"},
                  "claude": {"model": "opus", "effort": "high"}}
        with patch.object(pr_plugin.engine, 'current', return_value=claude):
            ctx = FakeContext(self.root / 'run', [first, second])
            with patch.object(domain, 'github', new_callable=AsyncMock, return_value=PR_JSON), \
                 patch.object(domain, 'prepare', new_callable=AsyncMock, return_value=self.root), \
                 patch.object(domain, 'finish_review', new_callable=AsyncMock), \
                 patch.object(domain, 'publish', new_callable=AsyncMock):
                outcome = asyncio.run(self.plugin._handle(self.job(), ctx))
        self.assertEqual(outcome.status, 'done', outcome.error)
        review, draft = ctx.tasks
        self.assertIn('<skill name="review">', review.prompt)
        self.assertIn('<skill name="post-review">', draft.prompt)
        self.assertEqual(review.claude_settings, pr_plugin.CLAUDE_SETTINGS)
        self.assertEqual((review.engine, review.choice), ('claude', claude), "the reviews setting picks the engine")
        self.assertTrue(review.claude_allowed_tools)
        settings = json.loads(pr_plugin.CLAUDE_SETTINGS.read_text())
        for denied in ('Edit', 'Write', 'Bash(git push *)', 'Bash(gh api *)', 'Bash(gh pr review *)'):
            self.assertIn(denied, settings['permissions']['deny'])

    def test_disabled_reviews_are_cancelled_without_an_agent(self):
        job = self.job()
        db = self.plugin.db()
        domain.disable(db)
        db.close()
        outcome, ctx, pub = self.run_handle(job, [])
        self.assertEqual(outcome.status, 'cancelled')
        self.assertEqual(ctx.tasks, [])
        self.assertEqual(self.domain_rows()[1][0]['status'], 'skipped_disabled')

    def test_a_head_already_reviewed_is_not_reviewed_again(self):
        first = agent.AgentResult('codex', text='r', session='codex:s1')
        second = agent.AgentResult('codex', session='codex:s1', structured=DRAFT)
        self.run_handle(self.job(), [first, second])
        db = self.plugin.db()
        with db:
            db.execute("INSERT INTO requests(message_ts,repo,number) VALUES ('102.1','envoy-ai/envoyai-backend',2909)")
        db.close()
        outcome, ctx, _ = self.run_handle(self.job(), [])
        self.assertEqual(outcome.status, 'done')
        self.assertIn('already reviewed', outcome.summary)
        self.assertEqual(ctx.tasks, [])

    def test_an_unconfirmed_post_is_never_retried(self):
        key = domain.job_key('envoy-ai/envoyai-backend', 2909, 'h' * 40, 'b' * 40)
        db = self.plugin.db()
        with db:
            db.execute("INSERT INTO jobs(key,repo,number,head,base,status,directory,updated) "
                       "VALUES(?,?,?,?,?,'uncertain','/tmp/x',1)", (key, 'envoy-ai/envoyai-backend', 2909, 'h' * 40, 'b' * 40))
        db.close()
        outcome, ctx, _ = self.run_handle(self.job(attempt=2), [])
        self.assertEqual(outcome.status, 'failed')
        self.assertIn('never confirmed', outcome.error)
        self.assertEqual(ctx.tasks, [])

    def test_agent_failure_fails_the_review_and_a_retry_reviews_it_cleanly(self):
        job = self.job()
        outcome, _, _ = self.run_handle(job, [agent.AgentResult('codex', error='boom')])
        self.assertEqual(outcome.status, 'failed')
        jobs, requests = self.domain_rows()
        self.assertEqual((jobs[0]['status'], requests[0]['status']), ('failed', 'failed'))
        failed_dir = Path(jobs[0]['directory'])
        job.attempt = 2
        first = agent.AgentResult('codex', text='r', session='codex:s2')
        second = agent.AgentResult('codex', session='codex:s2', structured=DRAFT)
        outcome, ctx, _ = self.run_handle(job, [first, second])
        self.assertEqual(outcome.status, 'done', outcome.error)
        self.assertEqual(len(ctx.tasks), 2)
        self.assertTrue(any(p.name.startswith(failed_dir.name + '.failed-') for p in failed_dir.parent.iterdir()))

    def test_closed_pr_is_not_reviewed(self):
        with patch.object(domain, 'github', new_callable=AsyncMock, return_value={**PR_JSON, 'state': 'closed'}):
            outcome = asyncio.run(self.plugin._handle(self.job(), FakeContext(self.root, [])))
        self.assertEqual((outcome.status, self.domain_rows()[1][0]['status']), ('done', 'closed'))

    def test_interrupted_reviews_are_failed_on_start(self):
        db = self.plugin.db()
        with db:
            db.execute("UPDATE requests SET status='running'")
            db.execute("INSERT INTO jobs(key,repo,number,head,base,status,directory,updated) "
                       "VALUES('k','r',1,'h','b','reviewing','/tmp/x',1)")
        db.close()
        with patch.object(self.plugin, 'spawn'):
            self.plugin.start()
        jobs, requests = self.domain_rows()
        self.assertEqual((jobs[0]['status'], requests[0]['status']), ('failed', 'failed'))

    def test_slack_commands_cannot_authorize_posting(self):
        commands = self.plugin.commands()
        self.assertIn('terminal-only', commands['enable'](['post']))
        self.assertIn('draft mode', commands['enable'](['draft']))
        self.assertFalse(self.plugin.status()['posting_authorized'])
        self.assertIn('off', commands['disable']([]))
        self.assertFalse(self.plugin.status()['enabled'])



class Dependencies(unittest.TestCase):
    def test_review_checkout_gets_the_venv_linked_and_node_modules_copied(self):
        with tempfile.TemporaryDirectory() as tmp:
            local, checkout = Path(tmp) / "main", Path(tmp) / "checkout"
            (local / "node_modules" / "vitest").mkdir(parents=True)
            (local / "node_modules" / "vitest" / "index.js").write_text("ok")
            (local / ".venv").mkdir()
            checkout.mkdir()
            (checkout / "package.json").write_text("{}")
            asyncio.run(domain.reuse_dependencies(local, checkout))
            self.assertTrue((checkout / ".venv").is_symlink())
            self.assertFalse((checkout / "node_modules").is_symlink(), "a copy: vite refuses a link outside the checkout")
            self.assertEqual((checkout / "node_modules" / "vitest" / "index.js").read_text(), "ok")

    def test_a_repo_without_package_json_gets_no_node_modules(self):
        with tempfile.TemporaryDirectory() as tmp:
            local, checkout = Path(tmp) / "main", Path(tmp) / "checkout"
            (local / "node_modules").mkdir(parents=True)
            checkout.mkdir()
            asyncio.run(domain.reuse_dependencies(local, checkout))
            self.assertFalse((checkout / "node_modules").exists())


class BackendTests(unittest.TestCase):
    """A backend review checkout can run the touched tests: none of 17 backend reviews could before."""

    def layout(self, tmp):
        local, checkout, venv = Path(tmp) / "main", Path(tmp) / "checkout", Path(tmp) / "venvs" / "envoy-abc"
        site = venv / "lib" / "python3.12" / "site-packages"
        site.mkdir(parents=True)
        (venv / "bin").mkdir()
        (venv / "bin" / "python").write_text("")
        for folder in (local, local / "tms-ingestion", local / "evalkit", checkout, checkout / "tms-ingestion"):
            folder.mkdir(parents=True, exist_ok=True)
        (site / "envoy.pth").write_text(f"{local}\n")
        (site / "envoy-tms-ingestion.pth").write_text(f"{local / 'tms-ingestion'}\n")
        (site / "evalkit.pth").write_text(f"{local / 'evalkit'}\n")  # the PR's checkout has no evalkit folder
        (site / "other.pth").write_text("import something; something.go()\n/somewhere/else\n")
        (checkout / "pyproject.toml").write_text("")
        (local / "pyproject.toml").write_text("")
        return local, checkout, venv

    def test_the_checkout_gets_poetrys_environment_and_its_own_code_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            local, checkout, venv = self.layout(tmp)
            with patch.object(domain, "poetry_venv", new_callable=AsyncMock, return_value=venv):
                asyncio.run(domain.reuse_dependencies(local, checkout))
            self.assertEqual((checkout / ".venv").resolve(), venv.resolve())
            env = domain.test_env(local, checkout)
            self.assertEqual(env["ENVIRONMENT"], "test")
            self.assertEqual(env["PYTHONPATH"].split(":"), [str(checkout / "tms-ingestion"), str(checkout)],
                             "the main checkout's folders, moved into the review checkout, where they exist")

    def test_nothing_is_set_without_a_linked_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            local, checkout, _ = self.layout(tmp)
            self.assertEqual(domain.test_env(local, checkout), {})
            self.assertEqual(domain.test_env(None, checkout), {})

    def test_only_the_test_key_named_by_the_main_checkout_is_linked(self):
        with tempfile.TemporaryDirectory() as tmp:
            local, checkout, _ = self.layout(tmp)
            test_key, prod_key = "a" * 64, "b" * 64
            (local / "ejson-keys").mkdir()
            (local / "ejson-keys" / test_key).write_text("test private key")
            (local / "ejson-keys" / prod_key).write_text("production private key")
            (local / "secrets").mkdir()
            (local / "secrets" / "test.ejson").write_text(json.dumps({"_public_key": test_key}))
            (checkout / "secrets").mkdir()
            (checkout / "secrets" / "test.ejson").write_text(json.dumps({"_public_key": prod_key}))  # the PR's claim
            domain.link_test_key(local, checkout)
            self.assertEqual([path.name for path in (checkout / "ejson-keys").iterdir()], [test_key])
            self.assertFalse((checkout / "ejson-keys").is_symlink(), "never the folder: it holds every environment's key")

    def test_no_key_no_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            local, checkout, _ = self.layout(tmp)
            domain.link_test_key(local, checkout)
            self.assertFalse((checkout / "ejson-keys").exists())


REVIEW_URL = A + '#pullrequestreview-77'
NOW = 1_800_000_000.0


def stamp(seconds_ago):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(NOW - seconds_ago))


class SecondLook(unittest.TestCase):
    """Once the author answers a posted review and pushes, the PR gets one more look."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        old = patch.object(pr_plugin, 'OLD_DB', self.root / 'no-old.sqlite3')
        old.start()
        self.addCleanup(old.stop)
        self.hub = Hub(HUB_CFG, state_dir=self.root / 'hub', with_slack=False)
        self.plugin = self.hub.plugins['pr_review']
        self.cfg = self.plugin.domain_cfg()
        self.db = self.plugin.db()
        self.addCleanup(self.db.close)
        with self.db:
            domain.put_setting(self.db, 'enabled_at', '1')
            self.db.execute("INSERT INTO jobs(key,repo,number,head,base,status,directory,review_url,updated) "
                            "VALUES('k1','envoy-ai/envoyai-backend',2909,?,?,'posted','/tmp/x',?,?)",
                            ('a' * 40, 'b' * 40, REVIEW_URL, NOW - 3600))
        self.job = self.db.execute("SELECT * FROM jobs").fetchone()
        self.plugin.put('second_looks_since', NOW - 7200)  # switched on before this review was posted
        # What GitHub holds: the PR moved on an hour-old review, and the author replied half an hour ago.
        self.pr = {**PR_JSON, 'head': {'sha': 'c' * 40}, 'requested_reviewers': []}
        self.review = {'submitted_at': stamp(3600), 'body': 'Ready once the item below is fixed.\n<!-- slack-pr-review:k1 -->'}
        self.comments = [
            {'id': 1, 'pull_request_review_id': 77, 'path': 'a.py', 'line': 5, 'body': 'Should fix: it breaks',
             'user': {'login': 'spaaacy'}, 'created_at': stamp(3600)},
            {'id': 2, 'in_reply_to_id': 1, 'body': 'Fixed in abc123', 'user': {'login': 'steve'}, 'created_at': stamp(1800)},
        ]
        self.notes = []
        self.commit_age = 2400

    async def github(self, cfg, endpoint, *args):
        if endpoint.endswith('/pulls/2909'):
            return self.pr
        if endpoint.endswith('/reviews/77'):
            return self.review
        if '/pulls/2909/comments' in endpoint:
            return [self.comments]
        if '/issues/2909/comments' in endpoint:
            return [self.notes]
        if '/commits/' in endpoint:
            return {'commit': {'committer': {'date': stamp(self.commit_age)}}}
        raise AssertionError(endpoint)

    def due(self):
        with patch.object(domain, 'github', side_effect=self.github):
            return asyncio.run(domain.follow_up_due(self.cfg, self.job, NOW))

    def test_due_once_the_author_replied_and_pushed_and_both_went_quiet(self):
        self.assertEqual(self.due(), ('due', 'the author answered the review'))

    def test_waits_while_the_head_is_the_reviewed_one(self):
        self.pr['head']['sha'] = 'a' * 40
        self.assertEqual(self.due()[0], 'wait')

    def test_waits_for_an_answer(self):
        self.comments.pop()
        self.assertEqual(self.due(), ('wait', 'the author has not answered the review'))

    def test_the_owners_own_reply_is_not_an_answer(self):
        self.comments[1]['user']['login'] = 'spaaacy'
        self.assertEqual(self.due()[0], 'wait')

    def test_waits_while_the_author_is_still_pushing_or_replying(self):
        self.commit_age = 60
        self.assertEqual(self.due(), ('wait', 'the author is still pushing or answering'))
        self.commit_age = 2400
        self.comments[1]['created_at'] = stamp(120)
        self.assertEqual(self.due()[0], 'wait')

    def test_a_pr_comment_that_links_the_review_is_an_answer(self):
        self.comments.pop()
        self.notes.append({'body': f'Response to [this review]({REVIEW_URL}): fixed', 'user': {'login': 'myles'},
                           'created_at': stamp(1800)})
        self.assertEqual(self.due()[0], 'due')
        self.notes[0]['body'] = 'unrelated comment'
        self.assertEqual(self.due()[0], 'wait')

    def test_asking_for_the_review_again_is_enough(self):
        self.comments.pop()
        self.pr['requested_reviewers'] = [{'login': 'spaaacy'}]
        self.assertEqual(self.due(), ('due', 'the author asked for the review again'))

    def test_a_closed_pr_is_never_looked_at_again(self):
        self.pr['state'] = 'closed'
        self.assertEqual(self.due()[0], 'never')

    def queue(self, now=NOW):
        with patch.object(domain, 'github', side_effect=self.github):
            return asyncio.run(self.plugin.queue_second_looks(self.db, self.cfg, now))

    def test_queues_one_request_and_never_a_second(self):
        self.assertEqual(self.queue(), ['envoy-ai/envoyai-backend#2909'])
        rows = [dict(row) for row in self.db.execute("SELECT * FROM requests")]
        self.assertEqual([(row['source'], row['status']) for row in rows], [('followup', 'queued')])
        job = self.hub.store.jobs(plugin='pr_review')[0]
        self.assertTrue(job.payload['second_look'])
        self.assertIn('second look at', self.plugin.started_line(job))
        self.assertEqual(self.queue(NOW + 700), [], 'settled: this posted review has had its second look queued')
        # The second look itself, once posted, is not looked at again on its own.
        with self.db:
            self.db.execute("INSERT INTO jobs(key,repo,number,head,base,status,directory,review_url,updated) "
                            "VALUES('k2','envoy-ai/envoyai-backend',2909,?,?,'posted','/tmp/y',?,?)",
                            ('c' * 40, 'b' * 40, A + '#pullrequestreview-78', NOW + 800))
        self.assertEqual(self.queue(NOW + 1500), [])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 1)

    def test_is_asked_at_most_every_ten_minutes_and_not_at_all_when_switched_off(self):
        self.comments.pop()
        self.assertEqual(self.queue(), [])
        self.comments.append({'id': 2, 'in_reply_to_id': 1, 'body': 'Fixed', 'user': {'login': 'steve'}, 'created_at': stamp(1800)})
        self.assertEqual(self.queue(NOW + 60), [], 'looked a minute ago')
        self.plugin.config['second_look'] = False
        self.assertEqual(self.queue(NOW + 700), [])
        self.plugin.config['second_look'] = True
        self.assertEqual(self.queue(NOW + 1400), ['envoy-ai/envoyai-backend#2909'])

    def test_never_reaches_back_to_a_review_posted_before_it_was_switched_on(self):
        self.plugin.put('second_looks_since', None)  # first run ever: it starts counting from now
        self.assertEqual(self.queue(), [])
        self.assertEqual(self.plugin.get('second_looks_since'), NOW)
        self.assertEqual(self.queue(NOW + 700), [], 'the review above was posted an hour before that')

    def test_any_answered_re_review_is_a_second_look(self):
        with patch.object(domain, 'github', side_effect=self.github):
            text = asyncio.run(domain.earlier_review(self.cfg, self.db, 'envoy-ai/envoyai-backend', 2909, 'c' * 40))
        self.assertIn(domain.ANSWERED, text)
        self.comments.pop()
        with patch.object(domain, 'github', side_effect=self.github):
            unanswered = asyncio.run(domain.earlier_review(self.cfg, self.db, 'envoy-ai/envoyai-backend', 2909, 'c' * 40))
        self.assertNotIn(domain.ANSWERED, unanswered)

    def test_an_old_posted_review_is_left_alone(self):
        with self.db:
            self.db.execute("UPDATE jobs SET updated=?", (NOW - domain.FOLLOW_UP_WINDOW - 60,))
        self.assertEqual(self.queue(), [])

    def test_the_queued_job_runs_as_a_second_look(self):
        self.plugin.config['reviews_dir'] = str(self.root / 'reviews')
        self.assertEqual(self.queue(), ['envoy-ai/envoyai-backend#2909'])
        job = self.hub.store.jobs(plugin='pr_review')[0]
        first = agent.AgentResult('codex', text='the review', session='codex:s1')
        second = agent.AgentResult('codex', session='codex:s1', structured=DRAFT)
        ctx = FakeContext(self.root / 'run', [first, second])

        async def fake_prepare(cfg, pr, directory):
            (directory / 'checkout').mkdir(parents=True, exist_ok=True)
            return directory / 'checkout'

        with patch.object(domain, 'github', side_effect=self.github), \
             patch.object(domain, 'prepare', side_effect=fake_prepare), \
             patch.object(domain, 'finish_review', new_callable=AsyncMock), \
             patch.object(domain, 'publish', new_callable=AsyncMock), \
             patch.object(pr_plugin.engine, 'engine', return_value='codex'):
            outcome = asyncio.run(self.plugin._handle(job, ctx))
        self.assertEqual(outcome.status, 'done', outcome.error)
        self.assertIn('This is a second look', ctx.tasks[0].prompt)
        self.assertIn('Reply from steve', ctx.tasks[0].prompt)

    def test_the_reviewer_is_handed_the_earlier_review_with_its_replies(self):
        with patch.object(domain, 'github', side_effect=self.github):
            text = asyncio.run(domain.earlier_review(self.cfg, self.db, 'envoy-ai/envoyai-backend', 2909, 'c' * 40))
            same_head = asyncio.run(domain.earlier_review(self.cfg, self.db, 'envoy-ai/envoyai-backend', 2909, 'a' * 40))
        self.assertIsNone(same_head)
        self.assertIn('Finding 1, on a.py:5', text)
        self.assertIn('Should fix: it breaks', text)
        self.assertIn('Reply from steve', text)
        self.assertNotIn('slack-pr-review', text)
        pr = {**PR_JSON, 'head': {'sha': 'c' * 40}}
        for engine_name in ('claude', 'codex'):
            prompt = domain.review_prompt(engine_name, pr, text, second_look=True)
            self.assertIn('<earlier-review>', prompt)
            self.assertIn('This is a second look', prompt)
            self.assertNotIn('This is a second look', domain.review_prompt(engine_name, pr, text))
            self.assertNotIn('earlier-review', domain.review_prompt(engine_name, pr))


class Migration(unittest.TestCase):
    def test_old_queue_is_copied_once_without_the_old_reviewer_choice(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            old = domain.database(root / 'old.sqlite3')
            with old:
                domain.put_setting(old, 'checkpoint', '123')
                domain.put_setting(old, 'reviewer', 'claude')
                old.execute("INSERT INTO requests(message_ts,repo,number,status) VALUES ('1.1','r',1,'done')")
            with patch.object(pr_plugin, 'OLD_DB', root / 'old.sqlite3'):
                hub = Hub(HUB_CFG, state_dir=root / 'hub', with_slack=False)
                db = hub.plugins['pr_review'].db()
                self.assertEqual(domain.setting(db, 'checkpoint'), '123')
                self.assertIsNone(domain.setting(db, 'reviewer'))
                self.assertEqual(db.execute('SELECT status FROM requests').fetchone()[0], 'done')
                with db:
                    domain.put_setting(db, 'checkpoint', '456')
                db.close()
                db = hub.plugins['pr_review'].db()
                self.assertEqual(domain.setting(db, 'checkpoint'), '456')  # copied once, never again
                db.close()
            old.close()

    def test_first_hub_start_copies_the_queue_again_then_never(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            old = domain.database(root / 'old.sqlite3')
            with old:
                domain.put_setting(old, 'checkpoint', '1')
            with patch.object(pr_plugin, 'OLD_DB', root / 'old.sqlite3'):
                hub = Hub(HUB_CFG, state_dir=root / 'hub', with_slack=False)
                plugin = hub.plugins['pr_review']
                plugin.status()  # an offline read before cutover copies the queue as it was
                with old:
                    domain.put_setting(old, 'checkpoint', '2')  # the old runner kept going
                with patch.object(plugin, 'spawn'):
                    plugin.start()
                db = plugin.db()
                self.assertEqual(domain.setting(db, 'checkpoint'), '2')
                with db:
                    domain.put_setting(db, 'checkpoint', '3')
                db.close()
                with patch.object(plugin, 'spawn'):
                    plugin.start()
                db = plugin.db()
                self.assertEqual(domain.setting(db, 'checkpoint'), '3')
                db.close()
            old.close()

    def test_enable_post_needs_authorization(self):
        with tempfile.TemporaryDirectory() as root:
            db = domain.database(Path(root) / 's.sqlite3')
            with self.assertRaises(ValueError):
                domain.enable(db, 'post', False)
            with db:
                db.execute("INSERT INTO requests(message_ts,repo,number) VALUES ('1.1','r',1)")
            domain.enable(db, 'post', True)
            self.assertEqual(db.execute('SELECT status FROM requests').fetchone()[0], 'skipped_before_activation')
            self.assertTrue(domain.setting(db, 'posting_authorized_at'))
            db.close()

    def test_skill_text_drops_frontmatter(self):
        text = domain.skill_text('review')
        self.assertFalse(text.startswith('---'))
        self.assertIn('$ARGUMENTS', text)


if __name__ == '__main__':
    unittest.main()


class FakeActions:
    def __init__(self):
        self.offered = []

    def button(self, plugin, name, label, args, *, style=None, confirm=None):
        self.offered.append((plugin, name, label, args, style, confirm))
        return {'type': 'button', 'action_id': f'act:{name}', 'value': name}

    @staticmethod
    def blocks(text, buttons):
        return [{'type': 'section', 'text': {'type': 'mrkdwn', 'text': text}}, {'type': 'actions', 'elements': buttons}]


class FakeSlack:
    web = object()
    bot_dm = 'D1'

    def __init__(self):
        self.posts = []

    def post_markdown(self, channel, text, thread_ts=None, *, as_user=False, blocks=None):
        self.posts.append({'channel': channel, 'text': text, 'thread_ts': thread_ts, 'blocks': blocks})
        return [f'ts{len(self.posts)}']

    def post(self, channel, text, thread_ts=None, **kw):
        self.posts.append({'channel': channel, 'text': text, 'thread_ts': thread_ts})
        return f'ts{len(self.posts)}'

    def dm_owner(self, text, thread_ts=None):
        return self.post(self.bot_dm, text, thread_ts)


class CheckOff(unittest.TestCase):
    """The owner's check mark on a #devs message once they approved every PR it asked them for."""
    NOW = 1_796_000_000.0
    CHANNEL = 'C0B2JHDCQ6M'
    tearDown = Handle.tearDown

    def setUp(self):
        Handle.setUp(self)
        self.slack = self.hub.slack = FakeSlack()
        self.slack.user_web = object()
        self.slack.reactions, self.slack.answer = [], 'added'

        def add_reaction(channel, ts, name, *, as_user=False):
            self.slack.reactions.append((channel, ts, name, as_user))
            return self.slack.answer

        self.slack.add_reaction = add_reaction
        db = self.plugin.db()
        with db:
            db.execute("DELETE FROM requests")
        db.close()
        self.prs = {}

    def ask(self, ts, *numbers, source=None):
        db = self.plugin.db()
        with db:
            for number in numbers:
                db.execute("INSERT INTO requests(message_ts,repo,number,source) VALUES (?,?,?,?)",
                           (ts, 'envoy-ai/envoyai-backend', number, source))
        db.close()

    def look(self, now=None):
        async def approvals(cfg, prs):
            found = {pr: self.prs[pr[1]] for pr in prs}
            if any(isinstance(value, Exception) for value in found.values()):
                raise next(value for value in found.values() if isinstance(value, Exception))
            return found

        self.plugin._approvals_at = 0.0
        db = self.plugin.db()
        try:
            with patch.object(domain, 'approvals', side_effect=approvals):
                return asyncio.run(self.plugin.check_off(db, self.plugin.domain_cfg(), now or self.NOW))
        finally:
            db.close()

    def test_checks_once_every_pr_in_the_message_is_approved(self):
        ts = f'{self.NOW - 3600:.6f}'
        self.ask(ts, 1, 2)
        self.prs = {1: ('OPEN', self.NOW - 60), 2: ('OPEN', None)}
        self.assertEqual(self.look(), [], 'one of the two still waits')
        self.prs[2] = ('MERGED', self.NOW)
        self.assertEqual(self.look(), [ts])
        self.assertEqual(self.slack.reactions, [(self.CHANNEL, ts, 'white_check_mark', True)])
        self.assertEqual(self.look(), [], 'checked off once')
        self.assertEqual(len(self.slack.reactions), 1)

    def test_what_is_not_an_approval(self):
        old, shut, dm, stale = (f'{self.NOW - s:.6f}' for s in (15 * 86400, 900, 800, 700))
        self.ask(old, 1)
        self.ask(shut, 2)
        self.ask(dm, 3, source='dm')
        self.ask(stale, 4)
        self.prs = {1: ('OPEN', self.NOW), 2: ('CLOSED', None), 3: ('OPEN', self.NOW), 4: ('OPEN', self.NOW - 5000)}
        self.assertEqual(self.look(), [], 'too old, closed unapproved, a !review, approved before the message')
        self.assertEqual(self.slack.reactions, [])
        self.prs[4] = ('OPEN', self.NOW)
        self.assertEqual(self.look(), [stale])

    def test_a_pr_closed_unapproved_does_not_hold_back_the_approved_one(self):
        ts = f'{self.NOW - 3600:.6f}'
        self.ask(ts, 1, 2)
        self.prs = {1: ('MERGED', self.NOW - 60), 2: ('CLOSED', None)}
        self.assertEqual(self.look(), [ts])

    def test_trouble_is_tried_again_and_never_blocks_another_message(self):
        broken, fine = f'{self.NOW - 900:.6f}', f'{self.NOW - 800:.6f}'
        self.ask(broken, 1)
        self.ask(fine, 2)
        self.prs = {1: RuntimeError('gone'), 2: ('OPEN', self.NOW)}
        self.slack.answer = 'ratelimited'
        self.assertEqual(self.look(), [])
        self.slack.answer = 'added'
        self.assertEqual(self.look(), [fine])
        self.prs[1] = ('OPEN', self.NOW)
        self.slack.answer = 'already_reacted'  # the owner got there first
        self.look()
        count = len(self.slack.reactions)
        self.look()
        self.assertEqual(len(self.slack.reactions), count, 'settled')
        self.slack.user_web = None
        self.ask(f'{self.NOW - 10:.6f}', 2)
        self.assertEqual(self.look(), [], 'never as the bot')

    def test_reads_the_last_verdict_per_pr(self):
        def node(state, *verdicts):
            return {'pullRequest': {'state': state, 'reviews': {'nodes': [
                {'state': verdict, 'submittedAt': '2026-11-25T20:58:35Z'} for verdict in verdicts]}}}
        answer = {'data': {'p0': node('MERGED', 'APPROVED'), 'p1': node('OPEN', 'CHANGES_REQUESTED'),
                           'p2': node('OPEN', 'DISMISSED'), 'p3': node('OPEN')}}
        prs = [('envoy-ai/envoyai-backend', n) for n in range(4)]
        with patch.object(domain, 'github', new_callable=AsyncMock, return_value=answer) as gh:
            found = asyncio.run(domain.approvals(self.plugin.domain_cfg(), prs))
        self.assertEqual([found[pr] for pr in prs],
                         [('MERGED', 1795640315.0), ('OPEN', None), ('OPEN', None), ('OPEN', None)])
        self.assertIn('login=', gh.call_args.args[-1])


class DraftButtons(Handle):
    def setUp(self):
        super().setUp()
        self.hub.slack = FakeSlack()
        self.hub.actions = FakeActions()

    def drafted(self):
        first = agent.AgentResult('codex', text='the review', session='codex:s1')
        second = agent.AgentResult('codex', text=json.dumps(DRAFT), session='codex:s1', structured=DRAFT)
        outcome, _, _ = self.run_handle(self.job(), [first, second])
        return outcome

    def test_draft_mode_dms_the_draft_with_post_and_skip(self):
        outcome = self.drafted()
        self.assertEqual(outcome.extra['review_status'], 'drafted')
        headline, draft = self.hub.slack.posts
        self.assertEqual((headline['channel'], headline['thread_ts']), ('D1', None))
        self.assertIn('envoy-ai/envoyai-backend#2909', headline['text'])
        self.assertEqual(draft['thread_ts'], 'ts1')
        self.assertIn('Looks good, two nits.', draft['text'])
        names = [(o[1], o[2], o[4]) for o in self.hub.actions.offered]
        self.assertEqual(names, [('post', 'Post this review', 'primary'), ('skip', 'Skip', None)])
        self.assertEqual(self.hub.actions.offered[0][3]['review_key'], outcome.extra['review_key'])
        self.assertIn('envoy-ai/envoyai-backend#2909', self.hub.actions.offered[0][5])

    def test_post_mode_with_authorization_offers_nothing(self):
        db = self.plugin.db()
        with db:
            domain.put_setting(db, 'mode', 'post')
            domain.put_setting(db, 'posting_authorized_at', '1')
        db.close()

        async def posts(cfg, db, job, approved=False):
            domain.update_job(db, job['key'], 'posted', review_url='https://github.com/r/1')

        first = agent.AgentResult('codex', text='the review', session='codex:s1')
        second = agent.AgentResult('codex', text=json.dumps(DRAFT), session='codex:s1', structured=DRAFT)
        self.run_handle(self.job(), [first, second], publish=posts)
        self.assertEqual((self.hub.slack.posts, self.hub.actions.offered), ([], []))

    def tap(self, name, key):
        job = Job(id='j', plugin='pr_review', title='t', priority=35, status='running', created=0,
                  payload={'action': name, 'args': {'review_key': key, 'pr': 'repo#2909', 'url': A},
                           'reply': {'channel': 'D1', 'thread_ts': 'ts1'}})
        return self.plugin.act(name, job.payload['args'], job, None)

    def test_post_goes_through_publish_with_the_one_review_approval(self):
        key = self.drafted().extra['review_key']
        calls = []

        async def fake_publish(cfg, db, job, approved=False):
            calls.append((job['key'], approved))
            domain.update_job(db, job['key'], 'posted', review_url='https://github.com/r/9')

        with patch.object(domain, 'publish', side_effect=fake_publish):
            out = self.tap('post', key)
        self.assertEqual(calls, [(key, True)])
        self.assertEqual((out.status, out.link), ('done', 'https://github.com/r/9'))
        self.assertIn('review posted', self.hub.slack.posts[-1]['text'])
        with patch.object(domain, 'publish', side_effect=fake_publish):
            again = self.tap('post', key)
        self.assertIn('already posted', again.summary)
        self.assertEqual(len(calls), 1)

    def test_post_keeps_every_publish_guard(self):
        key = self.drafted().extra['review_key']
        changed = dict(PR_JSON, head={'sha': 'x' * 40})
        with patch.object(domain, 'github', new_callable=AsyncMock, return_value=changed), \
             patch.object(domain, 'existing_review', new_callable=AsyncMock, return_value=None):
            out = self.tap('post', key)
        self.assertIn('PR changed', out.summary)
        self.assertEqual(self.domain_rows()[0][0]['status'], 'superseded')

    def test_skip_marks_the_draft_and_posts_nothing(self):
        key = self.drafted().extra['review_key']
        with patch.object(domain, 'publish', new_callable=AsyncMock) as pub:
            out = self.tap('skip', key)
        pub.assert_not_called()
        self.assertIn('skipped', out.summary)
        self.assertEqual(self.domain_rows()[0][0]['status'], 'skipped')


class DirectReview(DraftButtons):
    """`!review` from the bot's DM: the same review job, even while the #devs pickup is off."""

    def dm_rows(self):
        return [r for r in self.domain_rows()[1] if r['source'] == 'dm']

    def direct_job(self):
        return next(j for j in self.hub.store.jobs(plugin='pr_review') if j.payload.get('direct'))

    def reviewed(self):
        first = agent.AgentResult('codex', text='the review', session='codex:s1')
        second = agent.AgentResult('codex', text=json.dumps(DRAFT), session='codex:s1', structured=DRAFT)
        return self.run_handle(self.direct_job(), [first, second])[0]

    def test_a_link_queues_one_direct_review_and_says_where_the_draft_goes(self):
        reply = self.plugin.cmd_review([f'<{A}>', 'backend#2909'])
        self.assertTrue(reply.startswith('on it: envoyai-backend#2909 on codex'), reply)
        self.assertIn('the draft comes back here', reply)
        self.assertEqual([(r['repo'], r['number'], r['source']) for r in self.dm_rows()],
                         [('envoy-ai/envoyai-backend', 2909, 'dm')], 'the same PR twice is one review')
        job = self.direct_job()
        self.assertEqual((job.title, job.payload['url']), ('envoy-ai/envoyai-backend#2909', A))

    def test_the_control_command_reaches_it(self):
        from hub.core import controls
        self.assertIn('on it: envoyai-web#853', controls.run_command(self.hub, ['review', B]))
        self.assertIn('!review', controls.HELP)

    def test_unreadable_words_queue_nothing(self):
        self.assertIn('which PR', self.plugin.cmd_review([]))
        reply = self.plugin.cmd_review([A, '2909'])
        self.assertIn("couldn't read 2909", reply)
        self.assertEqual(self.dm_rows(), [])
        self.assertEqual([j for j in self.hub.store.jobs(plugin='pr_review') if j.payload.get('direct')], [])

    def test_it_runs_while_the_devs_pickup_is_off_and_the_draft_comes_back_with_buttons(self):
        db = self.plugin.db()
        domain.disable(db)
        db.close()
        self.plugin.cmd_review([A])
        outcome = self.reviewed()
        self.assertEqual((outcome.status, outcome.extra['review_status']), ('done', 'drafted'), outcome.error)
        headline, draft = self.hub.slack.posts  # the draft DM and its thread, nothing more
        self.assertIn('Review draft for', headline['text'])
        self.assertEqual([o[1] for o in self.hub.actions.offered], ['post', 'skip'])

    def test_a_head_already_reviewed_answers_in_the_dm(self):
        self.plugin.cmd_review([A])
        self.reviewed()
        self.hub.slack.posts.clear()
        self.plugin.cmd_review([A])
        job = [j for j in self.hub.store.jobs(plugin='pr_review') if j.payload.get('direct')][0]
        outcome, ctx, _ = self.run_handle(job, [])
        self.assertIn('already reviewed', outcome.summary)
        self.assertEqual(ctx.tasks, [])
        (line,) = self.hub.slack.posts
        self.assertEqual(line['channel'], 'D1')
        self.assertTrue(line['text'].startswith('envoy-ai/envoyai-backend#2909: already reviewed'))

    def test_a_failed_direct_review_answers_in_the_dm(self):
        self.plugin.cmd_review([A])
        outcome, _, _ = self.run_handle(self.direct_job(), [agent.AgentResult('codex', error='boom')])
        self.assertEqual(outcome.status, 'failed')
        (line,) = self.hub.slack.posts
        self.assertIn('review failed: codex produced no completed review: boom', line['text'])

    def in_thread(self, words):
        from hub.core import controls
        token = controls.COMMAND_THREAD.set({'channel': 'D1', 'thread_ts': '500.1'})
        try:
            return self.plugin.cmd_review(words)
        finally:
            controls.COMMAND_THREAD.reset(token)

    def test_from_slack_the_draft_lands_under_the_review_message(self):
        self.in_thread([A])
        self.reviewed()
        buttons, draft = self.hub.slack.posts
        self.assertEqual((buttons['channel'], buttons['thread_ts']), ('D1', '500.1'))
        self.assertEqual(buttons['text'], "draft's ready, posting is off. it's below")
        self.assertEqual(draft['thread_ts'], '500.1')
        self.assertIn('Looks good, two nits.', draft['text'])

    def test_from_slack_the_outcome_is_one_short_line_in_the_thread(self):
        self.in_thread([A])

        async def posted(cfg, db, job, approved=False):
            domain.update_job(db, job['key'], 'posted', review_url=A + '#pullrequestreview-1')

        first = agent.AgentResult('codex', text='the review', session='codex:s1')
        long_body = dict(DRAFT, body='Ready once the ticket and the code agree on two points; ' * 10)
        second = agent.AgentResult('codex', text='x', session='codex:s1', structured=long_body)
        self.run_handle(self.direct_job(), [first, second], publish=posted)
        (line,) = self.hub.slack.posts
        self.assertEqual((line['channel'], line['thread_ts']), ('D1', '500.1'))
        self.assertEqual(line['text'], f'posted, <{A}#pullrequestreview-1|see it on GitHub>')

    def test_brief_never_carries_the_review(self):
        from hub.core.store import JobResult
        failed = JobResult('failed', error='codex produced no completed review: boom\ntraceback...')
        self.assertEqual(pr_plugin.brief(failed), 'review failed: codex produced no completed review: boom')
        moved = JobResult('done', summary='not posted, the PR changed...: long review text', link=A,
                          extra={'review_status': 'superseded'})
        self.assertNotIn('long review text', pr_plugin.brief(moved))

    def test_a_devs_tag_while_off_is_still_cancelled_quietly(self):
        job = self.job()  # the #devs tag from setUp
        db = self.plugin.db()
        domain.disable(db)
        db.close()
        outcome, ctx, _ = self.run_handle(job, [])
        self.assertEqual((outcome.status, ctx.tasks, self.hub.slack.posts), ('cancelled', [], []))


class MovedDuringReview(Handle):
    """A PR that gets a push, or a merge of its base, while it is being reviewed: one more review on its own."""

    MOVED = dict(PR_JSON, head={'sha': 'n' * 40})

    def setUp(self):
        super().setUp()
        self.hub.slack = FakeSlack()
        self.hub.actions = FakeActions()
        db = self.plugin.db()
        with db:
            domain.put_setting(db, 'mode', 'post')
            domain.put_setting(db, 'posting_authorized_at', '1')
        db.close()

    @staticmethod
    async def dropped(cfg, db, job, approved=False):
        domain.update_job(db, job['key'], 'superseded', error='PR changed or closed while it was reviewed; no comment posted')

    @staticmethod
    async def posted(cfg, db, job, approved=False):
        domain.update_job(db, job['key'], 'posted', review_url=A + '#pullrequestreview-2')

    def turns(self):
        return [agent.AgentResult('codex', text='the review', session='codex:s1'),
                agent.AgentResult('codex', text=json.dumps(DRAFT), session='codex:s1', structured=DRAFT)]

    def rerun_job(self):
        return next(j for j in self.hub.store.jobs(plugin='pr_review') if j.payload.get('rerun'))

    def test_the_request_goes_back_in_the_queue_under_a_job_of_its_own(self):
        outcome, _, _ = self.run_handle(self.job(), self.turns(), publish=self.dropped)
        self.assertEqual(outcome.status, 'done', outcome.error)
        self.assertTrue(outcome.extra['reviewing_again'])
        self.assertFalse(outcome.extra['moved_twice'])
        self.assertTrue(outcome.summary.startswith('not posted, the PR changed during the review; reviewing it again'))
        jobs, requests = self.domain_rows()
        self.assertEqual((jobs[0]['status'], requests[0]['status']), ('superseded', 'queued'))
        first, again = sorted(self.hub.store.jobs(plugin='pr_review'), key=lambda j: bool(j.payload.get('rerun')))
        self.assertEqual((first.payload['rerun'], again.payload['rerun']), (False, True))
        self.assertEqual(again.payload['request_id'], first.payload['request_id'], 'the same request, not a new one')
        db = self.plugin.db()
        try:
            self.assertEqual(self.plugin.enqueue_queued(db), [], 'the queued request is not picked up a third time')
        finally:
            db.close()
        self.assertEqual(self.hub.slack.posts, [], 'a #devs tag is still told nothing while a review is on the way')

    def test_the_second_review_runs_at_the_new_commit_and_posts(self):
        self.run_handle(self.job(), self.turns(), publish=self.dropped)
        outcome, ctx, _ = self.run_handle(self.rerun_job(), self.turns(), publish=self.posted, pr=self.MOVED)
        self.assertEqual((outcome.status, outcome.extra['review_status']), ('done', 'posted'), outcome.error)
        self.assertIn('n' * 12, ctx.notes[0])
        jobs, requests = self.domain_rows()
        self.assertEqual(sorted((j['head'][0], j['status']) for j in jobs), [('h', 'superseded'), ('n', 'posted')])
        self.assertEqual(requests[0]['status'], 'done')

    def test_a_pr_that_moves_again_is_not_chased_and_the_owner_is_told(self):
        self.run_handle(self.job(), self.turns(), publish=self.dropped)
        outcome, _, _ = self.run_handle(self.rerun_job(), self.turns(), publish=self.dropped, pr=self.MOVED)
        self.assertTrue(outcome.extra['moved_twice'])
        self.assertFalse(outcome.extra['reviewing_again'])
        self.assertEqual(len(self.hub.store.jobs(plugin='pr_review')), 2, 'no third review')
        self.assertEqual(self.domain_rows()[1][0]['status'], 'done')
        (line,) = self.hub.slack.posts
        self.assertEqual(line['channel'], 'D1')
        self.assertTrue(line['text'].startswith('envoy-ai/envoyai-backend#2909: the PR changed during the review, '
                                                'so nothing got posted'), line['text'])
        self.assertIn('`!review` it when it settles', line['text'])

    def test_a_pr_that_merged_or_closed_during_the_review_is_left_alone(self):
        with patch.object(self.plugin, 'still_open', new_callable=AsyncMock, return_value=False):
            outcome, _, _ = self.run_handle(self.job(), self.turns(), publish=self.dropped)
        self.assertFalse(outcome.extra['reviewing_again'])
        self.assertTrue(outcome.summary.startswith('not posted, the PR changed or closed during the review'))
        self.assertEqual(len(self.hub.store.jobs(plugin='pr_review')), 1)
        self.assertEqual(self.domain_rows()[1][0]['status'], 'done')
        self.assertEqual(self.hub.slack.posts, [])

    def test_still_open_reads_the_pr_and_an_unreadable_one_is_not_reviewed_again(self):
        request = {'repo': 'envoy-ai/envoyai-backend', 'number': 2909}
        cfg = self.plugin.domain_cfg()
        for answer, expected in ((PR_JSON, True), (dict(PR_JSON, state='closed'), False)):
            with patch.object(domain, 'github', new_callable=AsyncMock, return_value=answer):
                self.assertIs(asyncio.run(self.plugin.still_open(request, cfg)), expected)
        with patch.object(domain, 'github', new_callable=AsyncMock, side_effect=RuntimeError('gh is down')):
            self.assertIs(asyncio.run(self.plugin.still_open(request, cfg)), False)

    def test_a_review_asked_for_in_the_dm_says_it_is_being_reviewed_again(self):
        self.plugin.cmd_review([A])
        job = next(j for j in self.hub.store.jobs(plugin='pr_review') if j.payload.get('direct'))
        self.run_handle(job, self.turns(), publish=self.dropped)
        (line,) = self.hub.slack.posts
        self.assertIn("so it's being reviewed again at the new commit", line['text'])
        again = self.rerun_job()
        self.assertTrue(again.payload['direct'], 'its outcome still answers where the review was asked for')
        self.assertIsNone(self.plugin.started_line(again))

    def test_the_started_line_says_why_it_is_reviewing_again(self):
        self.run_handle(self.job(), self.turns(), publish=self.dropped)
        line = self.plugin.started_line(self.rerun_job())
        self.assertIn('again: it changed during the first review', line)

    def test_a_posted_review_queues_nothing(self):
        outcome, _, _ = self.run_handle(self.job(), self.turns(), publish=self.posted)
        self.assertFalse(outcome.extra['reviewing_again'])
        self.assertEqual(len(self.hub.store.jobs(plugin='pr_review')), 1)


class ApprovedPublish(Publishing):
    async def test_an_approved_post_skips_only_the_mode_and_authorization_checks(self):
        with self.db:
            domain.put_setting(self.db, 'mode', 'draft')
            self.db.execute("DELETE FROM settings WHERE key='posting_authorized_at'")
        responses = [None, {'state': 'open', 'head': {'sha': 'head'}, 'base': {'sha': 'base'}},
                     {'login': 'spaaacy'}, {'html_url': 'https://github.com/r/5'}]
        with patch.object(domain, 'existing_review', new_callable=AsyncMock, return_value=None), \
             patch.object(domain, 'github', new_callable=AsyncMock, side_effect=responses[1:]):
            await domain.publish(CFG, self.db, self.job())
            self.assertEqual(self.job()['status'], 'drafted')  # not approved: draft mode still blocks
            await domain.publish(CFG, self.db, self.job(), approved=True)
        self.assertEqual((self.job()['status'], self.job()['review_url']), ('posted', 'https://github.com/r/5'))
