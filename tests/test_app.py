import csv
import io
import json
import os
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pytest

from analyzer import analyze_firmware
from app import _safe_extract, _extract_and_analyze, _run, _jobs, _jobs_lock
from conftest import make_zip, FIRMWARE_CONTENT_WITH_TOKENS, FIRMWARE_CONTENT_NO_TOKENS


# _safe_extract

class TestSafeExtract:
    def test_normal_extraction_succeeds(self, tmp_path):
        zip_bytes = make_zip({
            'readme.txt': 'hello',
            'subdir/data.txt': 'world',
        })
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            _safe_extract(zf, str(tmp_path))

        assert (tmp_path / 'readme.txt').read_text() == 'hello'
        assert (tmp_path / 'subdir' / 'data.txt').read_text() == 'world'

    def test_path_traversal_raises(self, tmp_path):
        """A zip entry that escapes the destination directory is rejected."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as zf:
            # Manually craft a traversal entry name
            info = zipfile.ZipInfo('../../evil.txt')
            zf.writestr(info, 'malicious content')
        buf.seek(0)

        with zipfile.ZipFile(buf) as zf:
            with pytest.raises(ValueError, match='Unsafe path'):
                _safe_extract(zf, str(tmp_path))

    def test_absolute_path_entry_raises(self, tmp_path):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as zf:
            info = zipfile.ZipInfo('/etc/passwd')
            zf.writestr(info, 'root:x:0:0:')
        buf.seek(0)

        with zipfile.ZipFile(buf) as zf:
            with pytest.raises(ValueError, match='Unsafe path'):
                _safe_extract(zf, str(tmp_path))


# _extract_and_analyze

class TestExtractAndAnalyze:
    def _write_zip(self, tmp_path, files: dict) -> str:
        zip_path = str(tmp_path / 'firmware.zip')
        with open(zip_path, 'wb') as fh:
            fh.write(make_zip(files))
        return zip_path

    def test_returns_token_totals(self, tmp_path):
        zip_path = self._write_zip(tmp_path, {
            'a.txt': FIRMWARE_CONTENT_WITH_TOKENS,
        })
        result = _extract_and_analyze(zip_path)

        # <Tkn001ABCDETkn> appears twice, <Tkn002XYZABTkn> once
        assert result.get('<Tkn001ABCDETkn>') == 2
        assert result.get('<Tkn002XYZABTkn>') == 1

    def test_no_tokens_returns_empty_dict(self, tmp_path):
        zip_path = self._write_zip(tmp_path, {
            'plain.txt': FIRMWARE_CONTENT_NO_TOKENS,
        })
        result = _extract_and_analyze(zip_path)
        assert result == {}

    def test_csv_is_written(self, tmp_path):
        zip_path = self._write_zip(tmp_path, {
            'tokens.txt': FIRMWARE_CONTENT_WITH_TOKENS,
        })
        _extract_and_analyze(zip_path)
        csv_path = zip_path + '_output.csv'
        assert os.path.exists(csv_path), 'CSV output file should be created'

    def test_multiple_files_aggregated(self, tmp_path):
        zip_path = self._write_zip(tmp_path, {
            'file1.txt': '<Tkn001ABCDETkn>',
            'file2.txt': '<Tkn001ABCDETkn> <Tkn001ABCDETkn>',
        })
        result = _extract_and_analyze(zip_path)
        assert result.get('<Tkn001ABCDETkn>') == 3

    def test_bad_zip_raises(self, tmp_path):
        bad_zip = str(tmp_path / 'firmware.zip')
        with open(bad_zip, 'wb') as fh:
            fh.write(b'this is not a zip')
        with pytest.raises(zipfile.BadZipFile):
            _extract_and_analyze(bad_zip)


# _run  (the async job runner)

class TestRun:
    def _register_job(self, job_id):
        with _jobs_lock:
            _jobs[job_id] = {'status': 'pending', 'result': None, 'error': None}

    def test_run_sets_done_on_success(self, tmp_path):
        job_id = 'test-job-success'
        self._register_job(job_id)

        # Build a valid zip in a temp dir that _run can consume
        tmpdir = str(tmp_path)
        zip_path = os.path.join(tmpdir, 'firmware.zip')
        with open(zip_path, 'wb') as fh:
            fh.write(make_zip({'f.txt': '<Tkn001ABCDETkn>'}))

        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(_run, job_id, tmpdir)
            future.result(timeout=10)

        with _jobs_lock:
            job = _jobs[job_id]

        assert job['status'] == 'done'
        assert job['error'] is None
        assert isinstance(job['result'], dict)

    def test_run_sets_error_on_bad_zip(self, tmp_path):
        job_id = 'test-job-error'
        self._register_job(job_id)

        tmpdir = str(tmp_path)
        zip_path = os.path.join(tmpdir, 'firmware.zip')
        with open(zip_path, 'wb') as fh:
            fh.write(b'not a zip')

        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(_run, job_id, tmpdir)
            future.result(timeout=10)

        with _jobs_lock:
            job = _jobs[job_id]

        assert job['status'] == 'error'
        assert job['error'] is not None
        assert job['result'] is None


class TestAnalyzeFirmware:
    def test_csv_sort_order(self, tmp_path):
        (tmp_path / 'a.txt').write_text(
            '<Tkn001ABCDETkn> <Tkn002XYZABTkn> <Tkn002XYZABTkn>'
        )
        (tmp_path / 'b.txt').write_text('<Tkn001ABCDETkn>')

        csv_path = str(tmp_path / 'out.csv')
        analyze_firmware(str(tmp_path), csv_path)

        with open(csv_path, newline='') as f:
            rows = list(csv.reader(f))

        assert rows[0] == ['Path', 'Token', 'Occurrences'], 'Header row mismatch'
        assert rows[1] == ['a.txt', '<Tkn001ABCDETkn>', '1'], 'a.txt occ=1 should be first'
        assert rows[2] == ['a.txt', '<Tkn002XYZABTkn>', '2'], 'a.txt occ=2 should be second'
        assert rows[3] == ['b.txt', '<Tkn001ABCDETkn>', '1'], 'b.txt should follow a.txt'
        assert len(rows) == 4, 'Unexpected extra rows in CSV'

    def test_csv_sort_token_tiebreak(self, tmp_path):
        (tmp_path / 'c.txt').write_text('<Tkn002XYZABTkn> <Tkn001ABCDETkn>')

        csv_path = str(tmp_path / 'out.csv')
        analyze_firmware(str(tmp_path), csv_path)

        with open(csv_path, newline='') as f:
            rows = list(csv.reader(f))

        assert rows[1][1] == '<Tkn001ABCDETkn>', 'Lower token name should sort first'
        assert rows[2][1] == '<Tkn002XYZABTkn>', 'Higher token name should sort second'

    def test_stdout_prints_json_totals(self, tmp_path, capsys):
        (tmp_path / 'f.txt').write_text(
            '<Tkn001ABCDETkn> <Tkn001ABCDETkn> <Tkn002XYZABTkn>'
        )

        csv_path = str(tmp_path / 'out.csv')
        analyze_firmware(str(tmp_path), csv_path)

        captured = capsys.readouterr()
        printed = json.loads(captured.out.strip())
        assert printed == {'<Tkn001ABCDETkn>': 2, '<Tkn002XYZABTkn>': 1}
