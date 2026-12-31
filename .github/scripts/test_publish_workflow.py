"""Exercise the actual publication shell with a fake gh; never publish test assets."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import yaml


class PublicationTests(unittest.TestCase):
    def invoke(self, rolling, fail_upload=False, channel='dev', fail_publish_count=0):
        workflow = yaml.safe_load((Path(__file__).resolve().parents[1] /
                                   'workflows/sign-publish-apks.yml').read_text(encoding='utf-8'))
        validation = next(s['run'] for s in workflow['jobs']['publish']['steps']
                          if s.get('name') == 'Validate publication inputs')
        script = next(s['run'] for s in workflow['jobs']['publish']['steps']
                      if s.get('name') == 'Publish verified APKs')
        fake = '''
gh() {
  printf '%s\\n' "$*" >> calls.txt
  case "$2" in
    view) printf 'false\\n' ;;
    upload) test "$FAIL_UPLOAD" != true ;;
    edit)
      if [[ "$*" == *'--draft=false'* ]]; then
        attempt=$(cat publish-attempts 2>/dev/null || echo 0)
        attempt=$((attempt + 1))
        printf '%s\\n' "$attempt" > publish-attempts
        test "$attempt" -gt "$FAIL_PUBLISH_COUNT"
      fi
      ;;
    *) return 0 ;;
  esac
}
sleep() { :; }
'''
        bash = os.environ.get('TEST_BASH') or shutil.which('bash')
        if not bash:
            self.skipTest('bash is unavailable')
        with tempfile.TemporaryDirectory() as directory:
            incoming = Path(directory) / 'incoming'
            incoming.mkdir()
            (incoming / 'phone.apk').touch()
            (incoming / 'wear.apk').touch()
            env = {**os.environ, 'RUNNER_TEMP': '.', 'GITHUB_ENV': 'github-env',
                   'RELEASE_TAG': f'upstream-{channel}' if rolling else 'official-tag',
                   'RELEASE_TITLE': 'AAPS dev – nieuwste build (4.0.0-dev-d)',
                   'SOURCE_REF': channel, 'SOURCE_COMMIT': 'b' * 40,
                   'CONTROLLER_SHA': 'c' * 40, 'GITHUB_REPOSITORY': 'owner/repo',
                   'GITHUB_RUN_ID': '123', 'ANDROID_NOTE': 'API 31',
                   'SOURCE_REPOSITORY': 'nightscout/AndroidAPS', 'PRERELEASE': 'true',
                   'FAIL_UPLOAD': str(fail_upload).lower(),
                   'FAIL_PUBLISH_COUNT': str(fail_publish_count)}
            result = subprocess.run([bash, '--noprofile', '--norc'],
                                    input='set -euo pipefail\n' + fake + validation + script,
                                    text=True, capture_output=True, cwd=directory, env=env)
            calls = (Path(directory) / 'calls.txt').read_text()
            return result, calls

    def test_published_rolling_release_is_updated_after_upload(self):
        result, calls = self.invoke(True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('aaps-upstream-dev-' + 'b' * 40 + '.apk', calls)
        self.assertIn('aaps-wear-upstream-dev-' + 'b' * 40 + '.apk', calls)
        self.assertLess(calls.index('release upload'), calls.index('release edit'))
        self.assertIn('--notes-file', calls)
        self.assertLess(calls.index('--draft=true'), calls.index('--draft=false'))
        self.assertLess(calls.index('release upload'), calls.index('--draft=true'))

    def test_beta_rolling_release_is_updated_after_upload(self):
        result, calls = self.invoke(True, channel='v4.0.0-beta1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('aaps-upstream-v4.0.0-beta1-' + 'b' * 40 + '.apk', calls)
        self.assertIn('aaps-wear-upstream-v4.0.0-beta1-' + 'b' * 40 + '.apk', calls)
        self.assertLess(calls.index('release upload'), calls.index('release edit'))

    def test_transient_publish_error_retries_and_publishes(self):
        result, calls = self.invoke(True, fail_publish_count=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls.count('--draft=false'), 2)

    def test_exhausted_retries_attempt_to_restore_rolling_release(self):
        result, calls = self.invoke(True, fail_publish_count=3)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls.count('--draft=false'), 4)
        self.assertTrue(calls.strip().endswith('--draft=false --latest=false'))

    def test_failed_upload_does_not_publish_new_notes_or_delete_old_assets(self):
        result, calls = self.invoke(True, fail_upload=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('release edit', calls)
        self.assertNotIn('delete', calls)

    def test_published_official_release_is_not_overwritten(self):
        result, calls = self.invoke(False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release edit', calls)


if __name__ == '__main__':
    unittest.main()
