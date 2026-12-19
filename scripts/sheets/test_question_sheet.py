"""Test of question_sheet.py, only through its CLI.

Everything is built in a temporary directory: a fake local root, a fake global
rules file, a local configuration file and fake git repos (series, core,
wrapper, source). The real repos are never touched and GIT_DIR is never set.

The documents, the tags, the words and the configuration the tool is given are
data, not code: they are read from fixtures/question_sheet.json inside the
opened bundle folder named by the environment variable SHEET_TOOLS_BUNDLE.

Run: SHEET_TOOLS_BUNDLE=<folder> python -I test_question_sheet.py -v
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BUNDLE_ENV = 'SHEET_TOOLS_BUNDLE'


def load_data():
    """The fixtures of this test. Without the bundle folder the test fails, naming the variable."""
    bundle = os.environ.get(BUNDLE_ENV)
    if not bundle:
        raise RuntimeError('%s is not set: point it at the opened bundle folder' % BUNDLE_ENV)
    with open(Path(bundle) / 'fixtures' / 'question_sheet.json', encoding='utf-8') as f:
        data = json.load(f)
    # a key ending in _bytes is read as bytes
    return {k: (v.encode('utf-8') if k.endswith('_bytes') else v) for k, v in data.items()}


D = load_data()

SHEET_TOOL = Path(__file__).resolve().parent / 'question_sheet.py'
TBD = D['not_yet']
ROW = re.compile(D['row_pattern'])
TAG = re.compile(r'\(([^()]*)\)\s*$')


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def read_bytes(path):
    return Path(path).read_bytes()


def decision(did, files, questions):
    body = D['decision_template'] % (did, files)
    return body + ''.join(D['question_line'] % q for q in questions)


def build_config(local, global_md, series, core, wrapper, source):
    """The local configuration the tool reads: the paths of this temporary tree, and the tables of the fixtures."""
    return {
        'paths': {
            'repos_root': str(local),
            'project_rules': str(local / D['project_rules_file']),
            'global_rules': str(global_md),
            'workflow_doc': str(local / D['docs_dir'] / D['workflow_file']),
            'test_rules': str(local / D['config_dir'] / D['rules_dir'] / D['test_rules_file']),
            'skills_dir': str(local / D['config_dir'] / D['skills_dir']),
            'source_tree': str(source),
        },
        'repos': {
            'series': {'clone': str(series)},
            'core': {'clone': str(core)},
            'wrapper': {'clone': str(wrapper)},
        },
        'tools': {'question_sheet': D['config']},
    }


# ---------------------------------------------------------------- fixtures
PROJECT_RULES = D['project_rules']

GLOBAL_RULES = D['global_rules']

WORKFLOW_DOC = D['workflow_doc']

TEST_RULES = D['test_rules']

SKILLS = {
    D['skill_hook']: D['skill_hook_doc'],
    D['skill_export']: D['skill_export_doc'],
    D['skill_regression']: D['skill_regression_doc'],
    D['skill_release']: D['skill_release_doc'],
    D['skill_measure']: D['skill_measure_doc'],
}


class QuestionSheetTest(unittest.TestCase):
    def setUp(self):
        try:
            self.td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        except TypeError:  # python < 3.10
            self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self._cleanup)
        self.tmp = Path(self.td.name)
        self.n_out = 0

        self.local = self.tmp / 'local'
        write(self.local / D['project_rules_file'], PROJECT_RULES)
        write(self.local / D['docs_dir'] / D['workflow_file'], WORKFLOW_DOC)
        write(self.local / D['config_dir'] / D['rules_dir'] / D['test_rules_file'], TEST_RULES)
        for name, text in SKILLS.items():
            write(self.local / D['config_dir'] / D['skills_dir'] / name / D['skill_file'], text)
        self.global_md = self.tmp / 'global' / D['project_rules_file']
        write(self.global_md, GLOBAL_RULES)

        self.series = self.init_repo('series', {
            D['series_hook_decision_path']: decision(D['id_hook_01'], D['hook_decision_files'], [D['q_series_hook_one']]),
            D['series_patch09_decision_path']: decision(D['id_patch_09'], D['patch09_decision_files'], [D['q_series_patch_nine']]),
            D['series_patch10_decision_path']: decision(D['id_patch_10'], D['patch10_decision_files'], [D['q_series_patch_ten']]),
            D['agents_file']: D['series_agents_text'],
            D['series_guide_path']: D['series_guide_text'],
        })
        self.core = self.init_repo('core', {
            D['core_page02_decision_path']: decision(D['id_page_02'], '`src/pkg/decl.py`', [D['q_core_page02']]),
            D['core_page06_decision_path']: decision(D['id_page_06'], '`src/pkg/prefs.py`', [D['q_core_page06_one'], D['q_core_page06_two']]),
            D['core_page07_decision_path']: decision(D['id_page_07'], '`src/pkg/other.py`', [D['q_core_page07']]),
            D['core_page08_decision_path']: decision(D['id_page_08'], '`README.md`', [D['q_core_page08']]),
            D['core_page09_decision_path']: decision(D['id_page_09'], '`__init__.py`', [D['q_core_page09']]),
            'src/pkg/prefs.py': 'A = 1\n',
        })
        self.wrapper = self.init_repo('wrapper', {
            D['wrapper_page01_decision_path']: decision(D['id_page_01'], '`src/w/api.py`', [D['q_wrapper_page01']]),
            'src/w/api.py': 'B = 1\n',
        })
        self.source = self.init_repo('source', {'dom/bar.cpp': 'int a;\n'})

        self.config = self.tmp / 'config.json'
        write(self.config, json.dumps(build_config(self.local, self.global_md, self.series,
                                                   self.core, self.wrapper, self.source)))
        self.env = dict(os.environ, SHEET_TOOLS_CONFIG=str(self.config))

    def _cleanup(self):
        try:
            self.td.cleanup()
        except Exception:
            pass

    # ------------------------------------------------------------ helpers
    def git(self, repo, *args):
        cp = subprocess.run(
            ['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@t',
             '-c', 'commit.gpgsign=false', *args],
            capture_output=True, text=True, encoding='utf-8')
        if cp.returncode != 0:
            raise AssertionError('git %s failed: %s' % (args, cp.stderr))
        return cp.stdout.strip()

    def init_repo(self, name, files):
        repo = self.tmp / name
        repo.mkdir()
        self.git(repo, 'init')
        for p, t in files.items():
            write(repo / p, t)
        self.git(repo, 'add', '-A')
        self.git(repo, 'commit', '-m', 'init')
        self.move_origin(repo)
        return repo

    def commit(self, repo, files, msg='c'):
        for p, t in files.items():
            write(repo / p, t)
        self.git(repo, 'add', '-A')
        self.git(repo, 'commit', '-m', msg)
        return self.git(repo, 'rev-parse', 'HEAD')

    def move_origin(self, repo):
        self.git(repo, 'update-ref', 'refs/remotes/origin/main', 'HEAD')

    def run_sheet(self, *extra, out=None):
        if out is None:
            self.n_out += 1
            out = self.tmp / 'out' / ('s%d.skeleton.md' % self.n_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, '-I', str(SHEET_TOOL), '--patch', D['patch_name'], '--out', str(out),
               '--local-root', str(self.local), '--global-rules', str(self.global_md)]
        for key, repo in (('series', self.series), ('core', self.core),
                          ('wrapper', self.wrapper), ('source', self.source)):
            cmd += ['--repo-root', '%s=%s' % (key, repo)]
        cmd += list(extra)
        cp = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', env=self.env)
        return cp, out

    def ok(self, *extra):
        cp, out = self.run_sheet(*extra)
        self.assertEqual(cp.returncode, 0, 'stdout=%s\nstderr=%s' % (cp.stdout, cp.stderr))
        return self.rows(out)

    def rows(self, out):
        """Return a list of (tag, cell) of the skeleton table."""
        text = Path(out).read_text(encoding='utf-8')
        result = []
        for line in text.splitlines():
            if not re.match(r'^\| \d+ \|', line):
                continue
            m = ROW.match(line)
            self.assertIsNotNone(m, 'row not in the expected shape: %r' % line)
            t = TAG.search(m.group(2))
            self.assertIsNotNone(t, 'row without a tag: %r' % line)
            result.append((t.group(1), m.group(2)))
        return result

    @staticmethod
    def tags(rows):
        return [t for t, _ in rows]

    @staticmethod
    def texts(rows):
        return '\n'.join(c for _, c in rows)

    # -------------------------------------------------------------- cases
    def test_1_local_question_added_and_removed(self):
        base = ['--files', 'series=docs/foo.txt']
        rows = self.ok(*base)
        self.assertNotIn(D['q_new_zeta'], self.texts(rows))
        self.assertNotIn(D['tag_section_new'], self.tags(rows))
        # sanity: existing local questions with the tag rules
        self.assertIn(D['tag_section_a'], self.tags(rows))
        self.assertIn(D['tag_section_b1'], self.tags(rows))
        self.assertIn(D['tag_section_b2'], self.tags(rows))

        write(self.local / D['project_rules_file'], PROJECT_RULES + D['new_section_text'])
        rows = self.ok(*base)
        by_tag = dict(rows)
        self.assertIn(D['tag_section_new'], by_tag)
        self.assertIn(D['q_new_zeta'], by_tag[D['tag_section_new']])

        write(self.local / D['project_rules_file'], PROJECT_RULES)
        rows = self.ok(*base)
        self.assertNotIn(D['tag_section_new'], self.tags(rows))
        self.assertNotIn(D['q_new_zeta'], self.texts(rows))

    def test_the_first_question_opens_the_sheet(self):
        base = ['--files', 'series=docs/foo.txt']
        # without the section the sheet says so, and no row takes its place
        cp, out = self.run_sheet(*base)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertIn(D['first_section_name'], cp.stderr)
        self.assertNotIn(D['tag_first'], self.tags(self.rows(out)))

        # the section is written last in the file, with a gloss in its heading: its
        # question is still row 1, before the global questions and the other sections
        write(self.local / D['project_rules_file'], PROJECT_RULES
              + D['first_section_text'])
        cp, out = self.run_sheet(*base)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertNotIn(D['first_section_name'], cp.stderr)
        self.assertIn(D['second_section_name'], cp.stderr)      # still missing, and said
        rows = self.rows(out)
        tags = self.tags(rows)
        self.assertEqual(tags[0], D['tag_first'])
        self.assertIn(D['q_first_text'], rows[0][1])
        self.assertEqual(tags.count(D['tag_first']), 1)
        self.assertEqual(tags[1], D['tag_section_a'])        # then the rest of the project rules
        self.assertFalse([t for t in tags if t.startswith(D['global_tag_prefix'])], tags)  # process
        self.assertIn(D['tag_section_b2'], tags)

        # the second section, written BEFORE the first in the file and with two questions:
        # its rows come right after the first question, in their own order
        write(self.local / D['project_rules_file'],
              D['second_section_text']
              + PROJECT_RULES.replace('# Fake root\n', '')
              + D['first_section_plain_text'])
        cp, out = self.run_sheet(*base)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertNotIn(D['second_section_name'], cp.stderr)
        tags = self.tags(self.rows(out))
        self.assertEqual(tags[:3], [D['tag_first'], D['tag_second_1'],
                                    D['tag_second_2']])
        self.assertEqual(tags[3], D['tag_section_a'])

        # the third section, written first in the file: its rows follow the second's,
        # before the global questions
        write(self.local / D['project_rules_file'],
              D['third_section_text']
              + PROJECT_RULES.replace('# Fake root\n', '')
              + D['first_section_plain_text'])
        cp, out = self.run_sheet(*base)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertNotIn(D['third_section_name'], cp.stderr)
        tags = self.tags(self.rows(out))
        self.assertEqual(tags[:3], [D['tag_first'], D['tag_second'],
                                    D['tag_third']])
        self.assertEqual(tags[3], D['tag_section_a'])

    def test_2_decision_selected_by_touched_file(self):
        sha = self.commit(self.core, {'src/pkg/prefs.py': 'A = 2\n'})
        self.move_origin(self.core)
        rows = self.ok('--commits', 'core=%s' % sha)
        tags = self.tags(rows)
        self.assertIn(D['tag_core_page06_1'], tags)
        self.assertIn(D['tag_core_page06_2'], tags)
        # a decision whose Files names no touched file is absent
        self.assertNotIn(D['tag_core_page07'], tags)
        self.assertNotIn(D['q_core_page07'], self.texts(rows))
        # the always-on decision is there for the core area
        self.assertIn(D['tag_core_page02'], tags)

    def test_3_repo_docs_only_from_origin_main(self):
        base = ['--files', 'core=src/pkg/prefs.py']
        path = D['core_page06_decision_path']
        three = [D['q_core_page06_one'], D['q_core_page06_two'], D['q_added_three']]
        self.assertNotIn(D['q_added_three'], self.texts(self.ok(*base)))

        # uncommitted change in the working tree
        write(self.core / path, decision(D['id_page_06'], '`src/pkg/prefs.py`', three))
        self.assertNotIn(D['q_added_three'], self.texts(self.ok(*base)))

        # committed, origin/main not moved
        self.git(self.core, 'add', '-A')
        self.git(self.core, 'commit', '-m', 'add question')
        self.assertNotIn(D['q_added_three'], self.texts(self.ok(*base)))

        # origin/main moved
        self.move_origin(self.core)
        rows = self.ok(*base)
        self.assertIn(D['q_added_three'], self.texts(rows))
        self.assertIn(D['tag_core_page06_3'], self.tags(rows))

        # question removed on origin/main
        self.commit(self.core, {path: decision(D['id_page_06'], '`src/pkg/prefs.py`', three[:1])}, 'remove')
        self.move_origin(self.core)
        rows = self.ok(*base)
        self.assertNotIn(D['q_added_three'], self.texts(rows))
        self.assertNotIn(D['q_core_page06_two'], self.texts(rows))
        self.assertIn(D['tag_core_page06'], self.tags(rows))

    def test_4_every_row_not_yet_proved_and_unique_tags(self):
        src_sha = self.commit(self.source, {'dom/foo.cpp': D['source_hook_text']})
        core_sha = self.commit(self.core, {'src/pkg/prefs.py': 'A = 3\n'})
        self.move_origin(self.core)
        cp, out = self.run_sheet(
            '--commits', 'source=%s' % src_sha, '--commits', 'core=%s' % core_sha,
            '--files', 'wrapper=tests/test_x.py', '--files', D['series_ci_file'],
            '--area', D['area_release'], '--area', D['area_measure'])
        self.assertEqual(cp.returncode, 0, cp.stderr)
        text = Path(out).read_text(encoding='utf-8')
        n_table = len([l for l in text.splitlines() if re.match(r'^\| \d+ \|', l)])
        rows = self.rows(out)  # also asserts both columns are TBD for each row
        self.assertEqual(len(rows), n_table)
        self.assertGreater(len(rows), 20)
        tags = self.tags(rows)
        self.assertEqual(len(tags), len(set(tags)), 'duplicate tags: %s' % sorted(t for t in set(tags) if tags.count(t) > 1))
        for row in text.splitlines():
            if re.match(r'^\| \d+ \|', row):
                self.assertTrue(row.endswith('| %s | %s |' % (TBD, TBD)), row)
        numbers = [int(re.match(r'^\| (\d+) \|', l).group(1)) for l in text.splitlines() if re.match(r'^\| \d+ \|', l)]
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))
        # areas forced and triggered are visible
        for t in (D['tag_skill_measure_1'], D['tag_test_compare_1'],
                  D['tag_test_gate_1'], D['tag_test_how_1'], D['tag_skill_regression_1'],
                  D['tag_method_1'], D['tag_method_3']):
            self.assertIn(t, tags)
        # the questions of the process are not in the sheet of a patch, whatever the areas
        for t in (D['tag_skill_release_1'], D['tag_wf6_1'], D['tag_wf7_1'], D['tag_wf8_1'],
                  D['tag_global_l1']):
            self.assertNotIn(t, tags)

    def test_5_existing_is_read_only_and_compare(self):
        existing = self.tmp / 'existing.md'
        write(existing, D['existing_sheet'])
        before = read_bytes(existing)
        compare = self.tmp / 'compare.md'
        cp, out = self.run_sheet('--files', 'series=docs/foo.txt',
                                 '--existing', str(existing), '--compare-out', str(compare))
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertEqual(read_bytes(existing), before)
        ctext = compare.read_text(encoding='utf-8')
        self.assertIn(D['tag_only_existing'], ctext)           # only in existing
        self.assertIn(D['applies_cell'], ctext)  # its applies? cell
        self.assertIn(D['tag_section_b1'], ctext)           # only in skeleton
        self.assertIn(D['q_b_one'], ctext)                  # with its text

        # --out equal --existing: refused, nothing written
        cp, _ = self.run_sheet('--files', 'series=docs/foo.txt', '--existing', str(existing),
                               '--compare-out', str(self.tmp / 'compare2.md'), out=existing)
        self.assertNotEqual(cp.returncode, 0)
        self.assertEqual(read_bytes(existing), before)

        # --out already existing and not a .skeleton.md file: refused, untouched
        notes = self.tmp / 'notes.md'
        write(notes, D['my_notes'])
        nb = read_bytes(notes)
        cp, _ = self.run_sheet('--files', 'series=docs/foo.txt', out=notes)
        self.assertNotEqual(cp.returncode, 0)
        self.assertEqual(read_bytes(notes), nb)

    def test_6a_core_only_does_not_bring_engine_areas(self):
        rows = self.ok('--files', 'core=src/pkg/prefs.py')
        tags = self.tags(rows)
        self.assertIn(D['tag_test_core_1'], tags)
        self.assertNotIn(D['tag_test_engine_1'], tags)
        self.assertFalse([t for t in tags if t.startswith(D['check_tag_prefix'])], tags)
        self.assertFalse([t for t in tags if t.startswith(D['skill_export_prefix'])], tags)
        self.assertFalse([t for t in tags if t.startswith(D['skill_hook_prefix'])], tags)
        self.assertFalse([t for t in tags if t.startswith('series/')], tags)

    def test_6b_source_hook_brings_engine_areas(self):
        sha = self.commit(self.source, {'dom/foo.cpp': D['source_hook_text']})
        rows = self.ok('--commits', 'source=%s' % sha)
        tags = self.tags(rows)
        self.assertIn(D['tag_check_b1'], tags)
        self.assertIn(D['tag_check_b2'], tags)
        self.assertIn(D['tag_test_engine_1'], tags)
        self.assertIn(D['tag_skill_export_1'], tags)
        # series decision whose Files names the hook folder
        self.assertIn(D['tag_series_patch09'], tags)
        self.assertNotIn(D['tag_series_patch10'], tags)
        # hook decisions are always on for the engine
        self.assertIn(D['tag_series_hook01'], tags)
        self.assertNotIn(D['tag_test_core_1'], tags)

    def test_7_generic_basenames_do_not_match(self):
        write(self.core / 'src' / 'other' / 'README.md', 'x\n')
        sha = self.commit(self.core, {'src/other/README.md': 'x\n', 'src/other/__init__.py': '\n',
                                      'src/pkg/prefs.py': 'A = 4\n'})
        self.move_origin(self.core)
        # control: prefs.py (not generic) matches the decision in the same commit
        rows = self.ok('--commits', 'core=%s' % sha)
        tags = self.tags(rows)
        self.assertIn(D['tag_core_page06_1'], tags)
        self.assertNotIn(D['tag_core_page08'], tags)
        self.assertNotIn(D['tag_core_page09'], tags)

        # only the generic files touched: nothing matched at all
        rows = self.ok('--files', 'core=src/other/README.md,src/other/__init__.py')
        tags = self.tags(rows)
        self.assertNotIn(D['tag_core_page08'], tags)
        self.assertNotIn(D['tag_core_page09'], tags)
        self.assertNotIn(D['tag_core_page06_1'], tags)

    def test_8_workflow_questions_selected_by_area(self):
        sha = self.commit(self.core, {'src/pkg/prefs.py': 'A = 5\n'})
        self.move_origin(self.core)
        cp, out = self.run_sheet('--commits', 'core=%s' % sha)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        tags = self.tags(self.rows(out))
        self.assertNotIn(D['tag_wf6_1'], tags)          # process, per PR
        self.assertNotIn(D['tag_wf6_2'], tags)
        self.assertNotIn(D['tag_wf7_1'], tags)          # process, per release
        self.assertIn(D['tag_wf5_1'], tags)             # row Core
        self.assertNotIn(D['tag_wf5_2'], tags)          # row Wrapper
        self.assertNotIn(D['tag_wf8_1'], tags)          # release off
        self.assertNotIn(D['tag_wf10_1'], tags)         # port off
        self.assertIn(D['tag_wf_rules_1'], tags)      # core, wrapper
        self.assertIn(D['tag_wf_rules_2'], tags)      # unknown: default area
        # the unknown bullet is warned, naming its tag and lead text
        self.assertIn(D['tag_wf_rules_2'], cp.stderr)
        self.assertIn(D['unknown_bullet_lead'], cp.stderr)
        self.assertNotIn(D['known_bullet_lead'], cp.stderr)
        # a bullet of the process is known by its question: no area, no warning, no row
        self.assertNotIn(D['tag_wf_rules_3'], tags)
        self.assertNotIn(D['process_bullet_lead'], cp.stderr)

        # wrapper only: the other row
        tags = self.tags(self.ok('--files', 'wrapper=src/w/api.py'))
        self.assertIn(D['tag_wf5_2'], tags)
        self.assertNotIn(D['tag_wf5_1'], tags)

        # nothing touched that matters: only the default area (and the unknown bullet)
        tags = self.tags(self.ok('--files', 'series=docs/foo.txt'))
        self.assertNotIn(D['tag_wf6_1'], tags)
        self.assertNotIn(D['tag_wf5_1'], tags)
        self.assertNotIn(D['tag_wf_rules_1'], tags)
        self.assertIn(D['tag_wf_rules_2'], tags)

    def test_9_release_area_by_file_name_brings_no_process_row_and_a_forced_only_area_needs_the_flag(self):
        def areas(*extra):
            cp, out = self.run_sheet(*extra)
            self.assertEqual(cp.returncode, 0, cp.stderr)
            return re.findall(r'^  (\w+) <- ', cp.stdout, re.M), self.tags(self.rows(out))

        names, tags = areas('--files', D['series_release_file'])
        self.assertIn(D['area_release'], names)
        # the area is on, and brings neither the skill nor the process questions of the workflow document
        for t in (D['tag_skill_release_1'], D['tag_wf8_1'], D['tag_wf7_1']):
            self.assertNotIn(t, tags)
        for name in (D['release_file_1'], D['release_file_2'], D['release_file_3'],
                     D['release_file_4'], D['release_file_5'], D['release_file_6']):
            self.assertIn(D['area_release'], areas('--files', 'wrapper=x/%s' % name)[0], name)
        self.assertNotIn(D['area_release'], areas('--files', 'wrapper=src/w/api.py')[0])
        # --area release still works; the forced-only area only with --area
        self.assertIn(D['area_release'], areas('--files', 'wrapper=src/w/api.py', '--area', D['area_release'])[0])
        self.assertNotIn(D['tag_wf10_1'], self.tags(self.ok('--files', 'series=docs/foo.txt')))
        self.assertIn(D['tag_wf10_1'], self.tags(self.ok('--files', 'series=docs/foo.txt', '--area', D['area_port'])))

    def test_10_skill_question_outside_numbered_item_tag(self):
        tags = self.tags(self.ok('--files', 'series=docs/foo.txt'))
        # full heading text, trailing parenthetical removed
        self.assertIn(D['tag_skill_hook_checks_1'], tags)

    # ------------------------------------------- process rows and patch areas
    def test_11_the_sheet_of_a_patch_has_no_process_row(self):
        # every area on, a release file, a test file, a source file: still no process row
        cp, out = self.run_sheet('--files', D['series_release_file'],
                                 '--files', 'wrapper=tests/test_x.py', '--files', 'core=src/pkg/prefs.py',
                                 '--files', 'source=dom/bar.cpp', '--area', D['area_release'], '--area', D['area_measure'])
        self.assertEqual(cp.returncode, 0, cp.stderr)
        tags = self.tags(self.rows(out))
        for t in tags:
            self.assertFalse(t.startswith(D['global_tag_prefix']), t)
            self.assertFalse(t.startswith(D['skill_release_prefix']), t)
            self.assertFalse(re.match(D['wf_process_pattern'], t), t)
        for t in (D['tag_here'], D['tag_work_rules_2'], D['tag_repo_rules'],
                  D['tag_rounds_1'], D['tag_rounds_4'],
                  D['tag_wf_rules_3']):
            self.assertNotIn(t, tags)
        # the questions of a patch stay
        for t in (D['tag_invariants_2'], D['tag_method_2'], D['tag_work_rules_1'],
                  D['tag_wf_rules_1']):
            self.assertIn(t, tags)

    def test_12_area_product_by_file_and_the_questions_of_each_area(self):
        seed, red_on_old, weak, defect, export = (D['tag_invariants_format'] % n for n in range(1, 6))
        # a source file: product on (and engine, for the key source), a test file is not a product
        tags = self.tags(self.ok('--files', 'source=dom/bar.cpp'))
        for t in (seed, red_on_old, defect, export):
            self.assertIn(t, tags)
        self.assertNotIn(weak, tags)
        # the file of a core or a wrapper too, without the engine questions
        tags = self.tags(self.ok('--files', 'core=src/pkg/prefs.py'))
        self.assertIn(seed, tags)
        self.assertNotIn(defect, tags)
        self.assertNotIn(export, tags)
        # only tests, only CI, only .md: no product
        for files in ('wrapper=tests/test_x.py,src/w/test_y.py', D['files_ci_only'],
                      'wrapper=README.md,docs/foo.md', D['files_tests_ci_md']):
            cp, out = self.run_sheet('--files', files)
            self.assertEqual(cp.returncode, 0, cp.stderr)
            tags = self.tags(self.rows(out))
            self.assertNotIn(seed, tags, files)
            self.assertIn(red_on_old, tags, files)          # always
            self.assertNotIn(D['area_product'], [m for m in re.findall(r'^  (\w+) <- ', cp.stdout, re.M)], files)
        # one product file among them is enough
        tags = self.tags(self.ok('--files', 'wrapper=tests/test_x.py,README.md,src/w/api.py'))
        self.assertIn(seed, tags)
        # --area forces it
        self.assertIn(seed, self.tags(self.ok('--files', 'wrapper=README.md', '--area', D['area_product'])))
        # the area test: its question only with a test file; ci: its question only with a CI file
        self.assertIn(weak, self.tags(self.ok('--files', 'wrapper=tests/test_x.py')))
        self.assertNotIn(weak, self.tags(self.ok('--files', 'wrapper=src/w/api.py')))
        self.assertIn(D['tag_rounds_2'], self.tags(self.ok('--files', 'wrapper=tests/test_x.py')))
        self.assertNotIn(D['tag_rounds_2'], self.tags(self.ok('--files', 'wrapper=src/w/api.py')))
        ci = self.tags(self.ok('--files', D['wrapper_ci_file']))
        self.assertIn(D['tag_rounds_3'], ci)
        self.assertNotIn(D['tag_rounds_3'], self.tags(self.ok('--files', 'wrapper=src/w/api.py')))
        # engine: the proof on a branch, only with a series or source file
        self.assertIn(D['tag_work_rules_1'], self.tags(self.ok('--files', 'series=docs/foo.txt')))
        self.assertNotIn(D['tag_work_rules_1'], self.tags(self.ok('--files', 'wrapper=src/w/api.py')))

    def test_13_measure_questions_need_their_areas(self):
        binary, already, repo = D['tag_method_1'], D['tag_method_2'], D['tag_method_3']
        tags = self.tags(self.ok('--files', 'core=src/pkg/prefs.py'))
        self.assertEqual([t for t in (binary, already, repo) if t in tags], [already])
        # product and measure: both questions
        tags = self.tags(self.ok('--files', 'core=src/pkg/prefs.py', '--area', D['area_measure']))
        self.assertEqual([t for t in (binary, already, repo) if t in tags], [binary, already, repo])
        # measure without a product file: the repo question only
        tags = self.tags(self.ok('--files', 'wrapper=README.md', '--area', D['area_measure']))
        self.assertEqual([t for t in (binary, already, repo) if t in tags], [already, repo])

    def test_14_a_project_rules_question_no_entry_covers_is_warned_and_always_asked(self):
        cp, out = self.run_sheet('--files', 'wrapper=README.md')
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertIn(D['tag_section_a'], cp.stderr)
        self.assertIn('QUESTION_KINDS', cp.stderr)
        self.assertIn(D['tag_section_a'], self.tags(self.rows(out)))
        # a question that is covered is not warned
        self.assertNotIn(D['tag_invariants_1'], cp.stderr)
        self.assertNotIn(D['tag_method'], cp.stderr)

    def test_18_area_hook_by_a_file_of_mozilla(self):
        def look(*files):
            cp, out = self.run_sheet(*sum((['--files', f] for f in files), []))
            self.assertEqual(cp.returncode, 0, cp.stderr)
            return re.findall(r'^  (\w+) <- ', cp.stdout, re.M), self.tags(self.rows(out))

        # a source file outside our own folder and not named like our own: on, and the hook decisions are always asked
        names, tags = look('source=dom/bar.cpp')
        self.assertIn(D['area_hook'], names)
        self.assertIn(D['tag_series_hook01'], tags)
        # the series' hook patch file
        names, tags = look(D['series_hooks_patch_file'])
        self.assertIn(D['area_hook'], names)
        self.assertIn(D['tag_series_hook01'], tags)
        # off: our own code folder, a file named like our own, another file of the series
        for f in (D['source_own_dir_file_1'], D['source_own_dir_file_2'],
                  D['source_own_named_file'], 'series=docs/foo.txt', 'series=patches/other.patch',
                  'core=src/pkg/prefs.py'):
            names, tags = look(f)
            self.assertNotIn(D['area_hook'], names, f)
            self.assertNotIn(D['tag_series_hook01'], tags, f)
        # the engine area is on for them all the same, with its skills and tests
        names, tags = look(D['source_own_dir_file_1'])
        self.assertIn(D['area_engine'], names)
        self.assertIn(D['tag_test_engine_1'], tags)
        self.assertIn(D['tag_skill_export_1'], tags)
        # a file that matches a decision still brings it, as before
        names, tags = look(D['series_hook_file'])
        self.assertNotIn(D['area_hook'], names)
        self.assertIn(D['tag_series_hook01'], tags)
        self.assertNotIn(D['tag_series_hook02'], tags)

    def test_19_area_product_not_for_ci_github_or_docs_folders(self):
        seed = D['tag_invariants_1']
        for f in (D['wrapper_ci_file_1'], D['core_ci_file_1'],
                  'core=.github/CODEOWNERS', 'wrapper=docs/foo.txt', 'core=a/docs/b/c.py',
                  'wrapper=ci/x.json,.github/y.yml,docs/z.rst'):
            cp, out = self.run_sheet('--files', f)
            self.assertEqual(cp.returncode, 0, cp.stderr)
            self.assertNotIn(D['area_product'], re.findall(r'^  (\w+) <- ', cp.stdout, re.M), f)
            self.assertNotIn(seed, self.tags(self.rows(out)), f)
        # a file that merely has the name in its basename or stem is a product file
        for f in ('wrapper=src/w/ci.py', 'core=src/pkg/docs.py', 'wrapper=ci/x.json,src/w/api.py'):
            self.assertIn(seed, self.tags(self.ok('--files', f)), f)

    def run_process(self, *extra, out=None, release=(D['release_tag'],), prs=(D['pr_core_1'],)):
        if out is None:
            self.n_out += 1
            out = self.tmp / 'out' / ('p%d.skeleton.md' % self.n_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, '-I', str(SHEET_TOOL), '--process', '--out', str(out),
               '--local-root', str(self.local), '--global-rules', str(self.global_md)]
        for r in release:
            cmd += ['--release', r]
        for pr in prs:
            cmd += ['--pr', pr]
        cmd += list(extra)
        cp = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', env=self.env)
        return cp, out

    def sections(self, out):
        """{heading of a `## ` section: [tag, ...]} of a process sheet."""
        res, cur = {}, None
        for line in Path(out).read_text(encoding='utf-8').splitlines():
            m = re.match(r'^## (.*)$', line)
            if m:
                cur = m.group(1)
                res[cur] = []
            elif re.match(r'^\| \d+ \|', line):
                r = ROW.match(line)
                self.assertIsNotNone(r, line)
                res[cur].append(TAG.search(r.group(2)).group(1))
        return res

    def test_15_process_with_two_prs(self):
        prs = (D['pr_core_7'], D['pr_wrapper_9'])
        cp, out = self.run_process(prs=prs)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        text = out.read_text(encoding='utf-8')
        lines = text.split('\n')
        self.assertEqual(lines[0], D['process_title_line'])
        self.assertIn(D['process_release_line'], lines)
        self.assertIn(D['process_pr_line'], lines)
        self.assertTrue(any(l.startswith(D['process_generated_prefix']) for l in lines))
        secs = self.sections(out)
        self.assertEqual(list(secs), [D['section_release'], D['section_pr_core_7'], D['section_pr_wrapper_9']])
        self.assertEqual(secs[D['section_release']], [
            D['tag_rounds_4'], D['tag_work_rules_2'], D['tag_here'],
            D['tag_global_l1'], D['tag_global_l2'], D['tag_global_none'],
            D['tag_wf7_1'], D['tag_wf8_1'], D['tag_wf_rules_3'], D['tag_skill_release_1']])
        per_pr = [D['tag_repo_rules'], D['tag_rounds_1'],
                  D['tag_wf6_1'], D['tag_wf6_2']]
        self.assertEqual(sorted(secs[D['section_pr_core_7']]), sorted(per_pr))
        self.assertEqual(secs[D['section_pr_wrapper_9']], secs[D['section_pr_core_7']])
        # the numbers restart in every section, and every row is born not yet proved
        for h in (D['section_release'], D['section_pr_core_7']):
            body = text.split('## %s\n' % h)[1].split('\n## ')[0]
            nums = [int(m) for m in re.findall(r'^\| (\d+) \|', body, re.M)]
            self.assertEqual(nums, list(range(1, len(nums) + 1)))
        self.assertEqual(text.count('| %s | %s |' % (TBD, TBD)), len(secs[D['section_release']]) + 2 * len(per_pr))
        # nothing of a patch in it: no patch question, no decision of a repo
        for t in sum(secs.values(), []):
            self.assertFalse(t.startswith(('series/', 'core/', D['test_rules_tag_prefix'])), t)
        self.assertNotIn(D['tag_invariants_1'], sum(secs.values(), []))
        # the warning is the same as of the sheet of a patch
        self.assertIn(D['tag_section_a'], cp.stderr)

    def test_16_process_refuses(self):
        cp, out = self.run_process(release=())
        self.assertNotEqual(cp.returncode, 0)
        self.assertFalse(out.exists())
        cp, out = self.run_process(prs=())
        self.assertNotEqual(cp.returncode, 0)
        cp, out = self.run_process(prs=('core#7',))
        self.assertNotEqual(cp.returncode, 0)
        cp, out = self.run_process('--files', 'wrapper=README.md')
        self.assertNotEqual(cp.returncode, 0)
        # --release without --process
        cp, _ = self.run_sheet('--release', D['release_tag'])
        self.assertNotEqual(cp.returncode, 0)
        # never over a sheet that is not a skeleton
        notes = self.tmp / D['process_notes_name']
        write(notes, D['my_notes'])
        cp, _ = self.run_process(out=notes)
        self.assertNotEqual(cp.returncode, 0)
        self.assertEqual(read_bytes(notes), D['my_notes_bytes'])
        # nor over --existing
        cp, _ = self.run_process('--existing', str(notes), '--compare-out', str(self.tmp / 'c.md'), out=notes)
        self.assertNotEqual(cp.returncode, 0)

    def test_17_compare_by_section_and_tag(self):
        prs = (D['pr_core_1'], D['pr_core_2'])
        cp, skeleton = self.run_process(prs=prs)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        secs = self.sections(skeleton)
        # the existing sheet answered the release and PR #1, and has no section for PR #2
        text = skeleton.read_text(encoding='utf-8')
        existing = self.tmp / D['process_existing_name']
        write(existing, text.split(D['heading_pr_core_2'])[0]
              .replace('| %s | %s |' % (TBD, TBD), D['answered_cells'])
              + D['old_pr_section'])
        before = read_bytes(existing)
        compare = self.tmp / D['process_compare_name']
        cp, _ = self.run_process('--existing', str(existing), '--compare-out', str(compare), prs=prs)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertEqual(read_bytes(existing), before)
        ctext = compare.read_text(encoding='utf-8')
        only_skel = ctext.split(D['compare_only_skeleton_head'])[1].split(D['compare_only_existing_head'])[0]
        only_exist = ctext.split(D['compare_only_existing_head'])[1].split(D['compare_common_head'])[0]
        # the same tag in another section is another row: it is missing from PR #2, and PR #3 is extra
        for tag in secs[D['section_pr_core_2']]:
            self.assertIn(D['compare_item_pr2'] % tag, only_skel)
        self.assertNotIn(D['compare_label_pr1'], only_skel)
        self.assertNotIn(D['compare_label_release'], only_skel)
        self.assertIn(D['compare_item_pr3'], only_exist)
        self.assertIn(D['compare_common_line'] % (len(secs[D['section_release']]) + len(secs[D['section_pr_core_1']])), ctext)

        # the sheet of a patch has no sections: its own headings do not split the comparison
        patch = self.tmp / D['patch_existing_name']
        write(patch, D['patch_existing_sheet'])
        pc = self.tmp / D['patch_compare_name']
        cp, _ = self.run_sheet('--files', 'wrapper=README.md', '--existing', str(patch),
                               '--compare-out', str(pc))
        self.assertEqual(cp.returncode, 0, cp.stderr)
        ptext = pc.read_text(encoding='utf-8')
        self.assertIn(D['common_two_head'], ptext)
        self.assertNotIn(D['tag_section_a_quoted'], ptext.split(D['compare_common_head'])[0])


if __name__ == '__main__':
    unittest.main()
